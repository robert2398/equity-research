"""Daily IPO scanner: every NSE IPO in its first year, its base, and the lab-tested buy signal
(ipo_lab.py, reports/IPO_LAB.md). No LLM; the only network call is NSE's issue list, at most
once a day (ipo_data.fetch_issues).

Buy signal = the first close above every high since listing (incl. the listing-day high),
after >= 15 sessions of base, on >= 1.5x the 20-day median traded value, within the first
252 sessions; listed at < 30% listing-day gain; a breakout counts as a signal for 10 sessions.

    A  SME board, bull clock not NEUTRAL. Lab (2016-26 IPOs, entries with 2 years of
       history): doubled within 2y 67-69% in washout / early bull / broad bull, median
       trailing-stop trade +40% to +172%; NEUTRAL was mixed (1y median -24%).
    B  main board < Rs 5,000 cr at listing, bull clock EARLY BULL. Lab: doubled within 2y
       54%, trailing-stop median +19%; other clock phases were flat to negative.

    H  SME board, first breakout after a hot listing (>= 30% on day one), clock WASHOUT or EARLY
       BULL. 2022-24: 28 trades, 61% doubled, 4 reached 5x; 2025-26: 2 of 29 so far.
    R  SME board, a later base: a new high > 40 sessions after the last breakout day, still in the
       first year, same clock. 2022-24: 27 trades, 67% doubled, 5 reached 5x; 2025-26: none of 62.

H and R get the status SECOND, not BUY: they are for free slots only. On their own they produce 5x
winners, but a 20-stock book did a little worse when they took slots from the main setups, and both
lost money in a broad bull or neutral market (leader_lab.py). Not signals: main board after a hot listing or >= Rs 5,000 cr
(less room to run), later main-board bases (no 5x in 31 trades), and a bull clock outside the
rule's phases (shown, marked "clock").

    python bear_reversal/ipo_watch.py        # writes ui_data/ipo_watch.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

OUT = HERE / "ui_data" / "ipo_watch.json"
FRESH = 10                   # a breakout stays a buy signal this many sessions
from ipo_lab import RULE_CLOCK, SMALL_MAIN  # noqa: E402  (rules shared with the lab)
NEAR_PIVOT = 0.15            # basing names within 15% of the pivot are listed as "near"
NOTES = {
    "A": "SME board · breakout after a calm listing — lab: doubled within 2y 67-69% (clock "
         "washout / early bull / broad bull), median trailing-stop trade +40% or better",
    "B": "main board < ₹5,000cr · breakout in an early bull — lab: doubled within 2y 54%, "
         "median trailing-stop trade +19% (weaker evidence)",
    "H": "SME board · first breakout after a hot listing, washout / early bull — 2022-24: 61% "
         "doubled, 4 of 28 reached 5x; 2025-26: 2 of 29 so far. Second list: for free slots only",
    "R": "SME board · later base in the first year, washout / early bull — 2022-24: 67% doubled, "
         "5 of 27 reached 5x; 2025-26: none of 62 so far. Second list: for free slots only",
}
THIN_CR = 0.10               # Rs 10 lakh a day: under this a position is hard to build


def _clock_today() -> dict:
    """Bull clock from today's next-bull watch (same day), else computed from the panel."""
    p = HERE / "ui_data" / "next_bull_watch.json"
    try:
        r = json.loads(p.read_text(encoding="utf-8"))["regime"]
        return {"phase": r["phase"], "note": r.get("note"), "breadth200": r.get("breadth200"),
                "source": "next-bull watch"}
    except Exception:
        from ipo_lab import clock
        c = clock()
        return {"phase": str(c.iloc[-1]), "note": None, "breadth200": None, "source": "computed"}


def _ladder_today(as_of: str) -> dict | None:
    """Market ladder (market_ladder.py) from today's next-bull watch, else computed. Context for
    the IPO rule unless bear_reversal.yaml lists `ipo` under ladder.apply_to."""
    try:
        import market_ladder
        lad = market_ladder.load()
        if lad is None or lad.get("as_of") != as_of:
            lad = market_ladder.today(as_of)
        return lad
    except Exception as e:                            # the IPO scan never depends on it
        print(f"  market ladder skipped: {type(e).__name__}: {e}")
        return None


