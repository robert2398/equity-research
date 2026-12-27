"""Fundamentals lab: which financial numbers marked the stocks that went on to rise most?

Two samples, each judged only on annual reports public that day (75 days after the year ends):

  breakouts   every main-board stock's first close at a one-year high in six months, 2015-2024, trading
              Rs 1 crore a day or more: winners and losers alike
  signals     every buy the scans would have shown since 2016 (must_buy_lab.signals)

A stock is compared with the others of the same year, so a trait cannot win by being common in a good
year. p is the Cochran-Mantel-Haenszel test. About thirty traits were tried: one in twenty would look good
by luck, so a trait counts only when both samples and both halves lean the same way, or its p is tiny.

Read it with care: screener.in shows restated figures, companies that delisted long ago have no page, and
the two scores of fundamentals.py were chosen after looking at these same tables.

    python bear_reversal/fund_lab.py    # reports/FUND_LAB.md + ui_data/fund_lab.json (~2 min)
"""
from __future__ import annotations

import json
import math
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

OUT_JSON, OUT_MD = HERE / "ui_data" / "fund_lab.json", HERE / "reports" / "FUND_LAB.md"
MIN_TV, TWO_YEARS, ONE_YEAR = 1e7, 504, 252
KEEP = ["symbol", "key", "date", "y", "peak", "low", "close"]
# trait: (the column it needs, the test)
TRAITS = {
    "Price / sales 1 or less": ("ps", lambda d: d.ps <= 1),
    "Price / sales over 4": ("ps", lambda d: d.ps > 4),
    "Price / earnings 15 or less": ("pe", lambda d: d.pe.between(0, 15)),
    "Price / earnings over 40": ("pe", lambda d: d.pe > 40),
    "Price / book 1.5 or less": ("pb", lambda d: d.pb.between(0, 1.5)),
    "Cash from the business 8% of its price or more": ("cash_yield", lambda d: d.cash_yield >= .08),
    "The same, when dear on profit and net worth": ("cash_only", lambda d: d.cash_only >= .08),
    "Market cap under Rs 1,000 cr": ("mcap_pit", lambda d: d.mcap_pit < 1000),
    "Big funds under 2%": ("inst", lambda d: d.inst < 2),
    "Big funds up over 1 point in a year": ("inst_chg", lambda d: d.inst_chg > 1),
    "Promoters raised their stake": ("prom_chg", lambda d: d.prom_chg > .1),
    "Promoters cut over 2 points": ("prom_chg", lambda d: d.prom_chg < -2),
    "Promoters hold 50% or more": ("prom", lambda d: d.prom >= 50),
    "Sales up 20% or more": ("sales_g", lambda d: d.sales_g >= .2),
    "Sales falling": ("sales_g", lambda d: d.sales_g < 0),
    "Sales up 15% a year for 3 years": ("sales_cagr3", lambda d: d.sales_cagr3 >= .15),
    "Profit up 50% or more": ("np_g", lambda d: (d.np_g >= .5) & (d.np > 0)),
    "Loss turned to profit": ("np", lambda d: d.turnaround.eq(True)),
    "Making a profit": ("np", lambda d: d.np > 0),
    "Margin up 2 points": ("opm_chg", lambda d: d.opm_chg >= .02),
    "Margin 15% or more": ("opm", lambda d: d.opm >= .15),
    "ROCE 15% or more": ("roce", lambda d: d.roce >= 15),
    "ROCE under 8%": ("roce", lambda d: d.roce < 8),
    "Cash flow positive": ("np", lambda d: d.cfo_pos.eq(True)),
    "Cash flow negative 3 years": ("np", lambda d: d.cfo3_neg.eq(True)),
    "Debt half of net worth or less": ("de", lambda d: d.de.between(0, .5)),
    "Debt over 1.5 times net worth": ("de", lambda d: d.de > 1.5),
    "Debt falling": ("de", lambda d: d.debt_falling.eq(True)),
    "Shares up over 20% in a year": ("dilution", lambda d: d.dilution > .2),
}


