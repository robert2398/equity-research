"""Next-bull-run watch: bull-run clock + BAGGER SIGNAL + warming watchlist.

Rebuilt 2026-10-31 from bagger_lab.py, a point-in-time test on the full adjusted
market 2015-2024 (incl. delisted). What the lab showed:

  * The old screen (deep decline, >= 10 months off high, tight 26w base, <= Rs 200)
    had NO edge once prices were split-adjusted (lift 0.0 / 1.04 on >= 10x), and on
    raw prices 4 of its 6 names were split artifacts. Tight bases and long time
    off the high were ANTI-predictive.
  * What lifted 5x/10x hit rates in BOTH halves (2015-19 / 2020-24) and in every
    year 2016-24: low price, full-market 6-month RS rank >= 90, turnover
    accelerating (20d median >= 1.5x the prior 120d), and the market clock —
    signals taken within 6 months of a breadth washout did ~2x better again.
  * Tight stops destroy bagger returns; a 50% trailing stop from the peak close
    kept nearly all of the realised >= 5x outcomes.

Outputs (all watch/research — no orders):
  regime   WASHOUT / EARLY BULL / BROAD BULL / NEUTRAL from % of stocks > 200-DMA
           (washout = < 35% at some point in 6 months; early bull = +10pp off that low)
  signals  BAGGER SIGNAL: close <= 200 · RS126 >= 90 · turnover accel >= 1.5x
           (tier A: RS126 >= 95); days_on = consecutive sessions it has held.
           Tested: fresh (day-1) signals did NOT beat ones that had held 10-20
           sessions, so there is time to research before buying.
  warming  one notch below: RS126 >= 75 · accel >= 1.2x · above 50-DMA
  ladder   market_ladder.py: the rung the recovery has reached (washout / attempt / prove it /
           confirmed) and the position size for it. Grade A+ / A signals carry stage and size;
           the ladder never changes a grade. Top-ups of earlier signals are in the signal ledger.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

LAB_JSON = HERE / "ui_data" / "bagger_lab.json"

ROW_COLS = ["symbol", "close", "price", "mcap_cr", "rs126", "rs252", "turnover_cr", "turnover_accel",
            "thrust_count_63d", "deliv_ratio", "dd3y", "near52", "off_low52", "ret6m",
            "above50", "above200", "hi52_break_20d", "tight10", "ret1m",
            "vol63", "r2_63", "ext20", "ext50", "uc_signal"]

PHASE_NOTE = {
    "WASHOUT": "market sold out (< 35% of stocks above 200-DMA within 6 months), not yet "
               "turning — signals here sit in the lab's best-odds regime but can stay early",
    "EARLY BULL": "breadth washed out within 6 months and now recovering — the window "
                  "where past bagger signals did best (2020-24: 13% reached 5x within 2y)",
    "BROAD BULL": "most stocks already above 200-DMA — signals still lift odds but the "
                  "easy multibagger window is usually behind; size down",
    "NEUTRAL": "no washout in the last 6 months — signals carry the base lift only; "
               "in 2015-19 such signals lost money on average",
}


def _score(df: pd.DataFrame, graded: pd.DataFrame | None = None) -> pd.Series:
    """V2 Quality Score (0-100): smooth low-vol trend + tight non-extended entry + valuation/quality
    + size hygiene (quality_score.py). Replaces the old RS/accel score which had negative Rank IC."""
    from quality_score import score_nextbull
    merged = df.copy()
    if graded is not None:
        g = graded.reindex(df.index)
        for col in g.columns:
            if col not in merged.columns:
                merged[col] = g[col]
    return score_nextbull(merged)


def _graded(df: pd.DataFrame, when, phase: str, group: pd.DataFrame | None = None) -> pd.DataFrame:
    """Fundamentals known today + the Next Bull lab's grade (nextbull_lab.grade): A+ / A / B / X,
    and the leader score (leader_score.py) from `group` = today's industry strength.
    Screener pages are fetched only for listed names that are due (screener_fund.due; ~3 s each,
    cached as JSON). A page that fails never blocks the screen."""
    from nextbull_lab import fund_features, grade
    from screener_fund import refresh
    refresh(df["symbol"], label="next bull fundamentals")
    X = df.assign(date=pd.Timestamp(when)).reset_index(names="key")
    F = fund_features(X).set_index("key")
    G = grade(F, phase)
    keep = ["has_fund", "fy", "sales_g", "sales_cagr3", "np", "opm", "roce", "de", "prom", "prom_chg",
            "inst", "pe", "ps", "pb", "cfo3_neg"]
    out = pd.concat([F[[k for k in keep if k in F]], G], axis=1)
    from leader_score import leader_note, leader_parts, score_leader
    if group is not None:
        out = out.join(group)
    parts = leader_parts(out)
    out["leader_score"] = score_leader(out)
    out["leader_value"], out["leader_group"], out["leader_growth"] = (
        parts[k].round(1) for k in ("value", "group", "growth"))
    out["leader_note"] = [leader_note(r) for r in out.to_dict("records")]
    return out


def _warnings(r: dict) -> list[str]:
    w = []
    if r.get("uc_signal"):
        w.append("upper-circuit locked")
    if r.get("above50") is False:
        w.append("below 50-DMA")
    if r.get("above200") is False:
        w.append("below 200-DMA")
    if r.get("ext50") is not None and r["ext50"] >= 0.25:
        w.append(f"+{r['ext50']*100:.0f}% above 50-DMA")
    if r.get("near52") is not None and r["near52"] < 0.85:
        w.append(f"{(r['near52'] - 1)*100:.0f}% off 52w high")
    return w


def _rows(df: pd.DataFrame, days_on: pd.Series | None = None, graded: pd.DataFrame | None = None) -> list[dict]:
    cols = [c for c in ROW_COLS if c in df.columns]
    out = df[cols].copy()
    out["score"] = _score(df, graded)
    out["quality_score"] = out["score"]
    out["tier"] = np.where(df["rs126"] >= 95, "A", "B")
    # market-cap layer: signal + mcap <= Rs 1,000 cr lifted 10x hits in both lab halves
    from bagger_lab import SMALL_CAP
    out["small"] = (df["mcap_cr"] <= SMALL_CAP).to_numpy()
    if days_on is not None:
        out["days_on"] = days_on.reindex(out.index).fillna(1).astype(int)
    if graded is not None:
        g = graded.reindex(out.index)
        out = pd.concat([out, g.drop(columns=["vetoes", "boosters"])], axis=1)
        out["vetoes"], out["boosters"] = g["vetoes"], g["boosters"]
        out["_g"] = out["grade"].map({"A+": 0, "A": 1, "B": 2, "X": 3}).fillna(4)
        out = out.sort_values(["_g", "leader_score"], ascending=[True, False]).drop(columns="_g")
    else:
        out = out.sort_values("score", ascending=False)
    recs = json.loads(out.round(3).to_json(orient="records"))
    for r in recs:
        r["warnings"] = _warnings(r)
    return recs


def _backtest_summary() -> dict | None:
    if not LAB_JSON.exists():
        return None
    lab = json.loads(LAB_JSON.read_text(encoding="utf-8"))
    age = lab.get("signal_age") or {}
    pick = ("universe (base rate)", "BAGGER SIGNAL", "BAGGER SIGNAL + RS>=95",
            "BAGGER SIGNAL in washout/early bull", "warming (watch)", "current screen (adjusted)")
    rules = {h: {r: tab[r] for r in pick if r in tab} for h, tab in lab.get("rules", {}).items()}
    # size layer, measured on the stocks whose market cap is known (bagger_lab.mcap_layer)
    for h, e in (lab.get("mcap_layer") or {}).items():
        for r, s in e["rules"].items():
            if r.startswith("BAGGER SIGNAL + mcap"):
                rules.setdefault(h, {})[r.replace("BAGGER SIGNAL", "signal") + " ¹"] = s
    exits = {}
    for h, e in (lab.get("exits_gated") or {}).items():
        if e.get("trades"):
            exits[h] = {"trades": e["trades"],
                        **{k: e[k] for k in ("hold 2 years", "trail 50% from peak close",
                                             "close below 200-DMA") if k in e}}
    return {"generated_utc": lab.get("generated_utc"), "rules": rules, "signal_age": age,
            "exits_gated": exits, "frozen_rule": lab.get("frozen_rule")}


def _grading_summary() -> dict | None:
    """The grade rules and their lab evidence (nextbull_lab.py) for the UI."""
    p = HERE / "ui_data" / "nextbull_lab.json"
    if not p.exists():
        return None
    from nextbull_lab import BOOSTERS, GRADE_NOTE, HARD_VETOES, SOFT_VETOES
    lab = json.loads(p.read_text(encoding="utf-8"))
    ref = lab.get("refined", {})
    names = {"A+": "grade A+ only", "A": "grade A (not A+)", "B": "grade B (no veto, clock not ready)",
             "X": "grade X (hard veto)", "all": "BAGGER SIGNAL (all)"}
    ev = {k: (ref.get(v) or {}).get("all") for k, v in names.items()}
    ev_halves = {k: {h: (ref.get(v) or {}).get(h) for h in ("2016-19", "2020-24")} for k, v in names.items()}
    return {"notes": GRADE_NOTE, "hard_vetoes": list(HARD_VETOES), "soft_vetoes": list(SOFT_VETOES),
            "boosters": list(BOOSTERS), "evidence": ev, "evidence_halves": ev_halves}


def _decide(r: dict, size: dict | None) -> None:
    """action = BUY / WAIT / SKIP and a plain reason, in place. BUY = grade A+ or A with a leader
    score of LEADER_MIN or more, sized by the market ladder. Grade X (a hard veto) is always a skip."""
    from leader_score import LEADER_MIN
    ls, uc, g = r.get("leader_score"), bool(r.get("uc_signal")), r.get("grade")
    leader = ls is None or ls >= LEADER_MIN
    if uc:
        action, why = "WAIT", "locked at the upper circuit today: it cannot be bought at this price"
    elif g in ("A+", "A") and leader:
        action, why = "BUY", f"grade {g} and leader score {ls:.0f}" if ls is not None else f"grade {g}"
        if size:
            r.update(size)
    elif g in ("A+", "A"):
        action, why = "SKIP", f"leader score {int(ls)} is under {LEADER_MIN:.0f}"
    elif g == "X":
        action, why = "SKIP", "; ".join(r.get("vetoes") or []) or "hard veto"
    elif g == "B":
        action, why = "WAIT", "the scan's market filter is off: no washout in the last six months"
    else:
        action, why = "WAIT", "not graded"
    r["action"], r["action_why"] = action, why


def _mark(rows: list[dict], clock_ok: bool) -> list[dict]:
    """skip_why = what keeps each stock from being a buy, or None; fund_only = that is only the company's own
    figures (a fundamentals veto, or a leader score under LEADER_MIN: 60 of its 100 points are sales), so the
    stock stays in its table with the reason. Unmarked rows first."""
    from leader_score import LEADER_MIN
    from nextbull_lab import CROWDED
    for r in rows:
        why = list(r.get("vetoes") or []) if r.get("grade") == "X" else []
        if r.get("leader_score") is not None and r["leader_score"] < LEADER_MIN:
            why.append(f"leader score {int(r['leader_score'])} is under {LEADER_MIN:.0f}")
        r["skip_why"] = why or None
        r["fund_only"] = bool(why and clock_ok and CROWDED not in why)
    return sorted(rows, key=lambda r: bool(r["skip_why"]))


def _cap(rows: list[dict], n: int) -> list[dict]:
    """The first n rows, and every later one that fails only on fundamentals: marked, never dropped."""
    return rows[:n] + [r for r in rows[n:] if r["fund_only"]]


def _group_table(feats: pd.DataFrame, group: pd.DataFrame | None, top: int = 58) -> list[dict]:
    """Broad industries by average 6-month RS rank of their eligible stocks (>= 5 of them)."""
    if group is None or group["broad_industry"].isna().all():
        return []
    d = pd.DataFrame({"name": group["broad_industry"], "sector": group["sector"],
                      "rs": feats["rs126"], "ret3m": feats["ret3m"], "above200": feats["above200"]})
    g = d.dropna(subset=["name"]).groupby("name")
    t = pd.DataFrame({"sector": g["sector"].first(), "n": g.size(), "rs": g["rs"].mean().round(1),
                      "ret3m": g["ret3m"].median().round(4),
                      "above200": g["above200"].mean().round(3),
                      "leaders": g["rs"].agg(lambda s: int((s >= 90).sum()))})
    t = t[t["n"] >= 5].sort_values("rs", ascending=False).head(top)
    return json.loads(t.reset_index().to_json(orient="records"))


def _above_cap(feats: pd.DataFrame) -> pd.Series:
    """The same signal above the Rs 200 price line (watchlist only, see leaders_note)."""
    from bagger_lab import SIG_ACCEL, SIG_PRICE, SIG_RS
    return ((feats["price"] > SIG_PRICE) & (feats["rs126"] >= SIG_RS)
            & (feats["turnover_accel"] >= SIG_ACCEL))


LEADERS_NOTE = ("The same signal as the table above, at a share price above ₹200. A watchlist, not buys: "
                "cheaper shares became 10x winners about twice as often, and in a 20-stock test these took "
                "the slots of cheaper winners. One that meets every must-buy rule on the day it fires gets "
                "its own group on the Must Buy page. Stocks that fail only a fundamentals check come last, "
                "with the reason.")


def run(max_names: int = 40) -> dict:
    from bagger_data import load
    from bagger_lab import Panel, bagger_signal, warming

    panel = Panel(load())
    i = len(panel.dates) - 1
    feats = panel.features_at(i)
    sig = bagger_signal(feats)

    # signal age: consecutive sessions the signal has held (vectorised daily signal)
    held = panel.signal_age().iloc[i].reindex(feats.index[sig])

    regime = panel.regime_at(i)
    regime["note"] = PHASE_NOTE[regime["phase"]]
    hist = panel.breadth200.iloc[-260:]
    regime["history"] = {"dates": [d.strftime("%Y-%m-%d") for d in hist.index[::5]],
                         "breadth200": [round(float(v), 3) for v in hist.iloc[::5]]}

    ladder = None
    try:                                              # market ladder: position size by rung, written
        import market_ladder                          # before the ledger so its view sees today's
        lcfg = market_ladder.config()
        ladder = market_ladder.summary(
            market_ladder.frame(panel.breadth200, lcfg, panel.breadth_stocks), lcfg)
        market_ladder.write(ladder)
    except Exception as e:
        print(f"market ladder skipped: {type(e).__name__}: {e}")
    try:                                              # bull-start tracker page and the Today alert
        import bull_start
        bull_start.write(panel)
    except Exception as e:
        print(f"bull-start tracker skipped: {type(e).__name__}: {e}")

    from leader_score import group_strength, refresh_labels
    above = _above_cap(feats)
    graded, group = None, None
    try:                                              # Next Bull lab grade (nextbull_lab.py)
        group = group_strength(feats)
        listed = feats[sig | warming(feats) | above]
        graded = _graded(listed, panel.dates[i], regime["phase"], group)
        if refresh_labels():                          # pages fetched just now carry new labels
            group = group_strength(feats)
            graded = _graded(listed, panel.dates[i], regime["phase"], group)
    except Exception as e:
        print(f"next-bull grade skipped: {type(e).__name__}: {e}")

    try:                                              # episode ledger (signal_ledger.py), after the
        from signal_ledger import write_market        # refresh above so it grades on fresh fundamentals
        write_market(panel, i)
    except Exception as e:
        print(f"signal ledger skipped: {type(e).__name__}: {e}")
    try:                                              # the same signal above Rs 200, for the Must Buy page
        from signal_ledger import write_above
        write_above(panel, i)
    except Exception as e:
        print(f"signals above Rs 200 skipped: {type(e).__name__}: {e}")
    from nextbull_lab import GOOD_CLOCK
    clock_ok = regime["phase"] in GOOD_CLOCK
    signals = _cap(_mark(_rows(feats[sig], held, graded), clock_ok), max_names)
    warm = _cap(_mark(_rows(feats[warming(feats)], None, graded), clock_ok), max_names)
    size = market_ladder.stage_for("main", ladder) if ladder is not None else None
    for r in signals:                                 # what to do, and how much, for every signal
        _decide(r, size)
    order = {"BUY": 0, "WAIT": 1, "SKIP": 2}
    signals.sort(key=lambda r: order[r["action"]])    # stable: grade, then leader score inside
    from leader_score import LEADER_MIN
    leaders = _cap([r for r in _mark(_rows(feats[above], None, graded), clock_ok) if r["fund_only"]
                    or r.get("grade") in ("A+", "A") and (r.get("leader_score") or 0) >= LEADER_MIN], 25)
    groups = _group_table(feats, group)

    # research-dossier facts for every listed name (no LLM; research_dossier.py)
    from research_dossier import facts
    key_of = {s: k for k, s in feats["symbol"].items()}
    for r in signals + warm:
        try:
            r["dossier"] = facts(panel, i, key_of[r["symbol"]], r)
        except Exception as e:                        # one bad name never blocks the screen
            r["dossier"] = None
            print(f"dossier facts skipped for {r['symbol']}: {type(e).__name__}: {e}")
    return {"as_of": str(panel.dates[i].date()),
            "source": f"adjusted full-market bhavcopy panel ({len(feats)} buyable stocks of "
                      f"{panel.close.shape[1]})",
            "generated_utc": datetime.now(timezone.utc).isoformat(),
            "regime": regime,
            "ladder": None if ladder is None else market_ladder.slim(ladder),
            "criteria": {"signal": "close <= ₹200 · 6-month RS rank >= 90 (full market) · "
                                   "20d median turnover >= 1.5x prior 120d · turnover >= ₹2cr · "
                                   "close >= ₹5 · no ETFs",
                         "tier_a": "RS rank >= 95",
                         "small": "market cap <= ₹1,000 cr (NSE shares outstanding x close)",
                         "warming": "close <= ₹200 · RS rank >= 75 · turnover accel >= 1.2x · "
                                    "above 50-DMA · not yet a signal",
                         "exit": "trail 50% from the peak close (tight stops cut realised "
                                 "5x outcomes roughly in half in the lab)"},
            "leader": {"min": LEADER_MIN,
                       "note": "40 points cheap on sales, 40 points strong sector and industry, "
                               "20 points three-year sales growth; missing data scores half"},
            "leaders": leaders, "leaders_total": int(above.sum()), "leaders_note": LEADERS_NOTE,
            "groups": groups,
            "signals": signals, "signals_total": int(sig.sum()),
            "warming": warm, "warming_total": int(warming(feats).sum()),
            "backtest": _backtest_summary(),
            "grading": _grading_summary(),
            # kept for older consumers of next_bull_watch.json
            "watch": signals}


if __name__ == "__main__":
    out = run()
    r = out["regime"]
    print(out["source"], "| as of", out["as_of"])
    print(f"regime {r['phase']}: breadth {r['breadth200']:.0%} (6m low {r['breadth_min6m']:.0%}, "
          f"+{r['recovery_pp']}pp)")
    print(f"{out['signals_total']} signals, {out['warming_total']} warming")
    for s in out["signals"][:20]:
        cap = f"Rs{s['mcap_cr']:,.0f}cr" if s.get("mcap_cr") is not None else "cap ?"
        print(f"  {s['tier']}{'S' if s['small'] else ' '} {s['symbol']:14s} Rs{s['close']:7.1f} "
              f"{cap:>11s} RS {s['rs126']:5.1f} "
              f"accel {s['turnover_accel']:4.1f}x Rs{s['turnover_cr']:.1f}cr "
              f"dd3y {s['dd3y']:+.0%} on {s['days_on']}d score {s['score']}")
