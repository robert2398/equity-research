"""Must buy: the one label that sits above every scan.

A signal is a must buy when it is a strong leader on the day it fires: a Next Bull stock, grade A+ or A,
with a leader score of 70 or more, once the market ladder has reached prove it or confirmed.

Until 27 Dec 2026 small SMEs were must buys too: an SME BUY, or an SME IPO breakout (rule A, H or R), in a
company worth Rs 150 crore or less that trades Rs 5 lakh a day or more, while the ladder allows new
positions. That half led on 2020-24, the years it was chosen on, and not on companies it had never seen
(unseen_lab.py, docs/UNSEEN_TEST_2026-12-27.md), so it lost the label. must_small still marks these signals:
they have their own group on the Must Buy page and in the live scorecard, and queue like their scan.

The label is fixed on the signal day, because that is what was tested (must_buy_lab.py,
reports/MUST_BUY_LAB.md). It adds nothing to a scan and removes nothing from one.

Company size is point in time: NSE's monthly share count known on the day (the first later count
before 2024), adjusted for splits, times the close.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

SIZE_MAX_CR = 150.0          # small SME group: company size on the signal day
TRADED_MIN_CR = 0.05         # Rs 5 lakh: median traded value of the last 60 sessions
LEADER_MIN = 70.0
LEADER_RUNGS = ("PROVE IT", "CONFIRMED")
EARLY_RUNGS = ("WASHOUT", "ATTEMPT")       # everything else met: an early leader, whose place in the queue does not change
ABOVE_QUIET = 60             # a signal above Rs 200 is new only if the stock had none under it for 60 sessions
SME_RUNGS = ("WASHOUT", "ATTEMPT", "PROVE IT", "CONFIRMED")   # where the ladder allows new positions
IPO_LANES = ("A", "H", "R")  # SME-board IPO rules; B is main board
OPEN_SESSIONS = 20           # bought up to 20 sessions late, must buys did as well as on day one
RULE = {
    "small": f"SME BUY or SME IPO breakout (rule A, H or R), company worth ₹{SIZE_MAX_CR:.0f} crore or less, "
           f"₹{TRADED_MIN_CR * 100:.0f} lakh or more traded a day, market ladder not in mature bull or neutral",
    "main": f"Next Bull grade A+ or A with a leader score of {LEADER_MIN:.0f} or more, "
            "once the market ladder is at prove it or confirmed",
    "above": "the Next Bull signal and the same leader rule, at a share price above ₹200",
    "open_sessions": OPEN_SESSIONS, "size_max_cr": SIZE_MAX_CR, "traded_min_cr": TRADED_MIN_CR,
    "leader_min": LEADER_MIN}


def _known(x) -> bool:
    return x is not None and np.isfinite(x)


def _money(cr: float) -> str:
    return f"₹{cr * 100:.0f} lakh" if cr < 1 else f"₹{cr:.1f} crore"


def check_small(size_cr, traded_cr, rung) -> list[str]:
    """What a small-company signal is missing; [] = it qualifies."""
    miss = []
    if not _known(size_cr):
        miss.append("company size is not on file yet (NSE's monthly share count)")
    elif size_cr > SIZE_MAX_CR:
        miss.append(f"company is worth ₹{size_cr:,.{1 if size_cr < 200 else 0}f} crore, over {SIZE_MAX_CR:.0f}")
    if not _known(traded_cr) or traded_cr < TRADED_MIN_CR:
        miss.append(f"trades {_money(traded_cr) if _known(traded_cr) else 'too little'} a day, "
                    f"under {_money(TRADED_MIN_CR)}")
    if rung not in SME_RUNGS:
        miss.append(f"the market was at {str(rung or 'an unknown rung').lower()} when it fired: no new positions")
    return miss


def check_leader(grade, leader, rung) -> list[str]:
    """What a Next Bull signal is missing; [] = it qualifies."""
    miss = []
    if grade not in ("A+", "A"):
        miss.append(f"grade {grade or 'unknown'}, needs A+ or A")
    if not _known(leader) or leader < LEADER_MIN:
        miss.append(f"leader score {int(leader) if _known(leader) else 'unknown'}, needs {LEADER_MIN:.0f}")
    if rung not in LEADER_RUNGS:
        miss.append(f"the market was at {str(rung or 'an unknown rung').lower()} when it fired, needs prove it")
    return miss


def fresh_above(cheap: np.ndarray, t: int, j: int) -> bool:
    """Is a signal above Rs 200 on session t new, or did stock j already signal at a price up to Rs 200
    (cheap: session x stock) in the ABOVE_QUIET sessions before? Then it is on the Next Bull list already."""
    return not cheap[max(0, t - ABOVE_QUIET):t, j].any()


def label(ep: dict, rung: str | None) -> dict:
    """must_buy, must_why and must_miss for one ledger episode, from the facts of its signal day:
    first_grade / first_leader (Next Bull), size_cr / traded_cr (SME, IPO), and the ladder rung
    on that day. must_miss is None for setups that belong to no group (main-board IPOs, stocks that
    left the SME board, bear reversals and repeats).

    A small SME is never a must buy: must_small puts it in its own group, and must_miss says what keeps it out.

    A Next Bull signal above Rs 200 (above_200) is judged by the same rule but is never a must buy:
    must_above puts it in its own group on the Must Buy page, outside the queue. Those reached 5x less
    often than the cheaper ones and took their slots in a 20-stock book (must_buy_lab.py).

    must_early marks a Next Bull signal that missed only the market level, while the market was sold out or
    bouncing. It is information too: those did worse in 2016-24, and about as well in 2001-13 (winner_lab.py)."""
    board = ep.get("board", "main")
    if board == "main":
        miss = check_leader(ep.get("first_grade"), ep.get("first_leader"), rung)
        why = (f"leader score {ep['first_leader']:.0f}, grade {ep['first_grade']}, market at {rung.lower()}"
               if not miss else None)
        early = {"must_early": rung in EARLY_RUNGS and len(miss) == 1}
        if ep.get("above_200"):
            return {"must_buy": False, "must_above": not miss, **early, "must_why": why, "must_miss": miss}
        return {"must_buy": not miss, **early, "must_why": why, "must_miss": miss}
    elif (board == "sme" and not ep.get("migrant") and not ep.get("repeat_signal")) or (
            board == "ipo" and ep.get("ipo_board") == "SME" and ep.get("ipo_tier") in IPO_LANES):
        miss = check_small(ep.get("size_cr"), ep.get("traded_cr"), rung)
        if ep.get("low_promoter"):
            miss.append(f"promoters hold {ep['prom']:.0f}%, under 50%")
        why = f"small company, ₹{ep['size_cr']:.0f} crore, {_money(ep['traded_cr'])} traded a day" if not miss else None
        return {"must_buy": False, "must_small": not miss, "must_why": why, "must_miss": miss}
    return {"must_buy": False, "must_why": None, "must_miss": None}


def add_size(row: dict, facts: dict | None, symbol: str, day) -> None:
    """size_cr on a scan row, in place."""
    size = fact(facts, "size_cr", day, symbol)
    row["size_cr"] = None if size is None else round(size, 1)


def share_counts(w: dict) -> pd.DataFrame:
    """session x symbol: shares outstanding on the panel's split-adjusted basis, each NSE count
    holding from its date on (the first one also covers earlier sessions)."""
    from ipo_data import SME_MCAP
    raw, adj = w["close_raw"].ffill(), w["close"].ffill()
    files = sorted(Path(SME_MCAP).glob("*.parquet"))
    if not files:
        return pd.DataFrame(np.nan, index=adj.index, columns=adj.columns)
    obs = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    obs["date"] = pd.to_datetime(obs["date"])
    p = obs[obs["symbol"].isin(adj.columns)].pivot_table(index="date", columns="symbol", values="shares", aggfunc="last")
    i = adj.index.searchsorted(p.index, "right") - 1
    p, i = p[i >= 0], i[i >= 0]
    basis = (raw / adj).to_numpy()[i][:, adj.columns.get_indexer(p.columns)]
    p = p * basis                                     # NaN where the stock had no price yet: next count
    # a count dated on a closed day belongs to the next session: known from its own date on
    p = p.reindex(adj.index.union(p.index)).ffill().bfill().reindex(adj.index)
    return p.reindex(columns=adj.columns)


def small_facts(w: dict) -> dict[str, pd.DataFrame]:
    """size_cr and traded_cr of every stock on the SME panel on every session."""
    return {"size_cr": share_counts(w) * w["close"].ffill() / 1e7,
            "traded_cr": w["turnover"].rolling(60, min_periods=5).median() / 1e7}


def fact(facts: dict | None, name: str, day, symbol: str) -> float | None:
    """One value of small_facts, or None when it is not known."""
    f = None if facts is None else facts.get(name)
    if f is None or symbol not in f.columns:
        return None
    i = f.index.searchsorted(pd.Timestamp(day), "right") - 1
    v = float(f[symbol].iat[i]) if i >= 0 else np.nan
    return round(v, 4) if np.isfinite(v) else None
