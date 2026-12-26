"""SME watch: a BUY signal (tested in sme_bull_lab.py) plus the momentum research list.

BUY rule (sme_bull_lab.py, reports/SME_BULL_LAB.md): an SME-board stock listed over a year closes
above its highest close of the prior year (>= 60 sessions of it) on >= 1.5x its 50-day median
volume, while the main-market bull clock (ipo_lab.clock) reads WASHOUT or EARLY BULL; traded on
>= 80% of the last 126 sessions, median daily traded value >= Rs 10 lakh, price >= Rs 5. It stays
a buy for FRESH sessions after the breakout while the clock still qualifies. Stocks in their first
year belong to the IPO watch (rule A). Evidence and limits: reports/SME_BULL_LAB.md.

Lane M, the same breakout in a stock that moved from the SME to the main board under
MIGRANT_DAYS sessions ago. Next Bull needs 260 main-board sessions, so for a year these stocks
were in no scan at all: 58 of 145 doubled in that window and 10 made 5x. The breakout reached 5x in 6
of 28 trades in 2022-24 and in none of 21 since, and a 20-stock book did worse with it, so its status
is SECOND (for free slots only), not BUY.

How much to buy comes from the market ladder (market_ladder.py): each BUY carries the size for
today's rung (pilot in a washout / attempt, half in prove-it, full once the market confirms). The
ladder never adds or removes a BUY; the top-ups of earlier signals are in the signal ledger.

Momentum research list (unchanged, not a buy):

Rule (chosen by sme_lab.py, reports/SME_LAB.md): an SME-board stock whose 6-month return ranks in
the top 10% of eligible SME stocks (RS rank >= 90), with >= 260 sessions of history, traded on
>= 90% of the last 126 sessions and a median daily traded value >= Rs 0.5 cr. Prices are
split/bonus-adjusted (sme_data.py).

Why this rule: of the variants tested it was the only one better than the SME universe in both
usable periods on the longer-horizon measures (2x within a year 34% vs 23% in 2023-24, 20% vs
11% in 2025-26; median trailing-stop trade -18% vs -22% and -12% vs -31%). Its 3-month result
was mixed, absolute SME outcomes were mostly negative, and more liquid SMEs did WORSE. The old
SME watch (bear-reversal rules vs the Nifty 500) fired 22 times in six years.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

MIN_HISTORY = 260
# BUY rule (sme_bull_lab.py)
BUY_FLOOR = 1e6             # Rs 10 lakh median daily traded value (60 sessions)
BUY_TRADED = 0.80           # traded on >= 80% of the last 126 sessions
BUY_MIN_HISTORY = 120
SEASONED = 252              # listed over a year (or traded before the panel starts in 2020)
HIGH_LOOKBACK = 252         # pivot = highest close of the prior year (>= 60 sessions of it)
BREAKOUT_VOL = 2.0          # volume vs its 50-day median (chosen with PROM_MIN in the November 2026 audit, tuned on 2016-26)
PROM_MIN = 50.0             # minimum promoter holding when fundamentals are on file
BUY_CLOCK = ("WASHOUT", "EARLY BULL")
MIGRANT_DAYS = 260          # lane M: main-board sessions since leaving the SME board (then Next Bull takes over)
FRESH = 10                  # a breakout stays a buy this many sessions
NEAR_PIVOT = 0.90           # "basing": seasoned, eligible, within 10% below the pivot
SLIP_MAX = 0.10             # a breakout closing > 10% back below its pivot is FAILED, off the list:
                            # never seen in the 2020-24 lab, the 3 cases in 2025 lost ~73% in a year
TRADED_FRACTION = 0.90
MIN_TURNOVER = 5e6          # Rs 0.5 cr median daily traded value (60 sessions)
RS_MIN = 90.0
MAX_NAMES = 10
LAB_NOTE = ("SME momentum (RS rank vs other SMEs >= 90): a research list, not a buy. Tested "
            "2023-24 / 2025-26: doubled within a year 34% / 20% vs 23% / 11% for all SMEs, but the "
            "median trailing-stop trade still lost (-18% / -12%). The buy signal is the SME breakout "
            "rule (SME buy signals table).")
BUY_NOTE = None             # filled from the lab (ui_data/sme_bull_lab.json) when it exists


def signal_frame(w: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The run() rule on every session (date x stock): (signal bool, RS rank vs SME peers).
    Feeds the SME side of the signal ledger."""
    c, tv = w["close"], w["turnover"]
    sme = (w["is_sme"] == True)                                      # noqa: E712
    n_hist = c.notna().cumsum()
    traded = c.notna().rolling(126, min_periods=126).sum() / 126
    tv60 = tv.rolling(60, min_periods=1).median()
    raw = w["close_raw"].reindex(index=c.index, columns=c.columns)
    elig = (sme & c.notna() & (n_hist >= MIN_HISTORY) & (traded >= TRADED_FRACTION)
            & (tv60 >= MIN_TURNOVER) & (raw >= 5))
    rs = (c / c.shift(126) - 1).where(elig).rank(axis=1, pct=True) * 100
    return (rs >= RS_MIN).fillna(False), rs


