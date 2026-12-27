"""Signal ledger: Next Bull episodes, SME/IPO breakouts and actionable bear reversals.

Why: the daily signal list flickers (median streak 3 sessions, 68% of names come back within
20 sessions) and brings ~9 genuinely new names a month, so the useful unit is the episode,
not the day. An episode starts on the first signal after 60 quiet sessions and stays LIVE
for 60 sessions after its last signal.

Must buys (must_buy.py) come first: Next Bull leaders once the market has recovered. The
label is fixed on the signal day and the episode stays queued for 20 sessions instead of 5.

Queue: new P1-P5 episodes and BR actionable breakouts aged 0-4 trading sessions (SME breakouts 0-10), plus all
WAIT / RESEARCHING decisions until resolved, regardless of age or scanner eligibility. Always
in priority order, comments never move a signal: P1 IPO A, P2 grade A+, P3 grade A, P4 SME BUY, P5 IPO B. The "2nd" list (hot SME listing, later SME base, SME that just moved to the main board) is
tracked but never queued: those setups do produce 5x winners, but a book of 20 stocks did worse when
they took slots from P1-P5. Other views retain older episodes, P6 grade B / leader score under 50 and
P7 grade X. Comments keep a timestamped history.

Main-board episodes queue by their Next Bull grade (nextbull_lab.grade, computed on the first
signal, or today while on today's list).

SME stocks get their own episodes (board "sme", ids "SME.<symbol>:<breakout date>") from the SME
BUY rule (sme_watch.buy_features / buys, tested in sme_bull_lab.py): a breakout to a 1-year closing high on
>= 1.5x volume by an SME listed over a year, while the bull clock reads washout / early bull. On
the list for 10 sessions after the breakout. Each breakout gets its own episode. Tagged SME.

IPO buy signals (ipo_watch.py, board "ipo", ids "IPO.<symbol>:<signal date>") are one episode
per IPO breakout that passed the IPO lab's rule on its signal date (rule A: SME board, rule B:
main board < Rs 5,000 cr, rule H: SME board after a hot listing, rule R: a later base of an SME
in its first year).

Files, so the daily run never touches your decisions:
  ui_data/signal_ledger_market.json   written by the daily run (write_market): episodes,
                                      tags, closes since the first signal
  ui_data/signal_ledger_sme.json      the same for SME episodes (write_sme_market)
  ui_data/signal_ledger_ipo.json      the same for IPO buy signals (write_ipo_market)
  ui_data/signal_ledger_bear.json     actionable Candidates breakouts (write_bear_market)
  state/signal_ledger.json            your decisions (status, note, buy/exit) + slot count,
                                      written only by the UI (set_entry / set_settings)

view() merges both: priority queue, holdings with the lab's exit (close 50% below the highest
close since entry), stop alerts, free slots. No LLM, no network.

Position size (market_ladder.py, ui_data/market_ladder.json): each buyable Next Bull / SME
episode carries the market rung it fired on and today's rung. An undecided signal is bought at
today's size (pilot, half, full); when the market climbs a rung, earlier signals show as
PROMOTED and holdings as TOP UP until they are older than the ladder's carry window. Your size
and each top-up tranche are stored with your decision; a top-up averages into the buy price.

    python bear_reversal/signal_ledger.py      # rebuild the market file and print the view
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from bisect import bisect_right
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

MARKET = HERE / "ui_data" / "signal_ledger_market.json"
SME_MARKET = HERE / "ui_data" / "signal_ledger_sme.json"
SME_PREFIX = "SME."
IPO_MARKET = HERE / "ui_data" / "signal_ledger_ipo.json"
IPO_PREFIX = "IPO."
BEAR_MARKET = HERE / "ui_data" / "signal_ledger_bear.json"
BEAR_PREFIX = "BEAR."
ABOVE_MARKET = HERE / "ui_data" / "signal_ledger_above.json"   # Next Bull signals above Rs 200 (write_above)
USER = HERE / "state" / "signal_ledger.json"
LADDER = HERE / "ui_data" / "market_ladder.json"   # market_ladder.py: position size by market rung
QUIET = 60          # sessions without a signal before a new episode can start
LIVE = 60           # an episode stays live this many sessions after its last signal
BACKFILL = 260      # episodes that started within the last ~year are listed
TRAIL = 0.50        # exit: close 50% below the highest close since entry (bagger lab)
DEFAULT_SLOTS = 20
TRACK_SIZE = 0.05   # a token buy, only to follow a signal: a twentieth of a position, never asked to top up
STATUSES = ("NEW", "RESEARCHING", "WAIT", "BOUGHT", "PASSED", "EXITED")
PENDING = ("RESEARCHING", "WAIT")
OPEN = ("NEW", *PENDING)
QUEUE_MAX_PRIORITY = 5
MUST_PRIORITY = 0       # must_buy.py: above every scan, second-list setups included
QUEUE_SIGNAL_AGE = 5   # first signal today is age 0; ages 0-4 qualify
SME_QUEUE_AGE = 10     # SME breakouts: ages 0-10, as long as the SME page lists them (sme_watch.FRESH)
# Cross-scan priority (docs/SCAN_AUDIT_2026-12-26.md). Next Bull names pass on the leader score
# (leader_score.py), which replaced the V2 quality gate: the stocks the quality gate had blocked and
# the leader score lets in held 5 later 5x winners in 38 trades, those it newly blocks 1 in 49.
_LEADER_EV = "2016-24: 12% reached 5x within 2 years, against 1% for leader scores under 50"
PRIORITY = {2: ("grade A+ with a leader score of 50 or more", _LEADER_EV),
            3: ("grade A with a leader score of 50 or more", _LEADER_EV),
            6: ("grade B, or leader score under 50: wait", "the market clock is not ready, or few such stocks became big winners"),
            7: ("grade X — hard veto, skip", "median −10% · 39% doubled in 2y (522 trades)")}
GRADE_PRIORITY = {"A+": 2, "A": 3, "B": 6, "X": 7}
UNGRADED = 6         # grade could not be computed: wait, like B
SECOND_PRIORITY = 6      # the "2nd" list: tracked, never queued (leader_lab.py, "A 20-stock book")
IPO_PRIORITY = {"A": 1, "B": 5, "H": SECOND_PRIORITY, "R": SECOND_PRIORITY}
SME_PRIORITY = 4
BEAR_PRIORITY = 5   # sorting bucket; displayed as BR, independent of Next Bull grades
BEAR_RULE = {"label": "BR", "group": "Bear-reversal actionable breakouts from Candidates"}
SME_RULE = {"priority": SME_PRIORITY,
            "group": "SME BUY: breakout to a 1-year high on ≥ 2.0x volume, promoter ≥ 50% (when on file), listed > 1 year, clock washout / early bull",
            "hit2x": "2022-24: 68% doubled, 7 of 28 reached 5x; 2025-26: 2 of 178 so far",
            "note": "ranked by V2 Quality Score (0-100); SMEs trade in lots and can hit circuit limits"}
MIGRANT_RULE = {"priority": SECOND_PRIORITY,
                "group": "moved from the SME to the main board under a year ago: the same 1-year-high breakout",
                "hit2x": "2022-24: 6 of 28 reached 5x; 2025-26: none of 21 so far"}
IPO_RULE = {"A": {"priority": 1, "group": "SME board breakout after a calm listing (ranked by V2 Quality Score)",
                  "hit2x": "2022-24: 49% doubled, 13 of 89 reached 5x; 2025-26: 2 of 82 so far; its winners traded about ₹5 lakh a day"},
            "H": {"priority": SECOND_PRIORITY, "group": "SME board first breakout after a hot listing (up ≥ 30% on day one), clock washout / early bull",
                  "hit2x": "2022-24: 61% doubled, 4 of 28 reached 5x; 2025-26: 2 of 29 so far"},
            "R": {"priority": SECOND_PRIORITY, "group": "SME board later base in the first year (new high ≥ 40 sessions after the last breakout), clock washout / early bull",
                  "hit2x": "2022-24: 67% doubled, 5 of 27 reached 5x; 2025-26: none of 62 so far"},
            "B": {"priority": 5, "group": "main board < ₹5,000cr breakout ≥ 25 sessions after listing (post 30d unlock) in an early bull",
                  "hit2x": "2022-24: 63% doubled, 2 of 19 reached 5x; 2025-26: none of 33 so far"}}
_lock = threading.Lock()


def _priority(ep: dict) -> int:
    board = ep.get("board", "main")
    if ep.get("low_promoter"):                        # like grade X: listed, never a buy
        return GRADE_PRIORITY["X"]
    if board == "sme":
        return SECOND_PRIORITY if ep.get("migrant") else SME_PRIORITY
    if board == "ipo":
        return IPO_PRIORITY.get(ep.get("ipo_tier"), IPO_PRIORITY["B"])
    if board == "bear":
        return BEAR_PRIORITY
    if ep.get("above_200"):                           # its own group on the Must Buy page, never queued
        return GRADE_PRIORITY["X"] if ep.get("grade") == "X" else SECOND_PRIORITY
    pri = GRADE_PRIORITY.get(ep.get("grade"), UNGRADED)
    if pri in (2, 3):
        from leader_score import LEADER_MIN
        s = ep.get("leader_score")
        if ep.get("uc_signal") or (s is not None and s < LEADER_MIN):
            return 6
    return pri


def _r(x, nd=2):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


# --------------------------------------------------------------------------- market side
def _episode_bounds(fires: np.ndarray) -> list[tuple[int, int]]:
    """Indices (start, last fire) of episodes in a boolean fire vector."""
    out, start, last = [], None, None
    for k in np.flatnonzero(fires):
        if start is None or k - last > QUIET:
            if start is not None:
                out.append((start, last))
            start = k
        last = k
    if start is not None:
        out.append((start, last))
    return out


def _episodes(s, rs, c, c_raw, mcap, dates, cols, syms, i, board, small_cap) -> tuple[list, int]:
    """Episodes from a session x stock signal array (rows up to session i). Returns the
    episodes (with 'start' rebased to the first one) and that first session index."""
    lo = max(0, i - BACKFILL - QUIET)
    keep_from = i - BACKFILL
    user = _load_user()
    # older episodes you are still acting on stay listed (a holding can outlive a year)
    held = {(e.get("key"), e.get("first_date")) for e in user["entries"].values()
            if e.get("status") in ("BOUGHT", "RESEARCHING", "WAIT") and e.get("board", "main") == board}
    held_cols = {cols.get_loc(k) for k, _ in held if k in cols}
    prefix = SME_PREFIX if board == "sme" else ""
    main = board == "main"
    eps = []
    for j in sorted(set(np.flatnonzero(s[lo:].any(0))) | held_cols):
        key = cols[j]
        sym = str(syms[j])
        for b0, b1 in _episode_bounds(s[:, j]):
            if b0 < keep_from and (key, str(dates[b0].date())) not in held:
                continue
            seg = s[b0:b1 + 1, j]
            streaks = int(seg[0]) + int((np.diff(seg.astype(int)) == 1).sum())
            a_first, a_now = rs[b0, j] >= 95, rs[i, j] >= 95
            m_first = float(mcap[b0, j]) if main else None
            m_now = float(mcap[i, j]) if main else None
            on_today = bool(s[i, j] and b1 == i)
            eps.append({
                "id": f"{prefix}{sym}:{dates[b0].date()}", "symbol": sym, "key": key, "board": board,
                "first_date": str(dates[b0].date()),
                "first_price": _r(c_raw[b0, j]), "first_mcap": _r(m_first, 0),
                "first_tier_a": bool(main and a_first),
                "first_small": bool(main and m_first <= small_cap),
                "last_on": str(dates[b1].date()), "sessions_on": int(seg.sum()),
                "streaks": streaks, "on_list_today": on_today,
                "sessions_since_last": int(i - b1), "live": bool(i - b1 <= LIVE),
                "tier_a_now": bool(main and a_now), "small_now": bool(main and m_now <= small_cap),
                "mcap_now": _r(m_now, 0), "rs_now": _r(rs[i, j], 1),
                "start": int(b0),
                "close": [_r(x) for x in c[b0:i + 1, j]],
                "raw": [_r(x) for x in c_raw[b0:i + 1, j]],
            })
    first = min((e["start"] for e in eps), default=i)
    for e in eps:
        e["start"] -= first
    return eps, first


def keep_decided(path: Path, eps: list[dict], first: int, dates, prices) -> tuple[list[dict], int]:
    """Signals you decided or commented on stay in the ledger even when today's prices no longer
    show them: a corrected price can move a breakout by a day or remove it, and your holding must
    not vanish with it. They come from the previous market file, with fresh closes, and are never
    a new buy. `dates` = every session, `first` = the one the starts of `eps` count from,
    prices(ep, b0) = (closes, quoted closes) from session b0 on, or None."""
    decided, have = set(_load_user()["entries"]), {e["id"] for e in eps}
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    i, kept = len(dates) - 1, []
    for old in [*previous.get("episodes", []), *previous.get("near", [])]:
        b0 = int(dates.searchsorted(np.datetime64(old["first_date"])))
        if old["id"] not in decided or old["id"] in have or b0 > i:
            continue
        got = prices(old, b0)
        if got is None:
            continue
        age = i - int(dates.searchsorted(np.datetime64(old["last_on"])))
        kept.append(dict(old, start=b0, queue_current=False, on_list_today=False,
                         sessions_since_last=int(age), live=bool(age <= LIVE),
                         close=[_r(x) for x in got[0]], raw=[_r(x) for x in got[1]]))
    if not kept:
        return eps, first
    new_first = min([first] * bool(eps) + [e["start"] for e in kept])
    for e in eps:
        e["start"] += first - new_first
    for e in kept:
        e["start"] -= new_first
    return eps + kept, new_first


def _write(path: Path, out: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)
    return path


def _grade_episodes(panel, eps: list[dict], first: int, i: int) -> None:
    """Next Bull grade (nextbull_lab.grade) on each main-board episode, in place: graded on
    today's session while the name is on today's list, else on its first signal (the session
    the lab graded). Fundamentals come from the JSON store as known on that day."""
    import pandas as pd
    from leader_score import group_strength, labels, leader_note, score_leader
    from nextbull_lab import fund_features, grade
    lab = labels()
    day0 = {e["id"]: e["start"] + first for e in eps}
    at = {e["id"]: i if e["on_list_today"] else day0[e["id"]] for e in eps}
    parts = []
    for k in sorted({*at.values(), *day0.values()}):
        mine = [e for e in eps if k in (at[e["id"]], day0[e["id"]])]
        f = panel.features_at(k)
        f = f.join(group_strength(f, lab)).reindex([e["key"] for e in mine])
        f["symbol"] = [e["symbol"] for e in mine]
        parts.append(f.assign(id=[e["id"] for e in mine], session=k, date=panel.dates[k],
                              clock=panel.regime_at(k)["phase"]).reset_index(drop=True))
    if not parts:
        return
    F = fund_features(pd.concat(parts, ignore_index=True))
    G = grade(F, F["clock"])
    from quality_score import score_nextbull
    Q, S = score_nextbull(F), score_leader(F)
    notes = [leader_note(r) for r in F.to_dict("records")]
    by = {e["id"]: e for e in eps}
    for r, g, q, s, note in zip(F.itertuples(), G.itertuples(), Q, S, notes):
        if r.session == day0[r.id]:                   # must_buy.py judges the signal day
            by[r.id].update(first_grade=g.grade, first_leader=_r(s, 1),
                            traded_cr=_r(getattr(r, "turnover_cr", np.nan)))
        if r.session != at[r.id]:
            continue
        by[r.id].update(grade=g.grade, vetoes=g.vetoes, boosters=g.boosters,
                        quality_score=_r(q, 1), leader_score=_r(s, 1), leader_note=note,
                        industry=r.broad_industry if isinstance(r.broad_industry, str) else None,
                        uc_signal=bool(getattr(r, "uc_signal", False)) if pd.notna(getattr(r, "uc_signal", False)) else False,
                        grade_date=str(r.date.date()), grade_clock=r.clock, has_fund=bool(r.has_fund))


def write_market(panel, i: int | None = None) -> Path:
    """Episodes from the panel's daily signal matrix, as of session i (default: last)."""
    from bagger_lab import SMALL_CAP
    sig = panel.signal_matrix()
    i = len(panel.dates) - 1 if i is None else i
    eps, first = _episodes(sig.to_numpy()[:i + 1], panel._rs126.to_numpy()[:i + 1], panel.c,
                           panel.c_raw, panel.mcap, panel.dates, panel.close.columns,
                           panel.symbol.to_numpy(), i, "main", SMALL_CAP)
    try:
        _grade_episodes(panel, eps, first, i)
    except Exception as e:                            # ungraded episodes queue as P5, never lost
        print(f"ledger grades skipped: {type(e).__name__}: {e}")

    def prices(old, b0):
        if old["key"] not in panel.close.columns:
            return None
        j = panel.close.columns.get_loc(old["key"])
        return panel.c[b0:i + 1, j], panel.c_raw[b0:i + 1, j]
    eps, first = keep_decided(MARKET, eps, first, panel.dates[:i + 1], prices)
    return _write(MARKET, {
        "as_of": str(panel.dates[i].date()),
        "dates": [str(d.date()) for d in panel.dates[first:i + 1]],
        "rules": {"quiet": QUIET, "live": LIVE, "trail": TRAIL, "small_cap_cr": SMALL_CAP,
                  "priority": {str(k): {"group": g, "evidence": h} for k, (g, h) in PRIORITY.items()},
                  "sme": SME_RULE},
        "episodes": eps})


