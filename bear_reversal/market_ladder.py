"""Market ladder: how far the recovery from a breadth washout has got, and how much of a
position that justifies.

Why (docs/SCAN_AUDIT_2026-11-10.md): the bull clock calls any 10-point bounce off a 6-month low
an early bull, so it read washout / early bull through the whole 2018-19 and 2025-26 bear
markets. Splitting the nine months after a washout by how far breadth (share of stocks above
their 200-DMA) has recovered separated the real bull starts (2016, 2020, 2022-23) from those:

    WASHOUT      under 35% within 9 months, not yet 10 points off that low
    ATTEMPT      10 points off the low, still under 45%
    PROVE IT     45% to 60%
    CONFIRMED    60% or more (never reached in 2018, 2019, 2025 or 2026)
    MATURE BULL  70% or more with no washout in 9 months
    NEUTRAL      everything else

The ladder never creates a buy signal. It sizes the signals a scan already calls a buy: a pilot
position in WASHOUT / ATTEMPT, half in PROVE IT, full in CONFIRMED. A signal that fired on a
lower rung is topped up when the market climbs, for `carry_sessions` after its first signal;
after that an unconfirmed signal keeps the size it has (signal_ledger.view).

Evidence and limits: three or four real episodes since 2015. Signals bought on the confirmation
day instead of the signal day doubled about as often (Next Bull 56% vs 58%, SME BUY 72% vs 72%),
and no signal of 2018-19 or 2025 would have been bought at full size. The sizes are untested
defaults, set in bear_reversal.yaml under `ladder:`. By default the ladder sizes Next Bull and
SME BUY signals; the IPO rule was not regime-sensitive in the audit, so it is shown there as
context only (`apply_to`).

The start signal (docs/BREADTH_AUDIT_2026-12-26.md) answers a different question: has a bull run
started? It wants breadth to HOLD a line for `hold` sessions inside the nine months after a
washout: GET READY at 45%, START CONFIRMED at 60%. It is information only and sizes nothing.
Six starts since 2015; four made 29-73% in a year, the two of 2015 made 2-5% after falls of 20-21%.

Hard-vetoed Next Bull names (grade X) are a skip on every rung. Until 26 Dec 2026 a name with one hard veto
was taken at half size in PROVE IT and CONFIRMED; it made no clear difference to a 20-stock book
(leader_lab.py), so it was dropped.

    python bear_reversal/market_ladder.py      # print today's rung and write ui_data/market_ladder.json
"""
from __future__ import annotations

import json
import os
import sys
from bisect import bisect_right
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

PATH = HERE / "ui_data" / "market_ladder.json"
STATES = ("WASHOUT", "ATTEMPT", "PROVE IT", "CONFIRMED", "MATURE BULL", "NEUTRAL")
CYCLE = STATES[:4]                    # the rungs of a recovery; the others are outside one
HISTORY = 520                         # sessions kept in the file (the ledger looks back a year)
DEFAULTS = {
    "window": 189,                    # sessions (~9 months) a washout keeps a recovery "young"
    "washout": 0.35,                  # breadth under this within the window starts a cycle
    "recovery": 0.10,                 # points off the window low before it counts as an attempt
    "prove_it": 0.45,
    "confirmed": 0.60,
    "mature": 0.70,
    "hold": 5,                        # sessions in a row at a line before the start signal counts
    "size": {"WASHOUT": 0.25, "ATTEMPT": 0.25, "PROVE IT": 0.50, "CONFIRMED": 1.0},
    "carry_sessions": 126,            # an unconfirmed signal is topped up for this long, then left
    "apply_to": ["main", "sme"],      # ledger boards the ladder sizes (add "ipo" to size IPO signals)
}
NOTE = {
    "WASHOUT": "sold out and not yet turning: pilot size only. The same state paid most in 2020 and "
               "lost most in 2018, and the two look alike on the day",
    "ATTEMPT": "a bounce of 10 points off the low, breadth still under 45%: pilot size only. Every "
               "failed rally of 2018-19 and 2025-26 got this far",
    "PROVE IT": "breadth 45-60%: half size. The 2025 and 2026 rallies stalled here at 53-54%",
    "CONFIRMED": "breadth 60% or more within 9 months of a washout: full size. Not reached in 2018, "
                 "2019, 2025 or 2026. Seven times since 2015: four became big runs, three made -3% to +5% "
                 "in a year after falls of 15-22%",
    "MATURE BULL": "most stocks already above their 200-DMA and no recent washout: Next Bull and SME "
                   "signals lost here in both lab halves, so no new positions",
    "NEUTRAL": "no washout in 9 months and no broad advance: no new positions",
    "UNKNOWN": "not enough price history for a breadth reading",
}