_CLOCK = None


def bull_clock() -> pd.Series:
    """Main-market bull clock on every session (ipo_lab.clock), computed once per process."""
    global _CLOCK
    if _CLOCK is None:
        from ipo_lab import clock
        _CLOCK = clock()
    return _CLOCK


def buy_features(w: dict) -> dict[str, pd.DataFrame]:
    """Date x stock frames for the BUY rule: breakout (bool), pivot (prior 1-year closing high,
    adjusted), vratio, tv60, rs (6-month rank vs eligible SMEs), seasoned, elig; `migrant` = the
    same breakout in a stock now on the main board (lane M), `elig_migrant` its eligibility."""
    c, tv, vol = w["close"], w["turnover"], w["volume"]
    sme = (w["is_sme"] == True)                                      # noqa: E712
    cf = c.ffill(limit=5)
    n_hist = c.notna().cumsum()
    pre_panel = (c.notna().idxmax() <= c.index[0]).to_numpy()        # listed before 2020
    seasoned = (n_hist >= SEASONED) | pd.DataFrame(np.broadcast_to(pre_panel, c.shape),
                                                   index=c.index, columns=c.columns)
    traded = c.notna().rolling(126, min_periods=60).mean()
    tv60 = tv.rolling(60, min_periods=20).median()
    raw = w["close_raw"].reindex(index=c.index, columns=c.columns)
    sound = (c.notna() & (n_hist >= BUY_MIN_HISTORY) & (traded >= BUY_TRADED)
             & (tv60 >= BUY_FLOOR) & (raw >= 5))
    elig = sme & sound
    moved = sme.cummax() & ~sme & c.notna()                          # trading, no longer on the SME board
    elig_migrant = moved & (moved.cumsum() <= MIGRANT_DAYS) & sound
    pivot = cf.shift(1).rolling(HIGH_LOOKBACK, min_periods=60).max()
    vratio = vol / vol.rolling(50, min_periods=20).median()
    fires = seasoned & (cf > pivot) & (vratio >= BREAKOUT_VOL)
    breakout, migrant = elig & fires, elig_migrant & fires
    rs = (cf / cf.shift(126) - 1).where(elig).rank(axis=1, pct=True) * 100
    ma50 = cf.rolling(50, min_periods=30).mean()
    hi120 = cf.shift(1).rolling(120, min_periods=60).max()
    lo120 = cf.shift(1).rolling(120, min_periods=60).min()
    base_w = hi120 / lo120 - 1
    ret1m = cf / cf.shift(21) - 1
    ext50 = cf / ma50 - 1
    vol63 = cf.pct_change(fill_method=None).rolling(63, min_periods=30).std() * np.sqrt(252.0)
    is_t2t = w.get("is_t2t")
    if is_t2t is None:
        is_t2t = pd.DataFrame(False, index=c.index, columns=c.columns)
    else:
        is_t2t = is_t2t.reindex(index=c.index, columns=c.columns).fillna(False).astype(bool)
    return {"breakout": breakout, "migrant": migrant, "elig_migrant": elig_migrant, "pivot": pivot, "vratio": vratio, "tv60": tv60, "rs": rs,
            "seasoned": seasoned, "elig": elig, "cf": cf, "raw": raw,
            "base_w": base_w, "ret1m": ret1m, "ext50": ext50, "vol63": vol63, "is_t2t": is_t2t}


def buy_frame(w: dict, clk: pd.Series | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(on the buy list, RS) on every session: a breakout on a qualifying-clock day within the
    last FRESH sessions, while the clock still qualifies and the close is no more than SLIP_MAX
    below that breakout's pivot. Feeds the SME side of the signal ledger."""
    f = buy_features(w)
    clk = bull_clock() if clk is None else clk
    good = clk.reindex(f["breakout"].index).ffill().isin(BUY_CLOCK).to_numpy()[:, None]
    fired = (f["breakout"] | f["migrant"]) & good
    piv_bo = f["pivot"].where(fired).ffill(limit=FRESH)          # pivot of the latest breakout
    on = ((fired.astype(int).rolling(FRESH + 1, min_periods=1).max() > 0) & good
          & (f["cf"] >= (1 - SLIP_MAX) * piv_bo))
    return on, f["rs"]


def _buy_note() -> str:
    import json
    p = HERE / "ui_data" / "sme_bull_lab.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8")).get("note") or ""
    return "run sme_bull_lab.py for the evidence"