def _upcoming() -> list[dict]:
    """Issues open or closed but not yet listed, from NSE's cached list."""
    from ipo_data import BOARD_OF, ISSUES
    if not ISSUES.exists():
        return []
    d = pd.DataFrame(json.loads(ISSUES.read_text(encoding="utf-8")))
    d = d[d["securityType"].isin(list(BOARD_OF)) & (d["listingDate"].astype(str).str.strip() == "-")]
    d["end"] = pd.to_datetime(d["ipoEndDate"], format="%d-%b-%Y", errors="coerce")
    d = d[d["end"] >= pd.Timestamp.today().normalize() - pd.Timedelta(days=10)]
    d = d.drop_duplicates(["symbol", "ipoStartDate"]).sort_values("end")
    return [{"symbol": r.symbol, "company": r.company,
             "board": "SME" if r.securityType == "SME" else "MAIN",
             "price_range": str(r.priceRange), "open": r.ipoStartDate, "close": r.ipoEndDate}
            for r in d.itertuples()]


def _v2_ipo_score(r: dict, g: pd.DataFrame, t_eval: int, n500: pd.Series | None = None,
                  fund_row: dict | None = None) -> float:
    from quality_score import score_ipo
    c = g["close"].to_numpy(float)
    tv = g["turnover"].to_numpy(float)
    ma20 = float(np.nanmean(c[max(0, t_eval - 19):t_eval + 1])) if len(c) else np.nan
    ext20 = (c[t_eval] / ma20 - 1) if (np.isfinite(ma20) and ma20 > 0) else np.nan
    med20_tv = float(np.nanmedian(tv[max(0, t_eval - 19):t_eval + 1])) if len(tv) else np.nan
    rel_list = np.nan
    if n500 is not None and len(n500) and len(c):
        d0, dt = pd.Timestamp(g["date"].iloc[0]), pd.Timestamp(g["date"].iloc[t_eval])
        b0, bt = n500.asof(d0), n500.asof(dt)
        if pd.notna(b0) and pd.notna(bt) and b0 > 0 and c[0] > 0:
            rel_list = (c[t_eval] / c[0]) / (bt / b0) - 1
    f = fund_row or {}
    row_df = pd.DataFrame([{
        "board": r["board"], "mcap_list_cr": r.get("mcap_list_cr", np.nan),
        "t": t_eval, "ext20": ext20, "rel_list": rel_list,
        "med20_tv_cr": med20_tv / 1e7 if np.isfinite(med20_tv) else np.nan,
        "de": f.get("de", np.nan), "roce": f.get("roce", np.nan), "opm": f.get("opm", np.nan),
    }])
    return float(score_ipo(row_df).iloc[0])


def _fund_lookup(symbols: list[str], as_of: pd.Timestamp) -> dict[str, dict]:
    """Offline Screener annual fundamentals known as of `as_of` (no network calls)."""
    try:
        from nextbull_lab import fund_features
        X = pd.DataFrame({"symbol": sorted(set(symbols)), "close": 100.0, "date": pd.Timestamp(as_of)})
        if X.empty:
            return {}
        F = fund_features(X)
        return {r.symbol: {"de": getattr(r, "de", np.nan), "roce": getattr(r, "roce", np.nan),
                           "opm": getattr(r, "opm", np.nan)} for r in F.itertuples()}
    except Exception:
        return {}


def _n500_bench() -> pd.Series | None:
    try:
        from data_access import DataAccess
        s = DataAccess().bench_close("broad")
        s.index = pd.to_datetime(s.index)
        return s.sort_index()
    except Exception:
        return None


def _t2t_symbols() -> set[str]:
    try:
        from sme_data import load as load_sme
        w = load_sme()
        t2t = w.get("is_t2t")
        if t2t is None or t2t.empty:
            return set()
        last = t2t.iloc[-1]
        return set(last[last == True].index.astype(str))          # noqa: E712
    except Exception:
        return set()


def _company_facts() -> dict | None:
    """Company size and traded value of every SME stock (must_buy.small_facts)."""
    try:
        from must_buy import small_facts
        from sme_data import load as load_sme
        return small_facts(load_sme())
    except Exception as e:                            # the scan runs without it; no must buys then
        print(f"  company sizes skipped: {type(e).__name__}: {e}")
        return None


