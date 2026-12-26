"""Full-market, corporate-action-adjusted daily panel for the multibagger work.

Why this exists: the next-bull watch used RAW bhavcopy closes, so a 1:10 split
looked like a -90% crash. On 2026-10-30, 4 of its 6 names (ROLEXRINGS, AJMERA,
ANDHRSUGAR, JTLIND) were split/bonus artifacts, not deep declines.

Sources (read-only; nothing under data/ is written):
  1. data/raw/bhavcopy/YYYY/*.parquet  — every NSE EQ/BE/BZ line since 2014,
     incl. later-delisted stocks (survivorship-free, keyed by ISIN[:9])
  2. data/processed/bhavcopy_panel.parquet — sec_bhavdata_full since 2020: fresher
     sessions than (1) and the daily DELIVERY % (not in (1))
Adjustment reuses scanner.data.pit.back_adjust (NSE corporate-action record,
then adjusted prevclose, then standard-ratio opening gaps).

Wide date x key frames cached under bear_reversal/state/bagger_panel/ and rebuilt
when either source has a newer session.

    python bear_reversal/bagger_data.py      # build / refresh the cache
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
for p in (str(HERE), str(REPO)):
    if p not in sys.path:
        sys.path.insert(0, p)

CACHE = HERE / "state" / "bagger_panel"
FIELDS = ("open", "high", "low", "close", "turnover")
MAINBOARD = {"EQ", "BE", "BZ", "BT"}
FUND_SUFFIXES = ("IETF", "ETF", "BEES", "GOLDF", "GOLDHALF", "GOLD", "NIFTY",
                 "MON100", "MOM50", "MOM100", "LIQUID")
NEW_PREFIX = "NEW:"                  # temporary key of a stock whose ISIN is not on file yet


def _sources():
    from scanner.config import get_settings
    s = get_settings()
    return s.raw_dir / "bhavcopy", s.processed_dir / "bhavcopy_panel.parquet"


def _ipo_symbols() -> set[str]:
    """Main-board symbols on NSE's cached new-issue list (ipo_data.py downloads it)."""
    p = HERE / "state" / "ipo" / "nse_past_issues.json"
    if not p.exists():
        return set()
    return {str(r.get("symbol") or "").strip().upper()
            for r in json.loads(p.read_text(encoding="utf-8"))
            if r.get("securityType") in ("EQ", "BE", "Equity")}


def identify_new(pn: pd.DataFrame, isin_of: pd.Series, ipo: set[str]) -> dict[str, str]:
    """Identity for main-board symbols the ISIN files have not seen yet: {symbol: isin}.

    `pn` = every NSE line (date, symbol, series, prev_close, close). sec_bhavdata_full has no
    ISIN, so a stock that lists, is renamed or moves up from the SME board after the last ISIN
    file used to vanish from every scan. Until its ISIN file arrives a symbol counts when it is
      * a rename: an old symbol stopped trading the session before, at exactly this symbol's
        previous close -> it keeps the old ISIN and with it the price history;
      * on NSE's new-issue list, or it traded on the SME board before -> "NEW:<symbol>".
    Everything else (ETFs, rights entitlements, demerged lines) stays out."""
    pn = pn[pn["series"].isin(MAINBOARD | {"SM", "ST"})]
    main = pn[pn["series"].isin(MAINBOARD) & ~pn["symbol"].isin(isin_of.index)]
    if main.empty:
        return {}
    first = main.sort_values("date").drop_duplicates("symbol").set_index("symbol")
    was_sme = set(pn.loc[pn["series"].isin({"SM", "ST"}), "symbol"])
    ends = pn.sort_values("date").drop_duplicates("symbol", keep="last").set_index("symbol")
    ends = ends[ends.index.isin(isin_of.index)]
    days = np.sort(pn["date"].unique())
    out = {}
    for sym, r in first.iterrows():
        if sym in was_sme or sym in ipo:
            out[sym] = NEW_PREFIX + sym
            continue
        i = days.searchsorted(np.datetime64(r["date"])) - 1
        if i < 0:
            continue
        old = ends[(ends["date"] == days[i]) & ((ends["close"] - r["prev_close"]).abs() < 0.006)]
        if len(old) == 1:
            out[sym] = isin_of[old.index[0]]
    return out


def _load_raw() -> pd.DataFrame:
    root, panel_path = _sources()
    files = sorted(root.glob("*/*.parquet"))
    raw = pd.concat((pd.read_parquet(f) for f in files), ignore_index=True)
    raw = raw[raw["isin"].astype(str).str.startswith("INE")]
    # sessions without an ISIN file come from the sec_bhavdata_full panel (ISIN via the latest
    # symbol map, else identify_new)
    if panel_path.exists():
        pn = pd.read_parquet(panel_path, columns=["date", "symbol", "series", "prev_close", "open",
                                                  "high", "low", "close", "quantity",
                                                  "turnover_inr"])
        isin_of = (raw.sort_values("date").drop_duplicates("symbol", keep="last")
                      .set_index("symbol")["isin"])
        pn = pn[pn["date"] > raw["date"].max() - pd.Timedelta(days=400)]
        new = identify_new(pn, isin_of, _ipo_symbols())
        pn = pn[~pn["date"].isin(raw["date"].unique()) & pn["series"].isin(MAINBOARD)]
        pn = pn.assign(isin=pn["symbol"].map({**isin_of.to_dict(), **new})).dropna(subset=["isin"])
        pn = pn.rename(columns={"prev_close": "prevclose", "quantity": "volume",
                                "turnover_inr": "turnover"})
        raw = pd.concat([raw, pn[raw.columns.intersection(pn.columns)]], ignore_index=True)
    raw["date"] = pd.to_datetime(raw["date"]).astype("datetime64[ns]")
    raw["key"] = raw["isin"].where(raw["isin"].str.startswith(NEW_PREFIX), raw["isin"].str[:9])
    return (raw.sort_values("turnover", ascending=False)
               .drop_duplicates(["date", "key"]).sort_values(["key", "date"])
               .reset_index(drop=True))