HEADLINE = {"WASHOUT": "Washout", "ATTEMPT": "Recovery attempt", "PROVE IT": "Recovery not yet proven",
            "CONFIRMED": "Broad recovery", "MATURE BULL": "Mature bull market",
            "NEUTRAL": "No recovery under way", "UNKNOWN": "Not enough price history"}
SIGNALS = ("NOT YET", "GET READY", "START CONFIRMED")
TREND_SESSIONS = 20                   # direction = change in breadth over this many sessions
TREND_PP = 3.0                        # ... of at least this many points
ALERT_SESSIONS = 5                    # a crossed line stays on the Today page this long


def _key(state: str) -> str:
    return state.lower().replace(" ", "_")


def config() -> dict:
    """Defaults overridden by the `ladder:` block of bear_reversal.yaml (sizes by state name,
    e.g. `size: {prove_it: 0.5}`)."""
    cfg = {**DEFAULTS, "size": dict(DEFAULTS["size"]), "apply_to": list(DEFAULTS["apply_to"])}
    by_key = {_key(s): s for s in CYCLE}
    try:
        import yaml
        with (HERE / "bear_reversal.yaml").open(encoding="utf-8") as fh:
            user = (yaml.safe_load(fh) or {}).get("ladder") or {}
    except Exception:
        user = {}
    for k, v in user.items():
        if k == "size":
            for name, frac in (v or {}).items():
                state = by_key.get(_key(str(name)))
                if state is None:
                    raise ValueError(f"ladder.size: unknown state {name!r}")
                cfg["size"][state] = float(frac)
        elif k in cfg:
            cfg[k] = list(v) if k == "apply_to" else type(DEFAULTS[k])(v)
    for state, frac in cfg["size"].items():
        if not 0 <= frac <= 1:
            raise ValueError(f"ladder.size for {state} must be between 0 and 1")
    return cfg