def lane(board: str, mcap, listing_gain: float, k: int) -> str | None:
    """The rule a breakout falls under: k = 0 for the first breakout, 1+ for a later base."""
    from ipo_lab import LG_MAX
    if board == "SME":
        return "R" if k else ("A" if listing_gain < LG_MAX else "H")
    return "B" if k == 0 and listing_gain < LG_MAX and mcap < SMALL_MAIN else None


def _base(board: str, c: np.ndarray, h: np.ndarray, tv: np.ndarray, t: int) -> dict:
    """An SME signal's base, first or later, and how far the stock had risen before it (sme_base.py)."""
    from ipo_lab import breakout_days, min_base_for
    from sme_base import describe
    if board != "SME":
        return {}
    d = describe(c, breakout_days(c, h, tv, min_base=min_base_for(board)), t)
    return {"base": d["base"], "base_run": d["base_run"]}


def _row(r, g: pd.DataFrame, clock: str, ref: dict | None = None,
         n500: pd.Series | None = None, fund_map: dict | None = None,
         t2t_syms: set[str] | None = None) -> dict:
    from ipo_data import size_bucket
    from ipo_lab import LG_MAX, REBASE_GAP, VOL, WINDOW, breakout_days, breakouts, min_base_for
    c, h, tv = (g[k].to_numpy(float) for k in ("close", "high", "turnover"))
    raw = g["close_raw"].to_numpy(float)
    n = len(c) - 1                                   # sessions since listing
    mb = min_base_for(r["board"])
    f_now = raw[-1] / c[-1] if c[-1] else 1.0         # adjusted -> today's quote basis
    hi = float(np.nanmax(h))
    med20 = float(np.nanmedian(tv[-20:])) if len(tv) else np.nan
    found = breakouts(c, h, tv, min_base=mb)
    if r["board"] == "MAIN":                         # later main-board bases never paid: first only
        found = found[:1]
    t, depth = found[-1] if found else (None, None)
    big = r["board"] == "MAIN" and not (r["mcap_list_cr"] < SMALL_MAIN)
    calm = r["listing_gain"] < LG_MAX
    # an SME past its last signal is building a later base (lane R) until its first year ends
    rebasing = bool(r["board"] == "SME" and t is not None and n <= WINDOW
                    and n - breakout_days(c, h, tv, min_base=mb)[-1] >= REBASE_GAP)
    tier = lane(r["board"], r["mcap_list_cr"], r["listing_gain"],
                len(found) if rebasing or not found else len(found) - 1)
    ok_clocks = RULE_CLOCK.get(tier, ())
    clock_ok = clock in ok_clocks
    t_eval = t if t is not None and not rebasing else n
    qscore = (_v2_ipo_score(r, g, t_eval, n500, (fund_map or {}).get(r["symbol_now"]))
              if tier else None)
    is_t2t = bool(t2t_syms and r["symbol_now"] in t2t_syms)
    warnings = []
    if is_t2t:
        warnings.append("T2T (-ST surveillance)")
    if t is not None and t < 25:
        warnings.append("pre-30d anchor unlock")
    if np.isfinite(med20) and med20 / 1e7 < THIN_CR:
        warnings.append(f"thin: about ₹{med20 / 1e5:.0f} lakh a day")
    row = {
        "symbol": r["symbol_now"], "company": r["company"], "board": r["board"],
        "size": size_bucket(r["board"], r["mcap_list_cr"]),
        "listing_date": str(r["listing_date"].date()), "sessions": int(n),
        "issue_price": r["issue_price"], "listing_gain": round(float(r["listing_gain"]), 4),
        "mcap_list_cr": None if pd.isna(r["mcap_list_cr"]) else round(float(r["mcap_list_cr"])),
        "mcap_now_cr": None if pd.isna(r["mcap_list_cr"])
        else round(float(r["mcap_list_cr"] * c[-1] / c[0])),
        "close": round(float(raw[-1]), 2), "from_issue": round(float(c[-1] / r["issue_adj"] - 1), 4),
        "from_list_close": round(float(c[-1] / c[0] - 1), 4),
        "off_high": round(float(c[-1] / hi - 1), 4),
        "base_depth": round(float(1 - np.nanmin(c) / hi), 4) if n else None,
        "turnover_cr": round(med20 / 1e7, 2) if np.isfinite(med20) else None,
        "tier": tier, "calm_listing": bool(calm), "clock_ok": bool(clock_ok), "big": bool(big),
        "t2t": is_t2t, "warnings": warnings,
        # 0-100 V2 IPO Quality Score: small listing mcap + lock-in maturity + unextended base + balance sheet
        "rank": qscore, "quality_score": qscore,
    }
    if t is not None:
        row.update(signal_date=str(g["date"].iloc[t].date()), signal_age=int(n - t),
                   signal_price=round(float(c[t] * f_now), 2),
                   since_signal=round(float(c[-1] / c[t] - 1), 4), signal_depth=round(depth, 4), **_base(r["board"], c, h, tv, t))
        fresh = n - t <= FRESH
        if fresh and tier and clock_ok:
            row["status"] = "SECOND" if tier in SECOND else "BUY"
        elif fresh:
            row["status"] = "BREAKOUT"               # broke out, but not under a tested rule
        elif rebasing:
            row["status"] = "REBASING"
        else:
            row["status"] = "TRIGGERED"
        if rebasing:
            row.update(pivot=round(hi * f_now, 2), to_pivot=round(float(hi / c[-1] - 1), 4),
                       needs_turnover_cr=round(VOL * med20 / 1e7, 2) if np.isfinite(med20) else None)
    elif n > WINDOW:
        row["status"] = "PAST WINDOW"
    else:
        pivot = hi * f_now
        row.update(pivot=round(pivot, 2), to_pivot=round(float(hi / c[-1] - 1), 4),
                   needs_turnover_cr=round(VOL * med20 / 1e7, 2) if np.isfinite(med20) else None)
        row["status"] = "TOO NEW" if n < mb else "BASING"
    why = []
    if not calm and r["board"] == "MAIN":
        why.append(f"listing gain {row['listing_gain']:+.0%} ≥ {LG_MAX:.0%} (hot main-board listings tested weaker)")
    if r["board"] == "MAIN" and pd.isna(r["mcap_list_cr"]):
        why.append("listing market cap not on file yet (NSE's monthly file): rule B cannot be checked")
    elif big:
        why.append("main board ≥ ₹5,000cr at listing (less room to run)")
    if tier and not clock_ok:
        why.append(f"market filter reads {clock.lower()}; rule {tier} works in " + " / ".join(x.lower() for x in ok_clocks))
    row["why_not"] = why
    return row