def write_above(panel, i: int | None = None) -> Path:
    """Next Bull signals priced above Rs 200, for their own group on the Must Buy page: those that met every
    must-buy rule on the day they fired, and in `near` the recent ones that missed exactly one. The ladder
    must be written first. They keep their own file, so the Next Bull signals and the queue never change.
    A near one can be bought too: once decided on it is an episode like the others, and stays one."""
    from bagger_lab import SMALL_CAP
    from must_buy import LEADER_RUNGS, OPEN_SESSIONS, fresh_above, label
    from market_ladder import states_since
    cheap, q = panel.signal_matrix().to_numpy(), panel.signal_parts()
    i = len(panel.dates) - 1 if i is None else i
    above = (q["eligible"] & q["accel_ok"] & q["rs_ok"] & ~q["price_ok"]).to_numpy()
    eps, first = _episodes(above[:i + 1], panel._rs126.to_numpy()[:i + 1], panel.c, panel.c_raw, panel.mcap,
                           panel.dates, panel.close.columns, panel.symbol.to_numpy(), i, "main", SMALL_CAP)
    lad, rung = _load_ladder(), {}
    for e in eps:
        rung[e["id"]] = next(iter(states_since(lad, e["first_date"]) if lad else []), None)
    eps = [dict(e, above_200=True, queue_current=False) for e in eps
           if fresh_above(cheap, e["start"] + first, panel.close.columns.get_loc(e["key"]))
           and (rung[e["id"]] in LEADER_RUNGS or i - e["start"] - first <= OPEN_SESSIONS)]
    _grade_episodes(panel, eps, first, i)
    got = {e["id"]: label(e, rung[e["id"]]) for e in eps}
    decided = set(_load_user()["entries"])
    near = {e["id"] for e in eps if e["id"] not in decided and len(got[e["id"]]["must_miss"]) == 1
            and i - e["start"] - first <= OPEN_SESSIONS}

    def prices(old, b0):
        if old["key"] not in panel.close.columns:
            return None
        j = panel.close.columns.get_loc(old["key"])
        return panel.c[b0:i + 1, j], panel.c_raw[b0:i + 1, j]
    eps, first = keep_decided(ABOVE_MARKET, [e for e in eps if got[e["id"]]["must_above"] or e["id"] in decided | near],
                              first, panel.dates[:i + 1], prices)
    return _write(ABOVE_MARKET, {"as_of": str(panel.dates[i].date()),
                                 "dates": [str(d.date()) for d in panel.dates[first:i + 1]],
                                 "episodes": [e for e in eps if e["id"] not in near],
                                 "near": [e for e in eps if e["id"] in near]})