def _num(x, nd=2):
    return round(float(x), nd) if x is not None and np.isfinite(x) else None


def score_breakouts(rows: list[dict]) -> list[dict]:
    """Attach offline Screener annual fundamentals and V2 SME Quality Score (0-100) to breakout rows."""
    if not rows:
        return rows
    from nextbull_lab import fund_features
    from quality_score import score_sme
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["breakout_date"])
    try:
        F = fund_features(df[["symbol", "close", "date"]].copy())
        for col in ("has_fund", "np", "de", "prom"):
            if col in F.columns:
                df[col] = F[col].to_numpy()
    except Exception:
        pass
    scores = score_sme(df)
    for idx, r in enumerate(rows):
        sc = float(scores.iat[idx])
        r["score"] = sc
        r["quality_score"] = sc
        prom = df["prom"].iat[idx] if "prom" in df.columns else np.nan
        r["prom"] = _num(prom, 1) if pd.notna(prom) else None
    return rows


def promoters(symbols: list[str], day) -> dict[str, float]:
    """{symbol: promoter holding in % public on `day`}, for the companies on file. No network."""
    if not symbols:
        return {}
    try:
        from nextbull_lab import fund_features
        F = fund_features(pd.DataFrame({"symbol": symbols, "close": 100.0, "date": pd.Timestamp(day)}))
        return {s: float(p) for s, p in zip(F["symbol"], F["prom"]) if pd.notna(p)} if "prom" in F else {}
    except Exception:                                 # listed without the figure, never lost
        return {}


