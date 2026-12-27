"""First or later base, and how far an SME had already risen, for every SME signal.

Information only: no scan, order or queue reads it. Tested in base_lab.py, which uses these same functions.

  breakout day  close above every close of the 252 sessions before it (15 at least), on 1.5x the 20-day median traded value
  base          more than 40 of the stock's own sessions without a breakout day; the first one of a listing is its IPO base
  run           the highest close over the lowest one before it, up to the last breakout day: how far it had already risen
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LOOKBACK, YOUNGEST, VOL, QUIET = 252, 15, 1.5, 40


def breakout_days(close: np.ndarray, traded: np.ndarray) -> np.ndarray:
    """Positions of the breakout days in one stock's own sessions."""
    high = pd.Series(close).shift(1).rolling(LOOKBACK, min_periods=YOUNGEST).max().to_numpy()
    usual = pd.Series(traded).shift(1).rolling(20, min_periods=5).median().to_numpy()
    return np.flatnonzero((close > high) & (usual > 0) & (traded >= VOL * usual))


def describe(close: np.ndarray, days, t: int, listing: bool = True) -> dict:
    """The base the breakout on session t came out of. `days` = breakout days, `listing` = the closes start on the listing
    day. base: "first", "later" or None (nothing on file before the prices start). base_run: how far it had risen.
    move_start: the session its move began, None when that is t itself."""
    before = [int(d) for d in days if d < t]
    start = t
    for d in reversed(before):
        if start - d > QUIET:
            break
        start = d
    risen = np.maximum.accumulate(close[:t + 1] / np.minimum.accumulate(close[:t + 1]))
    run = risen[before[-1]] if before else risen[t - QUIET] if t > QUIET else 1.0
    later = any(d < start for d in before)
    return {"base": "later" if later else "first" if listing else None, "base_run": round(float(run), 2),
            "move_start": start if start < t else None}


def listings() -> set[str]:
    """SMEs whose listing is on file (ipo_data). A symbol that appears later may only be a new name."""
    from ipo_data import STATE
    p = STATE / "table.parquet"
    if not p.exists():
        return set()
    t = pd.read_parquet(p, columns=["key", "board"])
    return set(t.loc[t["board"] == "SME", "key"].astype(str))


def reader(w: dict, fired: pd.DataFrame | None = None):
    """f(symbol, session) -> describe() on an SME panel (sme_data.load), dates as text. `fired` = the scan's own breakouts,
    counted as breakout days too, so signals of one move stay together."""
    dates, seen, known = w["close"].index, {}, None

    def read(symbol: str, i: int) -> dict:
        nonlocal known
        if known is None:
            known = listings()
        if symbol not in seen:
            x = w["close"][symbol]
            own = np.flatnonzero(x.notna())
            close = x.to_numpy(float)[own]
            days = breakout_days(close, w["turnover"][symbol].to_numpy(float)[own])
            if fired is not None:
                days = np.union1d(days, np.flatnonzero(fired[symbol].to_numpy()[own]))
            seen[symbol] = own, close, days
        own, close, days = seen[symbol]
        t = int(np.searchsorted(own, i))
        if t >= len(own) or own[t] != i:
            return {}
        d = describe(close, days, t, bool(own[0] > 0 and symbol in known))
        since = d.pop("move_start")
        return {**d, "move_since": None if since is None else str(dates[own[since]].date())}
    return read