def write_sme_market(as_of=None) -> Path:
    """One SME episode per qualifying breakout, using the Candidates buy rule."""
    import pandas as pd
    from sme_data import load
    w = load()
    dates = w["close"].index
    i = len(dates) - 1 if as_of is None else int(dates.searchsorted(pd.Timestamp(as_of), "right")) - 1
    if i < 0:
        raise ValueError("no SME sessions on or before the requested date")
    w = {k: v.iloc[:i + 1] for k, v in w.items()}
    eps, first = _sme_breakout_episodes(w)
    return _write(SME_MARKET, {
        "as_of": str(dates[i].date()),
        "dates": [str(d.date()) for d in dates[first:i + 1]],
        "episodes": eps})


def _sme_breakout_episodes(w: dict, clk=None) -> tuple[list[dict], int]:
    """Freshness starts at each breakout, rather than a months-old grouped episode.

    Only the latest breakout can be on today's list, matching sme_watch.buys. Earlier
    breakouts and legacy episodes with decisions retain their prices and user state.
    """
    from must_buy import fact, small_facts
    from sme_base import reader
    from sme_watch import BUY_CLOCK, FRESH, PROM_MIN, SLIP_MAX, bull_clock, buy_features, score_breakouts
    f = buy_features(w)
    dates, cols = w["close"].index, w["close"].columns
    i = len(dates) - 1
    good = (bull_clock() if clk is None else clk).reindex(dates).ffill().isin(BUY_CLOCK).to_numpy()
    bo = (f["breakout"] | f["migrant"]).to_numpy()
    base = reader(w, f["breakout"] | f["migrant"])
    signals = f["breakout"].to_numpy() & good[:, None]
    try:
        facts = small_facts(w)
    except Exception as e:                            # no share counts: listed, but never a must buy
        facts = None
        print(f"  company sizes skipped: {type(e).__name__}: {e}")
    user_ids = set(_load_user()["entries"])
    eps = []
    score_rows = []
    for j in np.flatnonzero(bo.any(axis=0)):
        sym = str(cols[j])
        breakouts = np.flatnonzero(bo[:, j])
        for n, b0 in enumerate(breakouts):
            ep_id = f"{SME_PREFIX}{sym}:{dates[b0].date()}"
            if not good[b0] or (b0 < i - BACKFILL and ep_id not in user_ids):
                continue
            b1 = min(i, b0 + FRESH, breakouts[n + 1] - 1 if n + 1 < len(breakouts) else i)
            pivot = f["pivot"].iat[b0, j]
            active = good[b0:b1 + 1] & (f["cf"].iloc[b0:b1 + 1, j].to_numpy() >= (1 - SLIP_MAX) * pivot)
            last = b0 + int(np.flatnonzero(active)[-1])
            on_today = bool(b1 == i and active[-1])
            vs_pivot = float(f["cf"].iat[i, j] / pivot - 1)      # latest close vs this breakout's pivot
            prior_bo = int(bo[max(0, b0 - 60):b0, j].sum())
            score_rows.append({
                "symbol": sym, "breakout_date": str(dates[b0].date()), "close": float(f["raw"].iat[b0, j]),
                "base_w": float(f["base_w"].iat[b0, j]) if np.isfinite(f["base_w"].iat[b0, j]) else np.nan,
                "ret1m": float(f["ret1m"].iat[b0, j]) if np.isfinite(f["ret1m"].iat[b0, j]) else np.nan,
                "ext50": float(f["ext50"].iat[b0, j]) if np.isfinite(f["ext50"].iat[b0, j]) else np.nan,
                "vratio": float(f["vratio"].iat[b0, j]) if np.isfinite(f["vratio"].iat[b0, j]) else np.nan,
                "vol63": float(f["vol63"].iat[b0, j]) if np.isfinite(f["vol63"].iat[b0, j]) else np.nan,
            })
            eps.append({
                "id": ep_id, "symbol": sym, "key": sym, "board": "sme", "signal_kind": "sme_breakout",
                # a breakout that closes more than SLIP_MAX back below its pivot has failed (sme_watch)
                "vs_pivot": _r(vs_pivot, 4), "failed": bool(vs_pivot < -SLIP_MAX),
                "first_date": str(dates[b0].date()), "first_price": _r(f["raw"].iat[b0, j]),
                "first_mcap": None, "first_tier_a": False, "first_small": False,
                "tier_a_now": False, "small_now": False,
                "mcap_now": _r(fact(facts, "size_cr", dates[i], sym), 0),
                "size_cr": _r(fact(facts, "size_cr", dates[b0], sym), 1),
                "traded_cr": fact(facts, "traded_cr", dates[b0], sym),
                "repeat_signal": bool(signals[max(0, b0 - QUIET):b0, j].any()),
                "last_on": str(dates[last].date()), "sessions_on": int(active.sum()),
                "streaks": 1 + int((np.diff(active.astype(int)) == 1).sum()),
                "on_list_today": on_today, "queue_current": on_today,
                "sessions_since_last": int(i - last), "live": bool(i - last <= LIVE),
                "rs_now": _r(f["rs"].iat[i, j], 1), "repeat_60d": prior_bo,
                "migrant": bool(f["migrant"].iat[b0, j]),
                "t2t": bool(f["is_t2t"].iat[i, j]), "start": int(b0), **base(sym, b0),
                "close": [_r(x) for x in w["close"].iloc[b0:, j]],
                "raw": [_r(x) for x in f["raw"].iloc[b0:, j]],
            })
    if score_rows:
        score_breakouts(score_rows)
        for ep, sr in zip(eps, score_rows):
            ep["quality_score"] = sr["quality_score"]
            ep["prom"] = sr.get("prom")
            if sr.get("prom") is not None and sr["prom"] < PROM_MIN:
                ep["queue_current"] = False           # listed with the reason, never queued
                ep["low_promoter"] = True
    first = min((e["start"] for e in eps), default=i)
    for ep in eps:
        ep["start"] -= first

    def prices(old, b0):
        if old["symbol"] not in cols:
            return None
        j = cols.get_loc(old["symbol"])
        return w["close"].iloc[b0:, j], f["raw"].iloc[b0:, j]
    eps, first = keep_decided(SME_MARKET, eps, first, dates, prices)
    for ep in eps:                                    # one kept from an older file may not have its base yet
        if "base_run" not in ep:
            ep.update(base(ep["symbol"], ep["start"] + first))
    return eps, first