def _stamp() -> dict:
    root, panel_path = _sources()
    newest = max((f.stat().st_mtime for f in root.glob("*/*.parquet")), default=0)
    from scanner.data.corporate_actions import cache_dir
    return {"raw_mtime": newest,
            "actions_mtime": max((f.stat().st_mtime for f in cache_dir().glob("*.json")), default=0),
            "panel_mtime": panel_path.stat().st_mtime if panel_path.exists() else 0}


def build(force: bool = False) -> Path:
    stamp_path = CACHE / "stamp.json"
    stamp = _stamp()
    if not force and stamp_path.exists() and json.loads(stamp_path.read_text()) == stamp:
        return CACHE
    from scanner.data.corporate_actions import load_events
    from scanner.data.pit import back_adjust

    raw = _load_raw()
    names = raw.groupby("key")["symbol"].last()
    adj = back_adjust(raw, load_events())
    CACHE.mkdir(parents=True, exist_ok=True)
    for c in FIELDS:
        w = adj.pivot(index="date", columns="key", values=c).sort_index()
        w.to_parquet(CACHE / f"{c}.parquet")
    # the price actually quoted that day: price-level rules (<= Rs 200) must use this, since
    # back-adjusted prices of stocks that LATER split/bonused look artificially low
    (raw.pivot(index="date", columns="key", values="close").sort_index()
        .to_parquet(CACHE / "close_raw.parquet"))

    # delivery % (2020+) re-keyed symbol -> key; split days don't distort a percentage
    _, panel_path = _sources()
    if panel_path.exists():
        pn = pd.read_parquet(panel_path, columns=["date", "symbol", "series", "deliv_per"])
        pn = pn[pn["series"].isin(MAINBOARD)].dropna(subset=["deliv_per"])
        key_of = raw.drop_duplicates(["symbol", "key"], keep="last").set_index("symbol")["key"]
        pn = pn.assign(key=pn["symbol"].map(key_of)).dropna(subset=["key"])
        pn["date"] = pd.to_datetime(pn["date"]).astype("datetime64[ns]")
        d = (pn.drop_duplicates(["date", "key"])
               .pivot(index="date", columns="key", values="deliv_per").sort_index())
        d.to_parquet(CACHE / "deliv.parquet")
    pd.DataFrame({"key": names.index, "symbol": names.to_numpy()}).to_parquet(
        CACHE / "keys.parquet", index=False)
    # every (symbol, key) pair with its first session: ipo_data.py matches listings with it
    (raw.groupby(["symbol", "key"], as_index=False)["date"].min()
        .to_parquet(CACHE / "symbol_keys.parquet", index=False))
    n_adj = int((adj["factor"] != 1.0).sum())
    stamp_path.write_text(json.dumps(stamp))
    (CACHE / "summary.json").write_text(json.dumps({
        "first": str(adj["date"].min().date()), "last": str(adj["date"].max().date()),
        "stocks": int(adj["key"].nunique()), "corporate_action_adjustments": n_adj}, indent=1))
    return CACHE


def load() -> dict[str, pd.DataFrame]:
    """{'close','high','low','open','turnover','deliv','close_raw','mcap'} wide frames +
    'symbol' Series(key->sym). close_raw = the unadjusted price quoted on that day; mcap =
    market cap in Rs crore (bagger_mcap.py; None before its first download)."""
    if not (CACHE / "symbol_keys.parquet").exists():
        build(force=True)
    build()
    out = {c: pd.read_parquet(CACHE / f"{c}.parquet") for c in FIELDS}
    out["close_raw"] = pd.read_parquet(CACHE / "close_raw.parquet").reindex(
        index=out["close"].index, columns=out["close"].columns)
    dp = CACHE / "deliv.parquet"
    out["deliv"] = (pd.read_parquet(dp) if dp.exists() else pd.DataFrame(index=out["close"].index)
                    ).reindex(index=out["close"].index, columns=out["close"].columns)
    k = pd.read_parquet(CACHE / "keys.parquet")
    out["symbol"] = k.set_index("key")["symbol"].reindex(out["close"].columns)
    # market cap (Rs cr) from NSE share counts; absent until bagger_mcap.py has downloaded
    from bagger_mcap import RAW, load as load_mcap
    out["mcap"] = load_mcap(out) if any(RAW.glob("*.parquet")) else None
    return out


def is_fund(symbol: str) -> bool:
    return str(symbol).upper().endswith(FUND_SUFFIXES)


if __name__ == "__main__":
    import time
    t0 = time.time()
    build(force="--force" in sys.argv)
    print(json.loads((CACHE / "summary.json").read_text()), f"{time.time() - t0:.0f}s")
    w = load()
    sym = w["symbol"]
    for s in ("ROLEXRINGS", "AJMERA", "ANDHRSUGAR", "JTLIND", "JUNIPER", "MANINFRA"):
        k = sym[sym == s].index
        if len(k):
            c = w["close"][k[0]].dropna()
            print(f"{s:12s} last {c.iloc[-1]:8.1f}  max since 2020 {c['2020':].max():8.1f}  "
                  f"dd {c.iloc[-1] / c['2020':].max() - 1:+.0%}")
