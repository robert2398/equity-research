"""Live scorecard: how the Must Buy page does from 27 Dec 2026 on, on days nobody had seen when its rules were chosen.

Four groups, by the label a signal carries on that page (must_buy.py):

  must    must buys (Next Bull leaders)
  small   small SMEs, must buys until 27 Dec 2026: added that day, before the first signal of either group was written down
  early   early leaders: every must-buy rule met but the market level, at any share price
  above   Next Bull signals above Rs 200 that met every must-buy rule

Each daily run writes down the signals of the last 20 sessions, by the label of the day they fired, as the past tests do:
a breakout that failed since or a stock that turned grade X still counts. What is written down stays: a signal never
leaves the scorecard or changes group, also when a corrected price removes it from the scans. It is bought at the first open after the last session known when it was written down, so
no result can be chosen afterwards. No stop, no costs. The middle stock of the same board over the same days stands
next to it, because the groups fire at different points of the market.

Decided on 27 Dec 2026, before the first result: a group is judged once JUDGE_AT of its signals are a year old, by their
middle one-year return against the middle stock, and by how many doubled. Until then the numbers are only watched.
Nothing here changes a scan, a label or the queue.

  state/scorecard.json     the signals, written once each (not in git: keep it)
  ui_data/scorecard.json   their results, worked out again from the adjusted prices on every run

    python bear_reversal/scorecard.py     # what the daily run does at its end (a few seconds)
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

STATE, OUT = HERE / "state" / "scorecard.json", HERE / "ui_data" / "scorecard.json"
GROUPS = ("must", "small", "early", "above")
JUDGE_AT = 20                       # signals a year old before a group is judged
YEAR, TWO_YEARS = 252, 504
SAME_SIGNAL = 10                    # days: a corrected price can move a breakout, that is not a second signal
KEEP = ("id", "symbol", "key", "board", "ipo_tier", "first_grade", "first_leader", "size_cr", "industry", "first_date")


class Board:
    """Adjusted opens and closes of one board, and the quoted price behind them."""

    def __init__(self, opens: pd.DataFrame, close: pd.DataFrame, raw: pd.DataFrame, symbols, funds=None):
        self.dates, self.keys = close.index, list(close.columns)
        self.open, self.close = opens.to_numpy(float), close.to_numpy(float)
        self.raw = raw.reindex(index=close.index, columns=close.columns).to_numpy(float)
        self.filled = close.ffill().to_numpy(float)
        self.at = {k: j for j, k in enumerate(self.keys)}
        self.by_symbol = {str(s): j for j, s in enumerate(symbols)}
        self.stock = np.ones(len(self.keys), bool) if funds is None else ~np.asarray(funds, bool)

    def find(self, sig: dict) -> int | None:
        j = self.at.get(sig["key"])
        return self.by_symbol.get(sig["symbol"]) if j is None else j

    def middle(self, buy: int, last: int) -> float:
        """Return of the middle stock from the open of session buy to the close of session last."""
        with np.errstate(all="ignore"):
            r = (self.filled[last] / self.open[buy])[self.stock]
        r = r[np.isfinite(r)]
        return float(np.median(r) - 1) if len(r) else np.nan


def boards() -> dict[str, Board]:
    import bagger_data as main
    import sme_data
    main.build()
    read = lambda k: pd.read_parquet(main.CACHE / f"{k}.parquet")                     # noqa: E731
    close = read("close")
    symbols = read("keys").set_index("key")["symbol"].reindex(close.columns).astype(str)
    S = sme_data.load()
    return {"M": Board(read("open"), close, read("close_raw"), symbols, [main.is_fund(s) for s in symbols]),
            "S": Board(S["open"], S["close"], S["close_raw"], S["close"].columns)}


# --------------------------------------------------------------------------- writing signals down
def open_now(view: dict) -> list[tuple[str, dict]]:
    """(group, signal) of every labelled signal young enough to buy, whatever happened to it or was decided since."""
    from must_buy import OPEN_SESSIONS
    out = []
    for r in [*view["rows"], *view.get("above_near", [])]:
        group = next((g for g, k in (("must", "must_buy"), ("small", "must_small"), ("above", "must_above"), ("early", "must_early")) if r.get(k)), None)
        if group and 0 <= r["first_signal_age_sessions"] <= OPEN_SESSIONS:
            out.append((group, r))
    return out


def add_new(signals: list[dict], view: dict, px: dict[str, Board]) -> list[dict]:
    """The open signals that are not written down yet, in the form they are kept."""
    have = {s["id"] for s in signals}
    new = []
    for group, r in open_now(view):
        day = date.fromisoformat(r["first_date"])
        if r["id"] in have or any(s["symbol"] == r["symbol"] and abs((date.fromisoformat(s["first_date"]) - day).days) <= SAME_SIGNAL
                                  for s in [*signals, *new]):
            continue
        panel = "M" if r["board"] == "main" else "S"
        have.add(r["id"])
        new.append({**{k: r.get(k) for k in KEEP}, "above_200": bool(r.get("above_200")), "group": group, "panel": panel,
                    "seen": str(px[panel].dates[-1].date())})
    return new


def load_state() -> dict:
    """The signals written down so far. A damaged file stops the run: starting over would lose the record."""
    if not STATE.exists():
        return {"started": str(date.today()), "signals": []}
    s = json.loads(STATE.read_text(encoding="utf-8"))
    if not isinstance(s.get("signals"), list):
        raise ValueError(f"{STATE.name} has no list of signals")
    return s


def _save(path: Path, d: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# --------------------------------------------------------------------------- results
def _r(v, nd=4):
    return round(float(v), nd) if v is not None and np.isfinite(v) else None


def result(sig: dict, b: Board) -> dict:
    """How one signal has done. buy_date is None while its first open is still to come."""
    j, first = b.find(sig), int(b.dates.searchsorted(pd.Timestamp(sig["seen"]), "right"))
    row = {**{k: v for k, v in sig.items() if k not in ("key", "panel")}, "buy_date": None}
    opens = b.open[first:, j] if j is not None else np.empty(0)
    k = np.flatnonzero(np.isfinite(opens) & (opens > 0))
    if not len(k):
        return row
    i = first + int(k[0])
    x = b.close[i:, j] / b.open[i, j]
    ok = np.flatnonzero(np.isfinite(x))
    if not len(ok):
        return row
    last, top = i + int(ok[-1]), int(np.nanargmax(x))
    two, one = x[:TWO_YEARS], x[:YEAR]
    row.update(buy_date=str(b.dates[i].date()), buy_price=_r(b.open[i, j] * b.raw[i, j] / b.close[i, j], 2),      # as quoted that day
               last_date=str(b.dates[last].date()), sessions=len(b.dates) - i,
               ret=_r(x[ok[-1]] - 1), market=_r(b.middle(i, last)), best=_r(x[top], 3), best_date=str(b.dates[i + top].date()),
               best_2y=_r(np.nanmax(two), 3) if np.isfinite(two).any() else None,
               fell30=bool(np.isfinite(one).any() and np.nanmin(one) <= .7))
    if len(x) >= YEAR and np.isfinite(one).any():
        row.update(year=_r(one[np.isfinite(one)][-1] - 1), year_market=_r(b.middle(i, i + YEAR - 1)))
    return row


def summary(rows: list[dict]) -> dict:
    """One group in numbers. Reached counts use the first two years and falls the first one, as the past tests do."""
    d = [r for r in rows if r["buy_date"]]
    old = [r for r in d if r.get("year") is not None]
    mid = lambda k, q: _r(np.median([r[k] for r in q if r.get(k) is not None])) if any(r.get(k) is not None for r in q) else None    # noqa: E731
    hit = lambda m: sum((r["best_2y"] or 0) >= m for r in d)                           # noqa: E731
    return {"n": len(rows), "bought": len(d), "middle": mid("ret", d), "market": mid("market", d),
            "x2": hit(2), "x3": hit(3), "x5": hit(5), "fell30": sum(r["fell30"] for r in d),
            "year_old": len(old), "year": mid("year", old), "year_market": mid("year_market", old)}


def run(view: dict | None = None, px: dict[str, Board] | None = None) -> dict:
    if view is None:
        import signal_ledger
        view = signal_ledger.view()
    px = px or boards()
    state = load_state()
    new = add_new(state["signals"], view, px)
    if new or not STATE.exists():
        state["signals"] += new
        _save(STATE, state)
    rows = [result(s, px[s["panel"]]) for s in state["signals"]]
    rows.sort(key=lambda r: (r["seen"], r["first_date"]), reverse=True)
    out = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "started": state["started"],
           "as_of": str(max(b.dates[-1] for b in px.values()).date()), "judge_at": JUDGE_AT, "added": [s["symbol"] for s in new],
           "groups": {g: summary([r for r in rows if r["group"] == g]) for g in GROUPS}, "rows": rows}
    _save(OUT, out)
    return out


def line(o: dict) -> str:
    return " · ".join(f"{g} {o['groups'][g]['n']}" for g in GROUPS) + (f" · new: {', '.join(o['added'])}" if o["added"] else "")


if __name__ == "__main__":
    print(line(run()))