def held_ids(board: str) -> set[str]:
    """Episode ids of one board you are still acting on (kept listed past the backfill)."""
    return {k for k, e in _load_user()["entries"].items()
            if e.get("board", "main") == board and e.get("status") in ("BOUGHT", "RESEARCHING", "WAIT")}


def write_ipo_market(as_of: str, dates: list[str], eps: list[dict]) -> Path:
    """IPO buy-signal episodes, built by ipo_watch.ledger_episodes (one per breakout)."""
    return _write(IPO_MARKET, {"as_of": as_of, "dates": dates, "episodes": eps})


def write_bear_market(candidates: dict, candles: dict, calendar) -> Path:
    """Archive actionable Candidates breakouts; watches never create a buy signal."""
    import pandas as pd
    as_of = str(candidates["as_of"])
    dates = pd.DatetimeIndex(calendar)
    dates = dates[dates <= pd.Timestamp(as_of)]
    if len(dates) == 0:
        raise ValueError("no trading sessions for the bear-reversal snapshot")
    previous = json.loads(BEAR_MARKET.read_text(encoding="utf-8")) if BEAR_MARKET.exists() else {}
    episodes = {e["id"]: dict(e) for e in previous.get("episodes", [])}
    active = set()
    for c in candidates.get("actionable", []):
        signal_date = c.get("trigger_date")
        if not signal_date or signal_date > as_of:
            continue
        ep_id = f"{BEAR_PREFIX}{c['symbol']}:{signal_date}"
        active.add(ep_id)
        episodes.setdefault(ep_id, {"id": ep_id, "symbol": c["symbol"], "key": c["symbol"],
                                    "first_date": signal_date, "first_price": _r(c.get("entry_close")),
                                    "sessions_on": 0, "streaks": 1})
        episodes[ep_id].update(sector=c.get("sector"), setups=c.get("setups", []),
                               core_score=c.get("core_score"), pivot=c.get("pivot"),
                               structural_stop=c.get("stop"), volume_ratio=c.get("volume_ratio"))
    user_ids = set(_load_user()["entries"])
    eps = []
    for ep_id, ep in episodes.items():
        b0 = int(dates.searchsorted(ep["first_date"]))
        if b0 >= len(dates) or (b0 < len(dates) - 1 - BACKFILL and ep_id not in user_ids):
            continue
        on_today = ep_id in active
        old_last = ep.get("last_on")
        last_on = as_of if on_today else old_last
        if on_today and old_last != as_of:
            ep["sessions_on"] += 1
        last = int(dates.searchsorted(last_on))
        df = candles.get(ep["symbol"])
        old_dates = previous.get("dates", [])[ep.get("start", 0):]
        old_raw = pd.Series(ep.get("raw", []), index=pd.to_datetime(old_dates[:len(ep.get("raw", []))]), dtype=float)
        if df is not None and not df.empty:
            indexed = df.assign(date=pd.to_datetime(df["date"])).set_index("date")
            series = indexed["close"]
            # Keep recorded quotes when adjusted candle history is rebased after a split.
            raw_series = indexed["close_raw"] if "close_raw" in indexed else old_raw.combine_first(series)
        else:
            series = pd.Series(ep.get("close", []), index=pd.to_datetime(old_dates[:len(ep.get("close", []))]), dtype=float)
            raw_series = old_raw
        prices = series.reindex(dates[b0:]).ffill()
        raw_prices = raw_series.reindex(dates[b0:]).ffill()
        if prices.isna().all():
            continue  # no price history: keep the signal out of the ledger until data exists
        ep.update(board="bear", signal_kind="bear_breakout", first_mcap=None,
                  first_tier_a=False, first_small=False, tier_a_now=False, small_now=False,
                  mcap_now=None, rs_now=None, first_price=ep.get("first_price") or _r(raw_prices.iloc[0]),
                  last_on=last_on, on_list_today=on_today, queue_current=on_today,
                  sessions_since_last=int(len(dates) - 1 - last), live=bool(len(dates) - 1 - last <= LIVE),
                  start=b0, close=[_r(x) for x in prices], raw=[_r(x) for x in raw_prices])
        eps.append(ep)
    first = min((e["start"] for e in eps), default=len(dates) - 1)
    for ep in eps:
        ep["start"] -= first
    return _write(BEAR_MARKET, {"as_of": as_of, "dates": [str(d.date()) for d in dates[first:]], "episodes": eps})