# --------------------------------------------------------------------------- the two samples
def breakouts(w: dict) -> pd.DataFrame:
    """First close at a one-year high in six months, and the best and worst close that followed."""
    from bagger_data import is_fund
    c = w["close"]
    keep = [k for k in c.columns if not is_fund(w["symbol"][k])]
    c, tv = c[keep], w["turnover"][keep]
    high = c.shift(1).rolling(ONE_YEAR, min_periods=200).max()
    up = (c > high) & (tv.rolling(60, min_periods=30).median() >= MIN_TV)
    first = up & ~(up.shift(1).rolling(126, min_periods=1).max() > 0)
    first = first[(c.index >= "2015-01-01") & (c.index < "2025-01-01")]
    X, rows = c.to_numpy(), []
    for col in np.flatnonzero(first.any()):
        k = first.columns[col]
        j = c.columns.get_loc(k)
        for d in first.index[first[k].to_numpy()]:
            i = c.index.get_loc(d)
            x = X[i + 1:i + 1 + TWO_YEARS, j] / X[i, j]
            if np.isfinite(x).any():
                near = x[:ONE_YEAR]
                rows.append((w["symbol"][k], k, d, d.year, np.nanmax(x),
                             (np.nanmin(near) if np.isfinite(near).any() else np.nan) - 1, X[i, j]))
    return pd.DataFrame(rows, columns=KEEP)


def scan_signals(W: dict, S: dict) -> pd.DataFrame:
    import market_ladder
    import must_buy_lab as mbl
    import sme_watch
    from bagger_lab import Panel
    from ipo_data import load as load_ipo
    P = Panel(W)
    market_ladder._B200 = P.breadth200
    px = mbl.Prices(W, S)
    E = mbl.signals(P, S, load_ipo(), sme_watch.bull_clock(), px, market_ladder.frame(P.breadth200)["state"])
    E["close"] = [px.close[t, j] for t, j in zip(E["t"], E["j"])]
    low = []
    for t, j, entry in zip(E["t"], E["j"], E["entry"]):
        x = px.close[t + 1:t + 1 + ONE_YEAR, j]
        low.append(np.nanmin(x) / entry - 1 if np.isfinite(x).any() else np.nan)
    return E.assign(low=low)[KEEP + ["source"]]


def with_scores(d: pd.DataFrame) -> pd.DataFrame:
    """Fundamentals public that day, and the two scores of the Fundamentals tab."""
    from fundamentals import checks
    from nextbull_lab import fund_features
    from screener_fund import load_json
    d = fund_features(d)
    d = d[d["has_fund"].eq(True)].reset_index(drop=True)
    lender = {s: bool(((load_json(s) or {}).get("headline") or {}).get("lender")) for s in d["symbol"].unique()}
    res = [checks({"ps": r.ps, "pe": r.pe, "pb": r.pb, "mcap_cr": r.mcap_pit, "funds": r.inst, "prom_chg": r.prom_chg,
                   "np": r.np, "cfo": r.cfo, "de": r.de, "roce": r.roce, "lender": lender[r.symbol]})
           for r in d.itertuples()]
    d["lender"] = d["symbol"].map(lender)
    d["cash_yield"] = (d["cfo"] / d["mcap_pit"]).where(~d["lender"])
    d["cash_only"] = d["cash_yield"].where(~(d["pe"].between(0, 15) | d["pb"].between(0, 1.5)))
    for k in ("room", "safety"):
        d[k] = [sum(c["ok"] is True for c in r[k]) for r in res]
    return d


# --------------------------------------------------------------------------- the comparison
def same_year(d: pd.DataFrame, flag, hit) -> tuple[float, float]:
    """(gap in the share that hit between flagged and other stocks of the same year, its p)."""
    m, h, y = np.asarray(flag, bool), np.asarray(hit, bool), d["y"].to_numpy()
    gap = weight = diff = var = 0.0
    for v in np.unique(y):
        i = y == v
        n, a, k = i.sum(), (m & i).sum(), (h & i).sum()
        if not 0 < a < n:
            continue
        both = (m & h & i).sum()
        w = a * (n - a) / n
        gap += w * (both / a - (k - both) / (n - a))
        weight += w
        diff += both - a * k / n
        var += a * (n - a) * k * (n - k) / (n * n * max(n - 1, 1))
    if not weight or not var:
        return float("nan"), float("nan")
    return gap / weight, math.erfc(math.sqrt(diff * diff / var / 2))


def trait_row(d: pd.DataFrame, need: str, test, cut: int) -> dict:
    d = d[d[need].notna()]
    m = test(d).fillna(False).to_numpy(bool)
    r = lambda v: None if not np.isfinite(v) else round(float(v), 3)             # noqa: E731
    g3, p3 = same_year(d, m, d["peak"] >= 3)
    g30, p30 = same_year(d, m, d["low"] <= -.3)
    half = {n: r(same_year(d[s], m[s.to_numpy()], d.loc[s, "peak"] >= 3)[0])
            for n, s in (("early", d["y"] <= cut), ("late", d["y"] > cut))}
    return {"n": int(m.sum()), "of": int(len(d)), "gap3x": r(g3), "p3x": r(p3), **half, "gap_fell": r(g30), "p_fell": r(p30)}