def buys(w: dict, i: int, clock_now: str, clk: pd.Series, max_names: int = 15,
         ladder: dict | None = None) -> dict:
    """Breakouts of the last FRESH sessions (BUY when the clock qualifies and promoter >= 50%
    if on file) and seasoned names basing within 10% below their pivot, as of session i. Ranked
    by V2 SME Quality Score (0-100). low_promoter rows are marked and always listed, never a BUY."""
    from market_ladder import slim, stage_for
    from must_buy import add_size, small_facts
    size = stage_for("sme", ladder)
    rung = (ladder or {}).get("state")
    f = buy_features(w)
    try:
        facts = small_facts(w)
    except Exception as e:                            # the list never depends on it; no must buys then
        facts = None
        print(f"  company sizes skipped: {type(e).__name__}: {e}")
    dates = f["breakout"].index
    good = clk.reindex(dates).ffill().isin(BUY_CLOCK)
    lo = max(0, i - FRESH)
    bo_full = f["breakout"] | f["migrant"]
    bo = bo_full.iloc[lo:i + 1]
    cf, raw, piv = f["cf"], f["raw"], f["pivot"]
    rows = []
    for sym in bo.columns[bo.any().to_numpy()]:
        k = lo + int(np.flatnonzero(bo[sym].to_numpy())[-1])         # latest breakout
        fac = raw[sym].iat[k] / cf[sym].iat[k]
        ok_clock = bool(good.iat[k]) and clock_now in BUY_CLOCK
        vs = cf[sym].iat[i] / piv[sym].iat[k] - 1
        failed = bool(vs < -SLIP_MAX)
        prior_bo = int(bo_full[sym].iloc[max(0, k - 60):k].sum())
        bw = float(f["base_w"][sym].iat[k]) if np.isfinite(f["base_w"][sym].iat[k]) else np.nan
        r1m = float(f["ret1m"][sym].iat[k]) if np.isfinite(f["ret1m"][sym].iat[k]) else np.nan
        e50 = float(f["ext50"][sym].iat[k]) if np.isfinite(f["ext50"][sym].iat[k]) else np.nan
        v63 = float(f["vol63"][sym].iat[k]) if np.isfinite(f["vol63"][sym].iat[k]) else np.nan
        tv_cr = _num(f["tv60"][sym].iat[i] / 1e7)
        t2t = bool(f["is_t2t"][sym].iat[i])
        moved = bool(f["migrant"][sym].iat[k])
        warnings = []
        if prior_bo > 0:
            warnings.append(f"repeat {prior_bo}x (60d)")
        if tv_cr is not None and tv_cr < 0.25:
            warnings.append("thin < ₹25L")
        if t2t:
            warnings.append("T2T (-ST)")
        if (np.isfinite(r1m) and r1m >= 0.25) or (np.isfinite(e50) and e50 >= 0.25):
            warnings.append("extended >25%")
        rows.append({"symbol": sym, "_ok_clock": ok_clock, "_failed": failed, "_vs": vs,
                     "breakout_date": str(dates[k].date()), "sessions_ago": int(i - k),
                     "pivot": _num(piv[sym].iat[k] * fac), "close": _num(raw[sym].iat[i]),
                     "vs_pivot": _num(vs, 4),
                     "vratio": _num(f["vratio"][sym].iat[k], 1),
                     "turnover_cr": tv_cr,
                     "rs_sme": _num(f["rs"][sym].iat[i], 1),
                     "base_w": _num(bw, 3), "ret1m": _num(r1m, 3), "ext50": _num(e50, 3), "vol63": _num(v63, 3),
                     "lane": "M" if moved else "S",
                     "repeat_60d": prior_bo, "t2t": t2t, "warnings": warnings})
        add_size(rows[-1], facts, sym, dates[i], rung, False)
    score_breakouts(rows)
    for r in rows:
        ok_clock, failed, vs = r.pop("_ok_clock"), r.pop("_failed"), r.pop("_vs")
        prom = r.get("prom")
        low_prom = prom is not None and prom < PROM_MIN
        ok = ok_clock and not low_prom
        why = (f"closed {-vs:.0%} back below the pivot — beyond {SLIP_MAX:.0%} the rule is untested "
               f"(never seen 2020-24; the 3 cases in 2025 lost ~73% in a year)" if failed
               else (f"promoters hold {prom:.0f}%, under {PROM_MIN:.0f}%" if low_prom and ok_clock
                     else None if ok else f"bull clock {clock_now} — the rule is tested only in "
                                          f"{' / '.join(x.lower() for x in BUY_CLOCK)}"))
        r["status"] = "FAILED" if failed else "BREAKOUT" if not ok else "SECOND" if r["lane"] == "M" else "BUY"
        r["why_not"], r["low_promoter"] = why, low_prom
        if size and r["status"] == "BUY":
            r.update(size)
    order = {"BUY": 0, "SECOND": 1, "BREAKOUT": 2, "FAILED": 3}
    rows.sort(key=lambda r: (order[r["status"]], -(r.get("score") or 0), r["sessions_ago"]))
    seen = {r["symbol"] for r in rows}
    p_i, c_i = piv.iloc[i], cf.iloc[i]
    m_i = f["elig_migrant"].iloc[i]
    near = (f["elig"].iloc[i] | m_i) & f["seasoned"].iloc[i] & (c_i >= NEAR_PIVOT * p_i) & (c_i <= p_i)
    basing = []
    for sym in near[near].index:
        if sym in seen:
            continue
        fac = raw[sym].iat[i] / c_i[sym]
        basing.append({"symbol": sym, "status": "BASING", "lane": "M" if m_i[sym] else "S", "pivot": _num(p_i[sym] * fac),
                       "close": _num(raw[sym].iat[i]), "to_pivot": _num(p_i[sym] / c_i[sym] - 1, 4),
                       "turnover_cr": _num(f["tv60"][sym].iat[i] / 1e7),
                       "rs_sme": _num(f["rs"][sym].iat[i], 1)})
        # a breakout within 60 sessions of the last one is a repeat, not a new must buy
        recent = bool((f["breakout"][sym].to_numpy() & good.to_numpy())[max(0, i - 59):i + 1].any())
        add_size(basing[-1], facts, sym, dates[i], rung,
                 not m_i[sym] and not recent and clock_now in BUY_CLOCK)
    prom = promoters([r["symbol"] for r in basing], dates[i])
    for r in basing:
        r["prom"] = _num(prom.get(r["symbol"], np.nan), 1)
        r["low_promoter"] = r["prom"] is not None and r["prom"] < PROM_MIN
        r["must_ready"] = r["must_ready"] and not r["low_promoter"]
    basing.sort(key=lambda r: (r["to_pivot"], -(r["rs_sme"] or 0)))
    return {"clock": clock_now, "clock_ok": clock_now in BUY_CLOCK, "fresh": FRESH,
            "ladder": slim(ladder),
            "signals": rows[:max_names] + [r for r in rows[max_names:] if r["low_promoter"]],
            "basing": basing[:max_names] + [b for b in basing[max_names:] if b["must_ready"] or b["low_promoter"]],
            "lanes": {"S": "on the SME board",
                      "M": f"moved to the main board within {MIGRANT_DAYS} sessions: second list, for free slots only"},
            "rule": f"SME board · listed > 1 year · close above the prior 1-year closing high on >= "
                    f"{BREAKOUT_VOL}x volume · promoter >= {PROM_MIN:.0f}% (when on file) · bull clock "
                    f"{' / '.join(BUY_CLOCK).lower()} · liquidity >= Rs {BUY_FLOOR / 1e5:.0f} lakh/day · "
                    f"ranked by V2 Quality Score (0-100)",
            "note": _buy_note()}