def above_200dma(close: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """(stocks above their own 200-DMA, stocks counted) on every session: the one breadth number.
    A stock counts when it traded that day and in at least 160 of the last 200 sessions. Same
    rule as bagger_lab.Panel.breadth200, which the scans use."""
    c = close.astype("float32")
    mean = c.rolling(200, min_periods=160).mean()
    valid = mean.notna() & c.notna()
    return ((c > mean) & valid).sum(axis=1), valid.sum(axis=1)


def frame(breadth200: pd.Series, cfg: dict | None = None, stocks: pd.Series | None = None) -> pd.DataFrame:
    """The rung on every session: b200, low (window minimum), state, size, cycle_start, stocks.
    Point-in-time: each row uses breadth up to that session only."""
    c = cfg or config()
    b = pd.Series(breadth200, dtype="float64")
    b = b.where(b.cumsum() > 0)                       # before the 200-DMA exists: no reading
    low = b.rolling(int(c["window"]), min_periods=1).min()
    in_cycle = (low < c["washout"]).fillna(False)
    state = np.select(
        [b.isna(), in_cycle & (b >= c["confirmed"]), in_cycle & (b >= c["prove_it"]),
         in_cycle & (b - low >= c["recovery"]), in_cycle, b >= c["mature"]],
        ["UNKNOWN", "CONFIRMED", "PROVE IT", "ATTEMPT", "WASHOUT", "MATURE BULL"], "NEUTRAL")
    out = pd.DataFrame({"b200": b, "low": low, "state": state}, index=b.index)
    out["size"] = out["state"].map(c["size"]).fillna(0.0)
    run = (in_cycle != in_cycle.shift()).cumsum()
    start = pd.Series(out.index, index=out.index).groupby(run).transform("first")
    out["cycle_start"] = start.where(in_cycle)
    out["stocks"] = np.nan if stocks is None else pd.Series(stocks).reindex(b.index)
    return out


def start_frame(f: pd.DataFrame, cfg: dict | None = None) -> pd.DataFrame:
    """The start signal on every session, point-in-time: signal, ready_run and start_run (sessions
    in a row at or above each line, inside a recovery cycle), below_run (in a row under the 45%
    line) and leg (one recovery: a washout and what followed; 0 outside a cycle).

      GET READY        breadth held `prove_it` for `hold` sessions; off after as many below it
      START CONFIRMED  breadth held `confirmed` for `hold` sessions; stays on while the cycle lasts
    A close under `washout` ends both and starts a new leg."""
    c = cfg or config()
    hold, ready_at, start_at = int(c["hold"]), c["prove_it"], c["confirmed"]
    b, cyc = f["b200"].to_numpy(dtype=float), f["cycle_start"].notna().to_numpy()
    rows, sig, up, top, down, leg, used, was_in = [], "NOT YET", 0, 0, 0, 0, False, False
    for x, inside in zip(b, cyc):
        if not inside or np.isnan(x):
            sig, up, top, down, used = "NOT YET", 0, 0, 0, False
        else:
            if not was_in or (used and x < c["washout"]):
                leg, used = leg + 1, False
            up = up + 1 if x >= ready_at else 0
            top = top + 1 if x >= start_at else 0
            down = down + 1 if x < ready_at else 0
            if x < c["washout"]:
                sig = "NOT YET"
            elif top >= hold:
                sig = "START CONFIRMED"
            elif sig == "NOT YET" and up >= hold:
                sig = "GET READY"
            elif sig == "GET READY" and down >= hold:
                sig = "NOT YET"
            used = used or sig != "NOT YET"
        was_in = inside
        rows.append((sig, up, top, down, leg if inside else 0))
    return pd.DataFrame(rows, columns=["signal", "ready_run", "start_run", "below_run", "leg"], index=f.index)


def _pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def _day(d: pd.Timestamp) -> str:
    return f"{d.day} {d:%b %Y}"


def start_status(f: pd.DataFrame, cfg: dict | None = None) -> dict:
    """Has a bull run started? Today's start signal, what each line still needs, and the alert the
    Today page shows for a few sessions after a line is crossed."""
    c = cfg or config()
    s, hold = start_frame(f, c), int(c["hold"])
    now, b = s.iloc[-1], f["b200"].iloc[-1]
    n = f["stocks"].iloc[-1]
    inside = pd.notna(f["cycle_start"].iloc[-1])

    def line(level: float, run: int) -> dict:
        gap = max(0.0, level - b) if pd.notna(b) else np.nan
        return {"needs": level, "gap_pp": None if np.isnan(gap) else round(float(100 * gap), 1), "run": int(run),
                "stocks_short": None if np.isnan(gap) or pd.isna(n) else int(np.ceil(gap * n - 1e-9))}

    ready, start = line(c["prove_it"], now["ready_run"]), line(c["confirmed"], now["start_run"])
    prev = s["signal"].shift()
    turned = s.index[(s["signal"] != prev) & prev.notna()]
    on = lambda name: s.index[(s["signal"] == name) & (prev != name)]
    last = lambda name: str(on(name)[-1].date()) if len(on(name)) else None
    sig = str(now["signal"])
    since = turned[-1] if len(turned) else None
    age = None if since is None else int(len(s.loc[since:]) - 1)

    def needs(x: dict, name: str) -> str:
        if x["run"]:
            return f"{name}: above {_pct(x['needs'])} for {x['run']} of the {hold} sessions it needs"
        short = f", about {x['stocks_short']:,} more stocks" if x["stocks_short"] else ""
        return f"{name} needs {_pct(x['needs'])} for {hold} sessions: {x['gap_pp']:.1f} points to go{short}"

    if pd.isna(b):
        text = "There is no breadth reading for this session."
    elif sig == "START CONFIRMED":
        text = f"Start confirmed on {_day(since)}: breadth held {_pct(c['confirmed'])} for {hold} sessions."
    elif sig == "GET READY":
        text = f"Get ready since {_day(since)}. " + needs(start, "Start confirmed") + "."
        if now["below_run"]:
            text += (f" Breadth has been under {_pct(c['prove_it'])} for {now['below_run']} sessions; "
                     f"{hold} end the signal.")
    elif not inside:
        text = "There was no washout in the last nine months, so there is no new start to wait for."
    else:
        text = "No start signal. " + needs(ready, "Get ready") + "."

    alert = None
    if age is not None and age < ALERT_SESSIONS and sig != "NOT YET":
        what = "The bull start is confirmed" if sig == "START CONFIRMED" else "Get ready"
        level = c["confirmed"] if sig == "START CONFIRMED" else c["prove_it"]
        alert = {"tone": "good", "text": f"{what}: breadth held {_pct(level)} for {hold} sessions on {_day(since)}."}
    elif age is not None and age < ALERT_SESSIONS and pd.notna(b):
        alert = {"tone": "warn", "text": f"The start signal ended on {_day(since)}: breadth is back to {100 * b:.1f}%."}
    for x, name, open_ in ((start, "start confirmed", sig != "START CONFIRMED"), (ready, "get ready", sig == "NOT YET")):
        if open_ and x["run"] and (alert is None or name == "start confirmed"):
            alert = {"tone": "good", "text": f"Breadth is above {_pct(x['needs'])}: day {x['run']} of the "
                                             f"{hold} needed for \"{name}\"."}
            break
    return {"signal": sig, "since": None if since is None or sig == "NOT YET" else str(since.date()),
            "hold": hold, "ready": ready, "confirmed": start, "in_cycle": bool(inside),
            "last_ready": last("GET READY"), "last_start": last("START CONFIRMED"),
            "ended": str(since.date()) if sig == "NOT YET" and since is not None else None,
            "text": text, "alert": alert, "guide": guide(s, f["b200"], c)}


def guide(s: pd.DataFrame, b200: pd.Series, cfg: dict | None = None) -> dict:
    """The Bull Start page's one plain answer, from start_frame's rows: {step, title, text}.

      wait    under 45%, or not yet five closes at it     make a list
      enter   GET READY                                   start entering
      full    START CONFIRMED                             the run is broad
      none    no washout in the last nine months: there is no start to wait for
    Five closes back under 45% mean wait again, also after a confirmed start."""
    c = cfg or config()
    now, b, hold = s.iloc[-1], b200.iloc[-1], int(c["hold"])
    low, high = _pct(c["prove_it"]), _pct(c["confirmed"])
    prev = s["signal"].shift()
    on = {k: s.index[(s["signal"] == k) & (prev != k)] for k in SIGNALS}
    ready, start = (on[k][-1] if len(on[k]) else None for k in SIGNALS[1:])
    under = int(now["below_run"])
    slipping = (f" Careful: breadth has closed under {low} for {under} day{'s' if under > 1 else ''}. "
                f"{hold} in a row end the signal.") if under else ""
    if pd.isna(b):
        return {"step": "none", "title": "No reading today", "text": "There is no breadth number for this day."}
    if now["signal"] == "START CONFIRMED" and under < hold:
        return {"step": "full", "title": "The bull run is confirmed",
                "text": f"Breadth closed at {high} or more for {hold} days in a row by {_day(start)}." + slipping}
    if now["signal"] == "GET READY":
        more = (f" It has closed above {high} for {now['start_run']} of the {hold} days that confirm the run."
                if now["start_run"] else f" Next: {hold} closes in a row at {high} or more confirm the run.")
        return {"step": "enter", "title": "A bull run may be starting",
                "text": f"Breadth closed at {low} or more for {hold} days in a row by {_day(ready)}." + (slipping or more)}
    if now["signal"] == "START CONFIRMED":
        return {"step": "wait", "title": "The run has faded: stop new buying",
                "text": f"The start was confirmed on {_day(start)}, but breadth has closed under {low} for {under} days in a row."}
    if not now["leg"]:
        return {"step": "none", "title": "No new start to wait for",
                "text": f"Breadth has not been under {_pct(c['washout'])} in the last nine months. This guide only covers the "
                        "start of a run."}
    if now["ready_run"]:
        return {"step": "wait", "title": f"Day {now['ready_run']} of {hold} above {low}",
                "text": f"Wait for {hold} closes in a row before acting."}
    text = f"Watch for {hold} closes in a row at {low} or more."
    if ready is not None and (start is None or start < ready):
        ended = on["NOT YET"][-1]
        text += f" The last try, on {_day(ready)}, was a false start: it ended on {_day(ended)}."
    return {"step": "wait", "title": "No start yet: make your list", "text": text}


def label(size: float, state: str) -> str:
    """What a buy of that size is called on that rung: WATCH (none), PILOT, ADD, FULL."""
    if state not in CYCLE or size <= 0:
        return "WATCH"
    if size >= 1:
        return "FULL"
    return "PILOT" if state in ("WASHOUT", "ATTEMPT") or size <= 0.25 else "ADD"


def stage(state: str, cfg: dict | None = None) -> tuple[str, float]:
    """(label, size) for a buy signal on that rung: WATCH 0, PILOT, ADD, FULL 1."""
    c = cfg or config()
    size = float(c["size"].get(state, 0.0)) if state in CYCLE else 0.0
    size = round(min(max(size, 0.0), 1.0), 4)
    return label(size, state), size


def stage_for(board: str, lad: dict | None) -> dict | None:
    """Stage fields for a buy signal of one ledger board under today's ladder summary, or None
    when the ladder does not size that board."""
    if not lad or board not in lad.get("apply_to", []):
        return None
    return {"stage": lad["stage"], "size": lad["size"], "ladder_state": lad["state"]}


def summary(f: pd.DataFrame, cfg: dict | None = None, as_of=None) -> dict:
    """Today's rung (or the last session on or before `as_of`) with what the next one needs, plus
    the state history the ledger uses to see which rung each signal fired on."""
    c = cfg or config()
    if as_of is not None:
        f = f.loc[f.index <= pd.Timestamp(as_of)]
    if f.empty:
        raise ValueError("no breadth sessions for the ladder")
    row = f.iloc[-1]
    state = str(row["state"])
    label, size = stage(state, c)
    win = f["b200"].iloc[-int(c["window"]):]
    low_date = win.idxmin() if win.notna().any() else None
    b = float(row["b200"]) if pd.notna(row["b200"]) else None
    nxt = None
    if state in ("WASHOUT", "ATTEMPT", "PROVE IT") and b is not None:
        name, need = {"WASHOUT": ("ATTEMPT", float(row["low"]) + c["recovery"]),
                      "ATTEMPT": ("PROVE IT", c["prove_it"]),
                      "PROVE IT": ("CONFIRMED", c["confirmed"])}[state]
        nxt = {"state": name, "needs": round(need, 4), "gap_pp": round(100 * (need - b), 1)}
    confirm_gap = round(100 * (c["confirmed"] - b), 1) if b is not None and state in CYCLE[:3] else None
    cur = f.loc[f["cycle_start"] == row["cycle_start"]] if pd.notna(row["cycle_start"]) else f.iloc[0:0]
    conf = cur.index[(cur["state"] == "CONFIRMED").to_numpy()]
    h = f.iloc[-HISTORY:]
    past = f["b200"].iloc[-1 - TREND_SESSIONS] if len(f) > TREND_SESSIONS else np.nan
    change = None if b is None or pd.isna(past) else round(100 * (b - float(past)), 1)
    trend = None if change is None else "rising" if change >= TREND_PP else "falling" if change <= -TREND_PP else "flat"
    since_low = win.loc[low_date:] if low_date is not None else win.iloc[0:0]
    peak_date = since_low.idxmax() if len(since_low) else None
    return {
        "as_of": str(f.index[-1].date()), "state": state, "stage": label, "size": size,
        "note": NOTE.get(state, ""), "breadth200": None if b is None else round(b, 4),
        "stocks": None if pd.isna(row["stocks"]) else int(row["stocks"]),
        "headline": HEADLINE.get(state, state) + (f", {trend}" if trend else ""),
        "trend": trend, "change20_pp": change,
        "peak": None if peak_date is None else round(float(since_low[peak_date]), 4),
        "peak_date": None if peak_date is None else str(peak_date.date()),
        "start": start_status(f, c),
        "low": None if pd.isna(row["low"]) else round(float(row["low"]), 4),
        "low_date": None if low_date is None else str(low_date.date()),
        "sessions_since_low": None if low_date is None else int(len(f.loc[low_date:]) - 1),
        "cycle_start": None if pd.isna(row["cycle_start"]) else str(pd.Timestamp(row["cycle_start"]).date()),
        "confirmed_on": str(conf[0].date()) if len(conf) else None,
        "next": nxt, "confirm_gap_pp": confirm_gap,
        "sizes": {s: stage(s, c)[1] for s in STATES}, "stages": {s: stage(s, c)[0] for s in STATES},
        "thresholds": {k: c[k] for k in ("washout", "recovery", "prove_it", "confirmed", "mature")},
        "window": int(c["window"]), "carry_sessions": int(c["carry_sessions"]),
        "apply_to": list(c["apply_to"]),
        "history": {"dates": [str(d.date()) for d in h.index], "state": [str(s) for s in h["state"]],
                    "breadth200": [None if pd.isna(x) else round(float(x), 4) for x in h["b200"]]},
    }


def slim(lad: dict | None) -> dict | None:
    """The summary without its history, for payloads that only show today's rung."""
    return None if lad is None else {k: v for k, v in lad.items() if k != "history"}


def states_since(lad: dict, date: str) -> list[str]:
    """Ladder states from the last session on or before `date` to today; [] when the history
    does not reach back that far."""
    dates = lad["history"]["dates"]
    k = bisect_right(dates, date) - 1
    return [] if k < 0 else lad["history"]["state"][k:]


def write(lad: dict, path: Path | None = None) -> Path:
    path = PATH if path is None else Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(lad, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)
    return path


def load(path: Path | None = None) -> dict | None:
    path = PATH if path is None else Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


_PANEL = None


def _breadth() -> tuple[pd.Series, pd.Series]:
    global _PANEL
    if _PANEL is None:
        from bagger_data import load as load_panel
        from bagger_lab import Panel
        p = Panel(load_panel())
        _PANEL = p.breadth200, p.breadth_stocks
    return _PANEL


def breadth200() -> pd.Series:
    """Full-market share of stocks above their 200-DMA (bagger_lab.Panel), once per process."""
    return _breadth()[0]


def today(as_of=None) -> dict:
    """The ladder computed from the panel, as of the last session or `as_of`."""
    cfg = config()
    b, n = _breadth()
    return summary(frame(b, cfg, n), cfg, as_of)


if __name__ == "__main__":
    lad = today()
    write(lad)
    n = lad["next"]
    print(f"{lad['as_of']}: {lad['state']} · {lad['stage']} {lad['size']:.0%} · breadth "
          f"{lad['breadth200']:.1%} (window low {lad['low']:.1%} on {lad['low_date']})"
          + (f" · {n['state']} needs {n['needs']:.0%} ({n['gap_pp']:+.1f}pp)" if n else ""))
    print(lad["note"])
    print(lad["headline"], "|", lad["start"]["text"])
    h = pd.Series(lad["history"]["state"], index=lad["history"]["dates"])
    print("last year by state:", h.iloc[-252:].value_counts().to_dict())