def ledger_episodes(ipo: dict, clk: pd.Series, clock_now: str,
                    ref: dict | None = None, n500: pd.Series | None = None,
                    fund_map: dict | None = None, facts: dict | None = None) -> tuple[list[str], list[dict]]:
    """Signal-ledger episodes: one per IPO breakout that passed the rule on its signal date
    (tier, listing gain, bull clock that day), within the ledger's backfill or still held.
    Closes sit on the union of trading dates, carried over days a thin SME did not trade."""
    from ipo_lab import breakouts, min_base_for
    from must_buy import fact
    from signal_ledger import BACKFILL, IPO_MARKET, IPO_PREFIX, LIVE, _r, held_ids, keep_decided
    t, px = ipo["table"].set_index("id"), ipo["prices"]
    dates = pd.DatetimeIndex(sorted(px["date"].unique()))
    last_i = len(dates) - 1
    held = held_ids("ipo")
    found = []
    for iid, g in px.groupby("id", sort=False):
        r = t.loc[iid]
        g = g.sort_values("date")
        c, h, tv = (g[k].to_numpy(float) for k in ("close", "high", "turnover"))
        for k, (tb, _) in enumerate(breakouts(c, h, tv, min_base=min_base_for(r["board"]))):
            tier = lane(r["board"], r["mcap_list_cr"], r["listing_gain"], k)
            sig = g["date"].iloc[tb]
            ep_id = f"{IPO_PREFIX}{r['symbol_now']}:{sig.date()}"
            i0 = int(dates.get_loc(sig))
            ok_clocks = RULE_CLOCK.get(tier, ())
            if (clk.asof(sig) not in ok_clocks or last_i - i0 > BACKFILL) and ep_id not in held:
                continue
            found.append((i0, ep_id, r, tier, g, tb, ok_clocks, _base(r["board"], c, h, tv, tb)))
    first = min((f[0] for f in found), default=last_i)
    eps = []
    for i0, ep_id, r, tier, g, tb, ok_clocks, base in found:
        s = g.set_index("date")
        close = s["close"].reindex(dates[i0:]).ffill()
        raw = s["close_raw"].reindex(dates[i0:]).ffill()
        age = len(g) - 1 - tb                        # the stock's own sessions since the signal
        last_on = g["date"].iloc[tb + min(age, FRESH)]
        since_last = last_i - int(dates.get_loc(last_on))
        traded_recently = g["date"].iloc[-1] >= dates[-1] - pd.Timedelta(days=10)
        c0 = float(g["close"].iloc[0])
        m = r["mcap_list_cr"]
        qsc = _v2_ipo_score(r.to_dict(), g.reset_index(drop=True), tb, n500,
                            (fund_map or {}).get(r["symbol_now"]))
        eps.append({
            "id": ep_id, "symbol": r["symbol_now"], "key": ep_id.split(":")[0], "board": "ipo", **base,
            "ipo_tier": tier, "ipo_board": r["board"],
            "ipo_rank": qsc, "quality_score": qsc, "listing_date": str(r["listing_date"].date()),
            "listing_gain": _r(float(r["listing_gain"]), 4), "issue_price": float(r["issue_price"]),
            "first_date": str(g["date"].iloc[tb].date()), "first_price": _r(float(g["close_raw"].iloc[tb])),
            "first_mcap": _r(m * g["close"].iloc[tb] / c0, 0) if pd.notna(m) else None,
            # company size and traded value on the signal day: must_buy.py judges SME listings on them
            "size_cr": _r(fact(facts, "size_cr", g["date"].iloc[tb], r.get("key")), 1) if r["board"] == "SME" else None,
            "traded_cr": fact(facts, "traded_cr", g["date"].iloc[tb], r.get("key")) if r["board"] == "SME" else None,
            "first_tier_a": False, "first_small": False, "tier_a_now": False, "small_now": False,
            "last_on": str(last_on.date()), "sessions_on": int(min(age, FRESH) + 1), "streaks": 1,
            "on_list_today": bool(age <= FRESH and traded_recently and clock_now in ok_clocks),
            "sessions_since_last": int(since_last), "live": bool(since_last <= LIVE),
            "mcap_now": _r(m * g["close"].iloc[-1] / c0, 0) if pd.notna(m) else None, "rs_now": None,
            "start": i0 - first,
            "close": [_r(x) for x in close.to_numpy(float)],
            "raw": [_r(x) for x in raw.to_numpy(float)],
        })

    def prices(old, b0):
        ids = t.index[t["symbol_now"] == old["symbol"]]
        if not len(ids):
            return None
        s = px[px["id"] == ids[0]].sort_values("date").set_index("date")[["close", "close_raw"]]
        s = s.reindex(dates[b0:]).ffill()
        return s["close"].to_numpy(float), s["close_raw"].to_numpy(float)
    eps, first = keep_decided(IPO_MARKET, eps, first, dates, prices)
    return [str(d.date()) for d in dates[first:]], eps