# --------------------------------------------------------------------------- user side
def _load_user() -> dict:
    if USER.exists():
        u = json.loads(USER.read_text(encoding="utf-8"))
        u.setdefault("entries", {})
        u.setdefault("slots", DEFAULT_SLOTS)
        return u
    return {"slots": DEFAULT_SLOTS, "entries": {}}


def _save_user(u: dict) -> None:
    USER.parent.mkdir(parents=True, exist_ok=True)
    tmp = USER.with_suffix(".tmp")
    tmp.write_text(json.dumps(u, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, USER)


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _clean_patch(patch: dict) -> dict:
    out = {}
    for k, v in patch.items():
        if k == "status":
            if v not in STATUSES:
                raise ValueError(f"status must be one of {', '.join(STATUSES)}")
            out[k] = v
        elif k in ("note", "comment"):
            text = str(v)
            if len(text) > 20000:
                raise ValueError(f"{k} must be at most 20,000 characters")
            out[k] = text
        elif k in ("buy_price", "exit_price"):
            if v in (None, ""):
                out[k] = None
                continue
            f = float(v)
            if not (f > 0):
                raise ValueError(f"{k} must be a positive number")
            out[k] = round(f, 2)
        elif k in ("buy_date", "exit_date"):
            if v in (None, ""):
                out[k] = None
                continue
            if not _DATE.match(str(v)):
                raise ValueError(f"{k} must be YYYY-MM-DD")
            date.fromisoformat(str(v))
            out[k] = str(v)
        elif k == "size":                             # fraction of a full position held
            if v in (None, ""):
                out[k] = None
                continue
            f = float(v)
            if not 0 < f <= 1:
                raise ValueError("size must be a fraction of a full position, above 0 and at most 1")
            out[k] = round(f, 4)
        elif k == "add_price":                        # price paid for a top-up (averaged into buy_price)
            if v in (None, ""):
                out[k] = None
                continue
            f = float(v)
            if not (f > 0):
                raise ValueError("add_price must be a positive number")
            out[k] = round(f, 2)
        elif k == "add_date":
            if v in (None, ""):
                out[k] = None
                continue
            if not _DATE.match(str(v)):
                raise ValueError("add_date must be YYYY-MM-DD")
            date.fromisoformat(str(v))
            out[k] = str(v)
        else:
            raise ValueError(f"unknown field {k}")
    return out


def _apply_size(e: dict, size: float | None, add_price: float | None, add_date: str | None,
                last_px: float, today: str) -> None:
    """Record the position size on a BOUGHT entry. A larger size than before is a top-up: its
    price (default the latest close) is averaged into buy_price by size, and every tranche is
    kept. A first buy without a size is a full position, as before the ladder existed."""
    old = e.get("size")
    if size is None:
        if old is None:
            e["size"] = 1.0
        return
    if old is not None and size > old + 1e-9 and e.get("buy_price"):
        px = add_price or last_px
        tranches = e.setdefault("tranches", [{"date": e.get("buy_date"), "price": e["buy_price"], "size": old}])
        tranches.append({"date": add_date or today, "price": px, "size": round(size - old, 4)})
        e["buy_price"] = round(sum(t["price"] * t["size"] for t in tranches) / sum(t["size"] for t in tranches), 2)
    elif old is None and e.get("buy_price"):
        e["tranches"] = [{"date": e.get("buy_date"), "price": e["buy_price"], "size": size}]
    e["size"] = size


def _comments(entry: dict) -> list[dict]:
    """Keep legacy notes without inventing a time that was never recorded."""
    comments = list(entry.get("comments") or [])
    if not comments and entry.get("note", "").strip():
        comments.append({"text": entry["note"], "created_at": entry.get("note_updated_at")})
    return sorted(comments, key=lambda c: c.get("created_at") or "", reverse=True)


def set_entry(ep_id: str, patch: dict) -> dict:
    """Update your decision on one episode. Buying or exiting without a price fills in the
    latest close and date, which you can then edit."""
    patch = _clean_patch(patch)
    m, ep = None, None
    for mk in _load_markets():
        ep = next((e for e in [*mk["episodes"], *_near(mk)] if e["id"] == ep_id), None)
        if ep is not None:
            m = mk
            break
    if ep is None:
        raise KeyError(f"unknown episode {ep_id}")
    with _lock:
        u = _load_user()
        e = u["entries"].setdefault(ep_id, {})
        comments = _comments(e)
        # New clients append comments; retain support for clients editing the old note field.
        comment = patch.pop("comment", None)
        if comment is None and "note" in patch and patch["note"] != e.get("note", ""):
            comment = patch["note"]
        if comment is not None and comment.strip():
            stamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            comments.insert(0, {"text": comment, "created_at": stamp})
            e.update(comments=comments, note=comment, note_updated_at=stamp)
        e.update(symbol=ep["symbol"], key=ep["key"], first_date=ep["first_date"],
                 board=ep.get("board", "main"))
        sized = patch.get("size") is not None
        size, add_price, add_date = (patch.pop(k, None) for k in ("size", "add_price", "add_date"))
        e.update(patch)
        last_px, today = ep["raw"][-1], m["as_of"]
        if e.get("status") == "BOUGHT":
            if not e.get("buy_date"):
                e["buy_date"] = today
            if not e.get("buy_price"):
                e["buy_price"] = last_px
            _apply_size(e, size, add_price, add_date, last_px, today)
        elif sized and e.get("status") != "EXITED":
            raise ValueError("mark it BOUGHT before recording a position size")
        if e.get("status") == "EXITED":
            if not e.get("buy_date") or not e.get("buy_price"):
                raise ValueError("mark it BOUGHT (with a buy price) before EXITED")
            if not e.get("exit_date"):
                e["exit_date"] = today
            if not e.get("exit_price"):
                e["exit_price"] = last_px
        e["updated"] = date.today().isoformat()
        _save_user(u)
    return view()


def set_settings(patch: dict) -> dict:
    slots = int(patch.get("slots", 0))
    if not 1 <= slots <= 500:
        raise ValueError("slots must be between 1 and 500")
    with _lock:
        u = _load_user()
        u["slots"] = slots
        _save_user(u)
    return view()


# --------------------------------------------------------------------------- merged view
def _load_markets() -> list[dict]:
    """Each strategy keeps its own market file and signal dates."""
    out = []
    for board, p in (("main", MARKET), ("sme", SME_MARKET), ("ipo", IPO_MARKET), ("bear", BEAR_MARKET),
                     ("above", ABOVE_MARKET)):
        if p.exists():
            out.append({**json.loads(p.read_text(encoding="utf-8")), "board": board})
    if not out:
        raise FileNotFoundError("no ledger yet — produced by run_daily.py (next-bull watch)")
    return out


def _near(market: dict) -> list[dict]:
    """Signals above Rs 200 one condition short of the rule (write_above). Files from before
    27 Dec 2026 list them without their closes, so nothing can be recorded on those."""
    return [e for e in market.get("near") or [] if "close" in e]


def _ffill(xs: list) -> np.ndarray:
    """Closes with gaps (a thinly traded day) carried forward."""
    a = np.array([np.nan if x is None else x for x in xs], float)
    for k in range(1, len(a)):
        if np.isnan(a[k]):
            a[k] = a[k - 1]
    return a


def _second_list(ep: dict) -> bool:
    return bool(ep.get("migrant")) or (ep.get("board") == "ipo" and ep.get("ipo_tier") in ("H", "R"))


def _load_ladder() -> dict | None:
    """Today's market ladder with its state history, or None before the first daily run."""
    try:
        return json.loads(LADDER.read_text(encoding="utf-8")) if LADDER.exists() else None
    except (OSError, ValueError):
        return None


def _ladder_fields(lad: dict | None, ep: dict, ue: dict, board: str, pri: int, age: int,
                   status: str, shown: str, in_queue: bool) -> dict:
    """Position size for one episode under the market ladder (market_ladder.py).

    The ladder sizes buyable signals (P1-P5) of the boards it applies to: the rung the market
    was on when the signal fired, the rung today, and what to do about the difference.
      PILOT / ADD / FULL  an undecided signal still on the list: buy at today's size
      PROMOTED            an undecided signal whose market has climbed a rung since it fired
      TOP UP              a holding smaller than today's size
      HOLD / WATCH        nothing to do
      LAPSED              no top-up any more: the market left the recovery, the signal is older
                          than carry_sessions without the size rising, it closed 50% below its
                          high since the signal, or (SME) it slipped more than 10% below its pivot
    """
    held = status == "BOUGHT"
    out = {"size_held": float(ue.get("size") or 1.0) if held else None, "in_topup": False}
    if not lad or board not in lad.get("apply_to", []) or pri > QUEUE_MAX_PRIORITY:
        return out
    from market_ladder import CYCLE, label, states_since
    states = states_since(lad, ep["first_date"])
    if not states:
        return out
    s0, s1 = states[0], states[-1]
    z0, z1 = float(lad["sizes"].get(s0, 0)), float(lad["sizes"].get(s1, 0))
    out.update(ladder_first=s0, ladder_now=s1, size_first=z0, size_now=z1)
    if not held and shown not in OPEN:
        return out
    carry = int(lad["carry_sessions"])
    close = [x for x in ep["close"] if x is not None]
    why = None
    if not all(s in CYCLE for s in states):
        why = "the market left the recovery after this signal"
    elif close and close[-1] <= (1 - TRAIL) * max(close):
        why = f"closed {TRAIL:.0%} below its high since the signal"
    elif ep.get("failed"):                            # SME: the tested rule drops a slipped breakout
        why = f"closed {-ep['vs_pivot']:.0%} back below its breakout pivot: a failed breakout"
    elif age > carry:
        why = f"no higher rung within {carry} sessions of the signal"
    can_add = why is None and z1 > 0
    if held:
        zh = out["size_held"]
        action = "TOP UP" if can_add and z1 > zh + 1e-9 and zh > TRACK_SIZE else "HOLD"
        target = z1 if action == "TOP UP" else zh
    elif not can_add:
        action, target = "LAPSED", 0.0
    elif z1 > z0 + 1e-9:
        action, target = "PROMOTED", z1
    elif in_queue or ep.get("on_list_today"):
        action, target = label(z1, s1), z1
    else:
        action, target = "WATCH", None
    out.update(ladder_action=action, size_target=target, in_topup=action in ("TOP UP", "PROMOTED"),
               carry_left=max(0, carry - age), ladder_why=why)
    return out


def _position(ep: dict, dates: list[str], u: dict) -> dict:
    """Return and trailing stop since your buy, on the split-adjusted closes."""
    if not (u.get("buy_date") and u.get("buy_price")):
        return {}
    d0 = dates[ep["start"]:ep["start"] + len(ep["close"])]
    close, raw = _ffill(ep["close"]), _ffill(ep["raw"])
    b = max(0, int(np.searchsorted(d0, u["buy_date"])))
    if b >= len(close):
        return {"pending": True}
    end = len(close) - 1
    if u.get("status") == "EXITED" and u.get("exit_date"):
        end = max(b, min(end, int(np.searchsorted(d0, u["exit_date"], side="right")) - 1))
    f_buy = close[b] / raw[b] if raw[b] else 1.0
    entry = u["buy_price"] * f_buy                     # buy price on the adjusted basis
    peak = np.nanmax(close[b:end + 1])
    stop = (1 - TRAIL) * max(peak, entry)
    f_now = close[end] / raw[end] if raw[end] else 1.0
    out = {"entry_adj": _r(entry), "peak_close": _r(peak / f_now), "stop_price": _r(stop / f_now),
           "last_close": _r(raw[end]), "held_sessions": int(end - b),
           "ret": _r(close[end] / entry - 1, 4), "peak_ret": _r(peak / entry - 1, 4),
           "stop_hit": bool(u.get("status") == "BOUGHT" and close[end] <= stop)}
    if u.get("status") == "EXITED" and u.get("exit_price"):
        out["ret"] = _r(u["exit_price"] / u["buy_price"] - 1, 4)
    return out


def view() -> dict:
    markets = _load_markets()
    m = markets[0]
    u = _load_user()
    lad = _load_ladder()
    from market_ladder import states_since
    from must_buy import OPEN_SESSIONS, RULE as MUST_RULE, label as must_label
    # Count the source scanner's sessions; use newer market sessions to age stale snapshots.
    session_dates = sorted({d for mk in markets for d in mk["dates"]})
    rows, above_near = [], []
    for mk in markets:
        dates = mk["dates"]
        source_sessions = sorted(set(dates) | {d for d in session_dates if d > mk["as_of"]})
        undecided = {e["id"] for e in _near(mk)} - set(u["entries"])
        for ep in [*mk["episodes"], *_near(mk)]:
            board = ep.get("board", "main")
            ue = u["entries"].get(ep["id"], {})
            status = ue.get("status", "NEW")
            shown = "EXPIRED" if status == "NEW" and not ep["live"] else status
            a = ep["tier_a_now"] if ep["on_list_today"] else ep["first_tier_a"]
            sm = ep["small_now"] if ep["on_list_today"] else ep["first_small"]
            close = [x for x in ep["close"] if x is not None]
            row = {k: v for k, v in ep.items() if k not in ("close", "raw", "start")}
            rung = (states_since(lad, ep["first_date"]) if lad else [])[:1]
            must = must_label(ep, rung[0] if rung else None)
            # grade X is never a buy, also when a must buy turns X while it is on the list
            top = must["must_buy"] and ep.get("grade") != "X"
            pri = MUST_PRIORITY if top else _priority(ep)
            age = len(source_sessions) - bisect_right(source_sessions, ep["first_date"])
            fresh = 0 <= age < QUEUE_SIGNAL_AGE and ep["first_date"] <= source_sessions[-1]
            young = 0 <= age <= SME_QUEUE_AGE if board == "sme" else fresh
            # A deliberate follow-up stays queued until the user resolves it, even after
            # the signal ages, drops off its scanner, or no longer passes the grade filter.
            in_queue = status in PENDING or (
                shown == "NEW" and pri <= QUEUE_MAX_PRIORITY and young and ep.get("queue_current", True))
            # a must buy waits longer: bought up to 20 sessions late they did as well (must_buy_lab.py)
            must_open = bool(top and 0 <= age <= OPEN_SESSIONS and not ep.get("failed")
                             and shown in OPEN)
            in_queue = in_queue or (must_open and shown == "NEW")
            comments = _comments(ue)
            # small SMEs: no must buys since 27 Dec 2026 (must_buy.py). Their own group, queued like their scan
            small_open = bool(must.get("must_small") and 0 <= age <= OPEN_SESSIONS and not ep.get("failed") and shown in OPEN)
            # above Rs 200: the same rule and the same 20 sessions, in its own group and never queued
            above_open = bool(must.get("must_above") and ep.get("grade") != "X" and 0 <= age <= OPEN_SESSIONS
                              and shown in OPEN)
            row.update(**must, must_open=must_open, small_open=small_open, above_open=above_open, rung_first=rung[0] if rung else None,
                       best_since_signal=_r(max(close) / close[0] - 1, 4) if close else None)
            row.update(board=board, sme=board == "sme", status=status, shown_status=shown,
                       source_label="Next Bull above ₹200" if ep.get("above_200") else {"main": "Next Bull", "sme": "SME buy", "ipo": "IPO", "bear": "Bear reversal"}[board],
                       priority_label="Must" if top else "BR" if board == "bear" else "₹200+" if ep.get("above_200")
                       else "2nd" if _second_list(ep) else f"P{pri}",
                       second_list=_second_list(ep) and not must["must_buy"] and not ep.get("low_promoter"),
                       note=ue.get("note", ""),
                       comments=comments, note_updated_at=ue.get("note_updated_at"),
                       first_signal_age_sessions=age, in_queue=in_queue,
                       buy_date=ue.get("buy_date"), buy_price=ue.get("buy_price"),
                       exit_date=ue.get("exit_date"), exit_price=ue.get("exit_price"),
                       tier_a=bool(a), small=bool(sm), priority=pri,
                       last_price=next((x for x in reversed(ep["raw"]) if x is not None), None),
                       ret_since_signal=_r(close[-1] / close[0] - 1, 4) if close else None,
                       new_this_week=fresh)
            row.update(_ladder_fields(lad, ep, ue, board, pri, age, status, shown, in_queue))
            if ue.get("tranches"):
                row["tranches"] = ue["tranches"]
            if status in ("BOUGHT", "EXITED"):
                row["position"] = _position(ep, dates, ue)
            (above_near if ep["id"] in undecided else rows).append(row)
    # queue order: priority group, then on today's list, then the scan's own score, then oldest first
    for r in rows:
        r["rank_score"] = next((r[k] for k in ("leader_score", "quality_score", "ipo_rank")
                                if r.get(k) is not None), None)
    # (IPO B and bear reversal share a number: the IPO goes first)
    rows.sort(key=lambda r: (r["priority"], r["board"] == "bear", not r["second_list"], not r["on_list_today"], -(r["rank_score"] or 0), r["first_date"]))
    # The queue is always in priority order: a comment never moves a signal. Everything outside it: newest comment first.
    queue = [r for r in rows if r["in_queue"]]
    rows = queue + sorted((r for r in rows if not r["in_queue"]), key=lambda r: r["note_updated_at"] or "", reverse=True)
    holdings = [r for r in rows if r["status"] == "BOUGHT"]
    for n, r in enumerate(queue, 1):
        r["queue_rank"] = n
    slots = int(u.get("slots", DEFAULT_SLOTS))
    # a pilot or half position takes that share of a slot
    used_size = round(sum(r["size_held"] or 1.0 for r in holdings), 2)
    rules = dict(m.get("rules") or {"quiet": QUIET, "live": LIVE, "trail": TRAIL})
    rules.update(must=MUST_RULE, sme=SME_RULE, migrant=MIGRANT_RULE, ipo=IPO_RULE, bear=BEAR_RULE,
                 track_size=TRACK_SIZE, queue_max_priority=QUEUE_MAX_PRIORITY, queue_signal_age=QUEUE_SIGNAL_AGE, sme_queue_age=SME_QUEUE_AGE,
                 priority={str(k): {"group": g, "evidence": h} for k, (g, h) in PRIORITY.items()})
    as_of = {x["board"]: x["as_of"] for x in markets}
    return {"as_of": m["as_of"], "sme_as_of": as_of.get("sme"), "ipo_as_of": as_of.get("ipo"),
            "bear_as_of": as_of.get("bear"),
            "rules": rules, "slots": slots,
            "used": len(holdings), "free": max(0, slots - len(holdings)),
            "used_size": used_size, "free_size": round(max(0.0, slots - used_size), 2),
            "ladder": None if lad is None else {k: v for k, v in lad.items() if k != "history"},
            "counts": {"queue": len(queue), "holdings": len(holdings),
                       "must": sum(1 for r in rows if r["must_open"]),
                       "small": sum(1 for r in rows if r["small_open"]),
                       "above": sum(1 for r in rows if r["above_open"]),
                       "topup": sum(1 for r in rows if r["in_topup"]),
                       "queue_by_source": {board: sum(r["board"] == board for r in queue)
                                           for board in ("main", "sme", "ipo", "bear")},
                       "stop_alerts": sum(1 for r in holdings
                                          if (r.get("position") or {}).get("stop_hit")),
                       "new_this_week": sum(1 for r in rows if r["new_this_week"]),
                       "on_list_today": sum(1 for r in rows if r["on_list_today"]),
                       "sme": sum(1 for r in rows if r["sme"]),
                       "ipo": sum(1 for r in rows if r["board"] == "ipo"),
                       "bear": sum(1 for r in rows if r["board"] == "bear"),
                       "episodes": len(rows)},
            "above_near": above_near,
            "rows": rows}


if __name__ == "__main__":
    from bagger_data import load
    from bagger_lab import Panel
    p = Panel(load())
    write_market(p)
    write_above(p)
    write_sme_market()
    v = view()
    c = v["counts"]
    print(f"as of {v['as_of']}: {c['episodes']} episodes in the last year · {c['on_list_today']} "
          f"on today's list · queue {c['queue']} · new this week {c['new_this_week']} · "
          f"slots {v['used']}/{v['slots']}")
    for r in [r for r in v["rows"] if r["in_queue"]][:15]:
        print(f"  P{r['priority']} {r['symbol'] + (' [SME]' if r['sme'] else ''):18s} first {r['first_date']} Rs{r['first_price']}"
              f"  on {r['sessions_on']}d/{r['streaks']}x  {'TODAY' if r['on_list_today'] else 'off ' + str(r['sessions_since_last']) + 'd':>8s}"
              f"  since signal {100 * (r['ret_since_signal'] or 0):+.0f}%")