def by_score(d: pd.DataFrame, k: str) -> list[dict]:
    top = 3 if k == "room" else 4
    s = d[k].clip(upper=top)
    if k == "safety":
        s = s.clip(lower=1)
    out = []
    for v, g in d.groupby(s):
        out.append({"score": int(v), "n": int(len(g)), "x2": round(float((g.peak >= 2).mean()), 3),
                    "x3": round(float((g.peak >= 3).mean()), 3), "x5": round(float((g.peak >= 5).mean()), 3),
                    "fell30": round(float((g.low <= -.3).mean()), 3)})
    return out


def run() -> dict:
    warnings.filterwarnings("ignore")
    from bagger_data import load as load_main
    from sme_data import load as load_sme
    W, S = load_main(), load_sme()
    sets = {"breakouts": (with_scores(breakouts(W)), 2019), "signals": (with_scores(scan_signals(W, S)), 2022)}
    out = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "span": {n: {"n": int(len(d)), "from": int(d["y"].min()), "to": int(d["y"].max())} for n, (d, _) in sets.items()},
           "traits": [{"trait": t, **{n: trait_row(d, need, test, cut) for n, (d, cut) in sets.items()}}
                      for t, (need, test) in TRAITS.items()]}
    for k, strong in (("room", 3), ("safety", 4)):
        out[k] = {n: by_score(d, k) for n, (d, _) in sets.items()}
        out[k + "_test"] = {}
        for n, (d, cut) in sets.items():
            m = pd.Series(True, index=d.index).where(d[k] >= strong - 1, False)
            out[k + "_test"][n] = trait_row(d.assign(_=1.0), "_", lambda _d, m=m: m, cut)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=1), encoding="utf-8")
    write_md(out)
    return out


def write_md(o: dict) -> None:
    pt = lambda v: "–" if v is None else f"{100 * v:+.0f}"                       # noqa: E731
    pc = lambda v: f"{100 * v:.0f}%"                                             # noqa: E731
    p = lambda v: "–" if v is None else "<0.001" if v < .001 else f"{v:.3f}"     # noqa: E731
    sp = o["span"]
    L = ["# Fundamentals lab: which numbers marked the bigger winners", "",
         f"Written by `bear_reversal/fund_lab.py`. {sp['breakouts']['n']:,} breakouts to a one-year high "
         f"({sp['breakouts']['from']}–{sp['breakouts']['to']}) and {sp['signals']['n']:,} scan signals "
         f"({sp['signals']['from']}–{sp['signals']['to']}) with an annual report public that day.", "",
         "Gap = points more likely to reach 3x within two years than other stocks of the same year. "
         "Early / late = the same gap up to 2019 and after (scan signals: up to 2022 and after). "
         "Fell = the gap in the chance of a 30% fall within a year.", ""]
    for n, title in (("breakouts", "Breakouts"), ("signals", "Scan signals")):
        L += [f"## {title}", "", "| Trait | Stocks | Gap to 3x | p | Early | Late | Fell 30% | p |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
        rows = [(t["trait"], t[n]) for t in o["traits"]]
        rows += [("**Room to grow 2 or more**", o["room_test"][n]), ("**Safety 3 or more**", o["safety_test"][n])]
        for t, r in rows:
            L.append(f"| {t} | {r['n']} | {pt(r['gap3x'])} | {p(r['p3x'])} | {pt(r['early'])} | {pt(r['late'])} | {pt(r['gap_fell'])} | {p(r['p_fell'])} |")
        L.append("")
    for k, title in (("room", "Room to grow"), ("safety", "Safety")):
        L += [f"## {title}, by score", "", "| Sample | Score | Stocks | Doubled | 3x | 5x | Fell 30% |", "|---|---:|---:|---:|---:|---:|---:|"]
        for n in ("breakouts", "signals"):
            for r in o[k][n]:
                s = f"{r['score']}+" if k == "room" and r["score"] == 3 else "0–1" if k == "safety" and r["score"] == 1 else str(r["score"])
                L.append(f"| {n} | {s} | {r['n']} | {pc(r['x2'])} | {pc(r['x3'])} | {pc(r['x5'])} | {pc(r['fell30'])} |")
        L.append("")
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    run()
    print(OUT_MD.read_text(encoding="utf-8"))