SECOND = ("H", "R")          # rules for free slots only: status SECOND instead of BUY
ORDER = {"BUY": 0, "SECOND": 1, "BREAKOUT": 2, "BASING": 3, "REBASING": 4, "TOO NEW": 5, "TRIGGERED": 6,
         "PAST WINDOW": 7}
RANK_NOTE = ("Rank 0-100 (V2 Quality Score): small listing market cap + post-lock-in base maturity "
             "(Rule B waits ≥ 25 sessions past 30-day anchor unlock) + unextended base + uncrowded "
             "turnover + balance sheet (D/E, ROCE, OPM). Rule A always ranks first, then B. H and R are a second list, for free slots only.")


def sort_key(x: dict) -> tuple:
    """Buy signals: rule A, then B; the second list by rule H and R; inside a rule by rank, then the freshest. Basing: closest to the
    pivot first. The rest: newest listing first."""
    st = ORDER.get(x["status"], 9)
    if x["status"] in ("BUY", "SECOND", "BREAKOUT"):
        return (st, {"A": 0, "B": 1, "H": 2, "R": 2}.get(x["tier"], 3), -(x.get("rank") or -1),
                x.get("signal_age", 999))
    if x["status"] in ("BASING", "REBASING", "TOO NEW"):
        return (st, x.get("to_pivot", 9), 0, 0)
    return (st, -pd.Timestamp(x["listing_date"]).value, 0, 0)


