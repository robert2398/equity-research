"""Bull-start tracker: breadth since 2015, every past start signal and what followed it.

The signal itself lives in market_ladder.start_frame: breadth (share of NSE main-board stocks above
their own 200-DMA) has to hold a line for five sessions within nine months of a washout. GET READY is
45%, START CONFIRMED is 60%. This module writes what the tracker page and the Today alert show.
It is information only: no scan and no position size uses it.

Returns are for an equal-weight index of the stocks trading Rs 1 crore or more a day, before costs.
Limits: six confirmed starts since 2015, and the two lines were chosen on those same years. On 2000-2014,
which they had never seen, five of eight worked (bull_start_old.py, docs/BREADTH_AUDIT_2026-12-26.md).

    python bear_reversal/bull_start.py      # write ui_data/bull_start.json and print the record
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import market_ladder as ml                                             # noqa: E402

OUT = HERE / "ui_data" / "bull_start.json"
SINCE = "2015-01-01"
MIN_TV = 1e7                  # Rs 1 crore a day, 60-session median: stocks the return index holds
BAD_MOVE = 0.5                # a one-day move past 50% is a data fault, not a return
HALF_YEAR, YEAR = 126, 252    # sessions
WORKED = 0.25                 # a start worked if the index is at least this much higher a year later


def market_index(close: pd.DataFrame, turnover: pd.DataFrame, since: str = SINCE, top: int | None = None) -> pd.Series:
    """Equal-weight index of liquid stocks, held as of the previous session (no look-ahead). Liquid is
    MIN_TV a day, or the `top` most traded stocks of the day when that is given."""
    from_day = close.index.searchsorted(pd.Timestamp(since)) - 70      # 60 sessions of turnover, plus slack
    c, tv = close.iloc[max(0, from_day):], turnover.iloc[max(0, from_day):]
    r = c / c.ffill(limit=5).shift(1) - 1
    r = r.where(r.abs() <= BAD_MOVE)
    usual = tv.rolling(60, min_periods=30).median().where(c.notna())
    member = usual >= MIN_TV if top is None else usual.rank(axis=1, ascending=False) <= top
    day = r.where(member.shift(1, fill_value=False)).mean(axis=1).fillna(0.0)
    return (1 + day).cumprod()


def after(index: pd.Series, day: pd.Timestamp) -> dict:
    """What the index did after a signal: 6 and 12 months, and the deepest fall below the signal-day
    level in the first six months. `complete` is False while a year has not passed yet."""
    x = index.to_numpy()
    i = index.index.get_loc(day)
    ret = lambda h: round(float(x[i + h] / x[i] - 1), 4) if i + h < len(x) else None
    return {"date": str(day.date()), "m6": ret(HALF_YEAR), "m12": ret(YEAR),
            "worst": round(float(min(0.0, x[i:i + HALF_YEAR + 1].min() / x[i] - 1)), 4),
            "to_date": round(float(x[-1] / x[i] - 1), 4), "complete": i + YEAR < len(x)}


def every_day(index: pd.Series, days: pd.DatetimeIndex) -> dict:
    """What followed an ordinary day of the same years: the yardstick for the signals."""
    at = index.index.get_indexer(days)
    x = index.to_numpy()
    year = pd.Series([x[i + YEAR] / x[i] - 1 for i in at if i + YEAR < len(x)])
    half = pd.Series([x[i + HALF_YEAR] / x[i] - 1 for i in at if i + HALF_YEAR < len(x)])
    worst = pd.Series([min(0.0, x[i:i + HALF_YEAR + 1].min() / x[i] - 1) for i in at])
    return {"days": len(at), "worked": round(float((year >= WORKED).mean()), 4), "m6": round(float(half.median()), 4),
            "m12": round(float(year.median()), 4), "worst": round(float(worst.median()), 4)}


def recoveries(f: pd.DataFrame, s: pd.DataFrame, index: pd.Series, since: str = SINCE) -> list[dict]:
    """One row per recovery that gave a signal: the washout low before it, then the first GET READY
    and the START CONFIRMED, with the sessions from the low and the index gain by then."""
    out = []
    s = s.loc[s.index >= pd.Timestamp(since)]
    for leg, g in s[s["leg"] > 0].groupby("leg"):
        ready = g.index[g["signal"] != "NOT YET"]
        if not len(ready):
            continue
        start = g.index[g["signal"] == "START CONFIRMED"]
        low_day = f["b200"].loc[g.index[0]:ready[0]].idxmin()
        row = {"low_date": str(low_day.date()), "low": round(float(f["b200"][low_day]), 4)}
        for name, days in (("ready", ready), ("start", start)):
            if not len(days):
                row[name] = None
                continue
            wait = f.index.get_loc(days[0]) - f.index.get_loc(low_day)
            row[name] = {**after(index, days[0]), "wait": int(wait),
                         "gain_from_low": round(float(index[days[0]] / index[low_day] - 1), 4)}
        out.append(row)
    return out


def build(px, as_of=None) -> dict:
    """Payload for the page from a bagger_lab.Panel."""
    cfg = ml.config()
    f = ml.frame(px.breadth200, cfg, px.breadth_stocks)
    index = market_index(px.close, pd.DataFrame(px.tv, index=px.dates, columns=px.close.columns))
    if as_of is not None:
        f, index = f.loc[:pd.Timestamp(as_of)], index.loc[:pd.Timestamp(as_of)]
    s = ml.start_frame(f, cfg)
    shown = f["b200"].loc[SINCE:]
    return {"as_of": str(f.index[-1].date()),
            "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "status": ml.slim(ml.summary(f, cfg)),
            "lines": {"ready": cfg["prove_it"], "confirmed": cfg["confirmed"], "washout": cfg["washout"],
                      "hold": int(cfg["hold"])},
            "worked": WORKED, "every_day": every_day(index, shown.index),
            "series": {"dates": [str(d.date()) for d in shown.index],
                       "breadth200": [None if pd.isna(v) else round(float(v), 4) for v in shown]},
            "recoveries": recoveries(f, s, index)[::-1]}


def write(px, as_of=None) -> dict:
    out = build(px, as_of)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    os.replace(tmp, OUT)
    return out


if __name__ == "__main__":
    from bagger_data import load
    from bagger_lab import Panel
    d = write(Panel(load()))
    print(d["as_of"], d["status"]["headline"], "|", d["status"]["start"]["text"])
    pct = lambda v: "   -" if v is None else f"{v:+4.0%}"
    for r in reversed(d["recoveries"]):
        print(f"low {r['low_date']} {r['low']:.0%}", *(
            f"| {k} {r[k]['date']} after {r[k]['wait']:3d}, up {pct(r[k]['gain_from_low'])}: "
            f"6m {pct(r[k]['m6'])} 12m {pct(r[k]['m12'])} worst {pct(r[k]['worst'])}"
            if r[k] else f"| {k} never" for k in ("ready", "start")))