def run(as_of=None, max_names: int = MAX_NAMES) -> dict:
    from sme_data import load
    w = load()
    c, tv, sme = w["close"], w["turnover"], (w["is_sme"] == True)   # noqa: E712
    if as_of is not None:
        keep = c.index <= pd.Timestamp(as_of)
        c, tv, sme = c[keep], tv[keep], sme[keep]
    if len(c) < 130:
        return {"as_of": None, "names": [], "eligible": 0, "note": LAB_NOTE}
    i = len(c) - 1
    n_hist = c.notna().sum()
    traded = c.iloc[-126:].notna().sum() / 126
    tv60 = tv.iloc[-60:].median()
    today = c.iloc[i]
    elig = (sme.iloc[i] & today.notna() & (n_hist >= MIN_HISTORY) & (traded >= TRADED_FRACTION)
            & (tv60 >= MIN_TURNOVER) & (w["close_raw"].reindex(c.index).iloc[i] >= 5))
    ret6 = (today / c.iloc[i - 126] - 1).where(elig)
    rs = ret6.rank(pct=True) * 100
    accel = tv.iloc[-20:].median() / tv.iloc[-140:-20].median()
    hi252 = c.iloc[-252:].max()
    ma50 = c.iloc[-50:].mean()
    pick = rs[rs >= RS_MIN].sort_values(ascending=False).head(max_names)
    names = []
    for sym in pick.index:
        names.append({
            "symbol": sym, "rs_sme": round(float(rs[sym]), 1), "ret6m": round(float(ret6[sym]), 4),
            "close": round(float(w["close_raw"].reindex(c.index).iloc[i][sym]), 2),
            "turnover_cr": round(float(tv60[sym]) / 1e7, 2),
            "turnover_accel": round(float(accel[sym]), 2) if np.isfinite(accel[sym]) else None,
            "off_high": round(float(today[sym] / hi252[sym] - 1), 4),
            "above_ma50": bool(today[sym] > ma50[sym]),
        })
    try:
        clk = bull_clock()
        clock_now = str(clk.reindex(c.index).ffill().iloc[i])
        wb = {k: (v.loc[v.index <= c.index[i]] if isinstance(v, pd.DataFrame) else v) for k, v in w.items()}
        try:                                          # position size for today's market rung
            from market_ladder import today as ladder_today
            lad = ladder_today(c.index[i])
        except Exception as e:                        # the buy list never depends on it
            lad = None
            print(f"  market ladder skipped: {type(e).__name__}: {e}")
        buy = buys(wb, i, clock_now, clk, ladder=lad)
    except Exception as e:                            # the momentum list never depends on it
        buy = {"error": f"{type(e).__name__}: {e}", "signals": [], "basing": []}
    return {"as_of": str(c.index[i].date()), "names": names, "eligible": int(elig.sum()), "buy": buy,
            "rule": f"SME board · RS rank vs SME peers >= {RS_MIN:.0f} (6-month return) · "
                    f"median traded value >= Rs {MIN_TURNOVER / 1e7:.1f} cr · >= {MIN_HISTORY} sessions",
            "note": LAB_NOTE}


if __name__ == "__main__":
    out = run()
    print(out["as_of"], out["eligible"], "eligible SME stocks")
    b = out["buy"]
    print(f"BUY rule · clock {b.get('clock')} · {len(b['signals'])} breakouts, {len(b['basing'])} basing")
    for r in b["signals"]:
        print(f"  {r['status']:8s} {r['symbol']:12s} broke out {r['breakout_date']} ({r['sessions_ago']}d)"
              f"  pivot ₹{r['pivot']}  close ₹{r['close']}  vol {r['vratio']}x  liq ₹{r['turnover_cr']}cr")
    for r in b["basing"][:8]:
        print(f"  BASING   {r['symbol']:12s} pivot ₹{r['pivot']}  close ₹{r['close']}  to pivot {r['to_pivot']:+.0%}")
    for n in out["names"]:
        print(f"  {n['symbol']:12s} RS {n['rs_sme']:5.1f}  6m {n['ret6m']:+.0%}  ₹{n['close']}  "
              f"liq ₹{n['turnover_cr']}cr  accel {n['turnover_accel']}  off high {n['off_high']:+.0%}")
