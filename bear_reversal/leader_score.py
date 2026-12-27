"""Leader score (0-100): is a Next Bull signal the kind of stock that became a 5x, or just a
stock that moved?

Among stocks that already pass the Next Bull signal, chart traits (tightness, extension,
volatility, relative strength above 90) did not separate the later 5x winners from the rest.
Three things did, and they are all this score uses:

    40  cheap on sales        price / sales 1 or less = 40, 4.5 or more = 0
    40  strong company it keeps   average 6-month RS rank of the OTHER stocks in its sector and
                              broad industry that day: 65 or more = 40, 35 or less = 0
    20  growing               3-year sales growth 25% a year = 20, none = 0

A missing input scores half its points, so a stock without data is neither helped nor blocked.
The Next Bull BUY gate is a score of 50 or more (LEADER_MIN). Evidence and limits:
reports/LEADER_LAB.md (leader_lab.py), summary in docs/SCAN_AUDIT_2026-12-26.md.

Sector and industry names come from the company pages screener_fund.py has already saved. They
are today's labels: a company that changed business would carry its new label into the past.

    python bear_reversal/leader_score.py      # refresh the label file and print coverage
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

LABELS = HERE / "state" / "industry.json"
LEADER_MIN = 50.0            # Next Bull A+ / A buys
MIN_PEERS = 4                # fewer other stocks in the group than this: group strength unknown
_TAG = re.compile(r'title="(Broad Sector|Sector|Broad Industry|Industry)">\s*([^<]+?)\s*<')
_cache: tuple[float, pd.DataFrame] | None = None


# --------------------------------------------------------------------------- industry labels
def parse_labels(page: str, sector_of: dict | None = None) -> dict | None:
    """Sector / broad industry / industry from a saved company page (None when it has none). Since December 2026
    the pages name the two industry levels only. The sector then comes from sector_of, {broad industry: sector}
    of the companies read before: every broad industry belongs to one sector."""
    found = {k: html.unescape(v) for k, v in reversed(_TAG.findall(page))}
    if not {"Broad Industry", "Industry"} <= found.keys():
        return None
    broad = found["Broad Industry"]
    return {"sector": found.get("Sector") or (sector_of or {}).get(broad), "broad_industry": broad, "industry": found["Industry"]}


def refresh_labels(limit: int | None = None) -> int:
    """Read the pages saved since the last refresh into LABELS. No network. Returns how many
    companies were (re)read."""
    from screener_fund import CACHE as PAGES
    doc = json.loads(LABELS.read_text(encoding="utf-8")) if LABELS.exists() else {}
    sector_of = {v["broad_industry"]: v["sector"] for v in doc.values() if v["sector"]}
    n = 0
    for p in sorted(PAGES.glob("*.html")):
        sym, basis = p.stem.rsplit("_", 1)
        old, mtime = doc.get(sym), int(p.stat().st_mtime)
        if old and (old["read"] >= mtime or (basis == "s" and old["basis"] == "c")):
            continue                                  # consolidated page wins over standalone
        lab = parse_labels(p.read_text(encoding="utf-8", errors="ignore"), sector_of)
        if lab is None:
            continue
        doc[sym] = {**lab, "basis": basis, "read": mtime}
        n += 1
        if limit is not None and n >= limit:
            break
    if n:
        LABELS.parent.mkdir(parents=True, exist_ok=True)
        tmp = LABELS.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, LABELS)
    return n


def labels() -> pd.DataFrame:
    """symbol -> sector, broad_industry, industry (empty before the first refresh)."""
    global _cache
    cols = ["sector", "broad_industry", "industry"]
    if not LABELS.exists():
        return pd.DataFrame(columns=cols)
    mtime = LABELS.stat().st_mtime
    if _cache is None or _cache[0] != mtime:
        doc = json.loads(LABELS.read_text(encoding="utf-8"))
        _cache = (mtime, pd.DataFrame.from_dict(doc, orient="index")[cols])
    return _cache[1]


# --------------------------------------------------------------------------- group strength
def _peer_mean(rs: pd.Series, group: pd.Series) -> pd.Series:
    """Mean RS rank of the other members of each stock's group; NaN with < MIN_PEERS others."""
    ok = rs.notna() & group.notna()
    g = rs[ok].groupby(group[ok])
    total, n = g.transform("sum"), g.transform("count") - 1
    return ((total - rs[ok]) / n).where(n >= MIN_PEERS).reindex(rs.index)


def group_strength(df: pd.DataFrame, lab: pd.DataFrame | None = None) -> pd.DataFrame:
    """For one session's eligible stocks (columns symbol, rs126): sector, broad_industry and
    group_rs = average of the two peer means, leaving the stock itself out."""
    lab = labels() if lab is None else lab
    L = lab.reindex(df["symbol"].astype(str))
    L.index = df.index
    rs = pd.to_numeric(df["rs126"], errors="coerce")
    parts = pd.concat([_peer_mean(rs, L[c]) for c in ("sector", "broad_industry")], axis=1)
    return pd.DataFrame({"sector": L["sector"], "broad_industry": L["broad_industry"],
                         "group_rs": parts.mean(axis=1)}, index=df.index)


# --------------------------------------------------------------------------- the score
def leader_parts(df: pd.DataFrame) -> pd.DataFrame:
    """The three components for rows with ps, group_rs and sales_cagr3 (missing = half points)."""
    from quality_score import lin_score

    def col(name):
        s = df[name] if name in df.columns else pd.Series(np.nan, index=df.index)
        return pd.to_numeric(s, errors="coerce").astype("float64")

    return pd.DataFrame({
        "value": lin_score(col("ps"), good=1.0, bad=4.5, max_pts=40.0),
        "group": lin_score(col("group_rs"), good=65.0, bad=35.0, max_pts=40.0),
        "growth": lin_score(col("sales_cagr3"), good=0.25, bad=0.0, max_pts=20.0)}, index=df.index)


def score_leader(df: pd.DataFrame) -> pd.Series:
    if df.empty:
        return pd.Series(dtype="float64", index=df.index)
    return leader_parts(df).sum(axis=1).round(1)


def leader_note(row) -> str:
    """Plain-words reading of one scored row, for the dashboard."""
    def f(k):
        v = row.get(k)
        return None if v is None or not np.isfinite(float(v)) else float(v)
    ps, grp, gr = f("ps"), f("group_rs"), f("sales_cagr3")
    where = row.get("broad_industry") or row.get("sector")
    out = ["price/sales unknown" if ps is None else f"price/sales {ps:.1f}",
           "industry strength unknown" if grp is None
           else f"{where if isinstance(where, str) else 'its industry'}: peers' average RS {grp:.0f}",
           "3-year sales growth unknown" if gr is None else f"sales {gr:+.0%} a year over 3 years"]
    return " · ".join(out)


if __name__ == "__main__":
    added = refresh_labels()
    d = labels()
    print(f"read {added} pages; {len(d)} companies in {d['sector'].nunique()} sectors, "
          f"{d['broad_industry'].nunique()} broad industries")
