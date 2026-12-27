"""Base lab: SME breakouts from the first IPO base against later bases, by how far the stock had already risen.

NSE SME 2012-24 and BSE SME 2012-24, breakouts in a washout or early bull with Rs 5 lakh a day or more traded, against ordinary
SMEs of the same board on the same day that gave no signal (unseen_lab.judge). Bases and runs: sme_base.py, the functions the
app shows. The 3x line was drawn after the first look at the results, so it is a lead and not a proven rule. Nothing here
changes a scan.

    python bear_reversal/base_lab.py        # about half a minute -> ui_data/base_lab.json, docs/SME_BASES_2026-12-27.md has the reading
"""
from __future__ import annotations

import json
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import sme_base
import unseen_data as ud
import unseen_lab as ul

OUT = Path(__file__).resolve().parent / "ui_data" / "base_lab.json"
PANELS = {"NSE 2012-19": ("nse_sme", "2012", "2020"), "BSE 2012-24": ("bse_sme", "2012", "2025"), "NSE 2020-24": (None, "2020", "2025")}
BIG = 3.0                                   # "already up a lot"
GROUPS = {"First base": lambda e: e["base"].eq("first") & e["fresh"],
          "Later base, up less than 3x": lambda e: e["base"].eq("later") & e["fresh"] & (e["base_run"] < BIG),
          "Later base, up 3x or more": lambda e: e["base"].eq("later") & e["fresh"] & (e["base_run"] >= BIG),
          "Same move, up less than 3x": lambda e: ~e["fresh"] & (e["base_run"] < BIG),
          "Same move, up 3x or more": lambda e: ~e["fresh"] & (e["base_run"] >= BIG)}


def events(S: dict, clk: pd.Series) -> tuple[pd.DataFrame, np.ndarray]:
    """Every breakout day the study counts, and the ordinary stocks (session x stock) to compare it with."""
    C, T = S["close"], S["turnover"]
    good = clk.reindex(C.index, method="ffill").isin(["WASHOUT", "EARLY BULL"]).to_numpy()
    sme = (S["is_sme"] == True).to_numpy() & C.notna().to_numpy()                       # noqa: E712
    liquid = sme & (T.rolling(60, min_periods=5).median().to_numpy() >= 5e5)
    out, fired = [], np.zeros(C.shape, bool)
    for j, k in enumerate(C.columns):
        own = np.flatnonzero(C[k].notna())
        if len(own) < 20:
            continue
        c = C[k].to_numpy(float)[own]
        days = sme_base.breakout_days(c, T[k].to_numpy(float)[own])
        fired[own[days], j] = True
        listing = bool(own[0] > 0 and k in S["facts"].index and sme[own[0], j])
        for t in days:
            i = own[t]
            if good[i] and liquid[i, j]:
                d = sme_base.describe(c, days, t, listing)
                out.append({"key": k, "i": i, "jj": j, "date": C.index[i], "base": d["base"], "base_run": d["base_run"], "fresh": d["move_start"] is None})
    return pd.DataFrame(out), liquid & ~fired


def panel(name: str) -> pd.DataFrame:
    warnings.filterwarnings("ignore")
    src, first, last = PANELS[name]
    S = ul.live_sme() if src is None else ud.load(src)
    E, ordinary = events(S, ul.market()[0])
    E = E[(E["date"] >= first) & (E["date"] < last) & (E["date"] <= ul.LAST)]
    R = ul.judge(E, ordinary, S["close"].index, ul.prices(S), "S", S["close"].columns)["rows"]
    return R.merge(E[["key", "date", "base", "base_run", "fresh"]], on=["key", "date"]).assign(sample=name)


def run() -> dict:
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(len(PANELS)) as pool:
        R = pd.concat(pool.map(panel, PANELS), ignore_index=True)
    pick = {g: R[f(R)] for g, f in GROUPS.items()}
    later = [pick["Later base, up less than 3x"], pick["Later base, up 3x or more"]]
    return {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "big": BIG,
            "groups": {g: {**ul.score(r), "stocks": int(r["key"].nunique()), "samples": {n: ul.score(r[r["sample"] == n]) for n in PANELS}} for g, r in pick.items()},
            "less_minus_more": ul.against_others(*later)}


if __name__ == "__main__":
    o = run()
    OUT.write_text(json.dumps(o, indent=1, allow_nan=False), encoding="utf-8")
    for g, s in o["groups"].items():
        print(f"{g:30s} {s['n']:5d} signals  3x {ul.pct(s['x3'])} v {ul.pct(s['o3'])}  2x {ul.pct(s['x2'])} v {ul.pct(s['o2'])}  "
              f"fell 30% {ul.pct(s['fell'])} v {ul.pct(s['o_fell'])}  sure {ul.pct(s['sure3'])}")
    print("same quarter, under 3x minus 3x and more:", o["less_minus_more"])