def run(max_age: int = 300) -> dict:
    """IPOs listed within the last `max_age` sessions (the signal window is the first 252)."""
    from ipo_data import load
    from must_buy import add_size
    ipo = load(refresh=True)
    t, px = ipo["table"], ipo["prices"]
    clk = _clock_today()
    last = px["date"].max()
    lp = HERE / "ui_data" / "ipo_lab.json"
    L = json.loads(lp.read_text(encoding="utf-8")) if lp.exists() else {}
    ref = L.get("rank_ref")                           # kept for compatibility
    n500 = _n500_bench()
    fund_map = _fund_lookup(t["symbol_now"].astype(str).tolist(), last)
    t2t_syms = _t2t_symbols()
    ladder = _ladder_today(str(last.date()))
    facts = _company_facts()
    rows = []
    for r in t.itertuples(index=False):
        r = r._asdict()
        g = px[px["id"] == r["id"]].sort_values("date")
        if g.empty or len(g) > max_age + 1 or g["date"].iloc[-1] < last - pd.Timedelta(days=10):
            continue
        row = _row(r, g.reset_index(drop=True), clk["phase"], ref, n500, fund_map, t2t_syms)
        if r["board"] == "SME":
            add_size(row, facts, r["key"], last)
        rows.append(row)
    try:                                              # IPO buy signals in the signal ledger
        from ipo_lab import clock
        from signal_ledger import write_ipo_market
        ldates, eps = ledger_episodes(ipo, clock(), clk["phase"], ref, n500, fund_map, facts)
        write_ipo_market(str(last.date()), ldates, eps)
        ledger_n = len(eps)
    except Exception as e:
        ledger_n = None
        print(f"  ipo ledger skipped: {type(e).__name__}: {e}")
    order = ORDER
    rows.sort(key=sort_key)
    from market_ladder import slim, stage_for
    size = stage_for("ipo", ladder)                   # None unless the ladder sizes IPO signals
    for x in rows:
        if size and x["status"] == "BUY":
            x.update(size)
    lab = {}
    if L:
        lab = {"runs": L.get("runs"), "as_of": L.get("as_of"), "coverage": L.get("coverage"),
               "by_phase": L.get("by_phase", {}).get("LIST"), "phase_name": L.get("phase_name"),
               "by_clock": L.get("by_clock"), "rules": L.get("rules"),
               "rank_halves": (L.get("rank_tests") or {}).get("halves")}
    out = {"as_of": str(last.date()), "clock": clk, "ladder": slim(ladder), "ladder_sizes_ipo": bool(size),
           "tiers": NOTES,
           "rule": "first close above every high since listing, ≥ 15 sessions after listing, "
                   "on ≥ 1.5x the 20-day median traded value, within the first year; SMEs may "
                   "signal again from a later base; buy signal for 10 sessions",
           "rank_note": RANK_NOTE,
           "counts": {s: sum(1 for x in rows if x["status"] == s) for s in order},
           "rows": rows, "upcoming": _upcoming(), "lab": lab, "ledger_episodes": ledger_n}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    return out


if __name__ == "__main__":
    o = run()
    print(f"{o['as_of']} · bull clock {o['clock']['phase']} · " +
          " · ".join(f"{k} {v}" for k, v in o["counts"].items()))
    for x in o["rows"][:25]:
        extra = (f"signal {x.get('signal_date')} ({x.get('signal_age')}d)" if x.get("signal_date")
                 else f"pivot ₹{x.get('pivot')} ({x.get('to_pivot', 0):+.0%})")
        print(f"  {x['status']:11s} {x['tier'] or '-'} {x['symbol']:12s} {x['board']:4s} listed "
              f"{x['listing_date']} gain {x['listing_gain']:+.0%}  ₹{x['close']}  {extra}"
              + (f"  [{'; '.join(x['why_not'])}]" if x["why_not"] else ""))
