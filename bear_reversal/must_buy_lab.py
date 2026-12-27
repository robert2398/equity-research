"""Must-buy lab: does the must-buy label (must_buy.py) pick the better signals?

Every past signal the dashboard shows as a buy or on its second list is rebuilt with the live scan
functions (leader_lab.py), labelled by must_buy.label with what was known that day, and traded the
same way: next session's open, 50% trailing stop or 504 sessions, costs 1% main board / 3% SME.
Trades still open are marked to the last close. A second measure ignores the exit and the two-year limit:
from the buy to the highest close ever reached since.

Read it with care. The label was chosen after looking at these same signals: about fifty facts and
a few dozen rules were tried, so its record here flatters it. Company sizes before 2024 use the first
later NSE share count. Trades from 2025-26 have not had their two years.

Next Bull signals above Rs 200 that meet the same rule are scored apart (`above`): they have their own
group on the Must Buy page and are never queued. Next Bull signals that missed only the market level are scored in `early`.
Small SMEs were must buys until 27 Dec 2026 (must_buy.py says why not any more) and are scored in `small`.

    python bear_reversal/must_buy_lab.py    # reports/MUST_BUY_LAB.md + ui_data/must_buy_lab.json (~1 min)
"""
from __future__ import annotations

import json
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import must_buy as mb                                                       # noqa: E402
from leader_lab import COST, H, TRAIL, Prices, add_trades, books, ipo_events, next_bull_events, sme_events   # noqa: E402

OUT_JSON, OUT_MD = HERE / "ui_data" / "must_buy_lab.json", HERE / "reports" / "MUST_BUY_LAB.md"
SPANS = {"2016-21": (2016, 2021), "2022": (2022, 2022), "2023": (2023, 2023), "2024": (2024, 2024),
         "2016-24": (2016, 2024), "2025": (2025, 2025), "2026": (2026, 2026), "All": (2016, 2026)}
TOP_SPANS = {"All": (2016, 2026), "2016-24": (2016, 2024), "2025-26": (2025, 2026)}
MULTIPLES = (2, 3, 5, 10, 20)
SETUP = {"A": "SME IPO", "H": "SME IPO, hot listing", "R": "SME IPO, later base", "SME": "SME breakout"}


def signals(P, S, ipo, clk, px, rung: pd.Series) -> pd.DataFrame:
    """Every signal the dashboard would have shown, with its must-buy label and trade."""
    from leader_score import LEADER_MIN
    nb = next_bull_events(P, px)
    nb = nb[nb["grade"].isin(["A+", "A"]) & (nb["score"] >= LEADER_MIN)].assign(lane=lambda d: "NB " + d["grade"])
    i = ipo_events(ipo, clk, px)
    E = pd.concat([nb, sme_events(S, clk, px), i[i["in_clock"].astype(bool)]], ignore_index=True)
    facts = mb.small_facts(S)
    E["rung"] = rung.reindex(E["date"], method="ffill").to_numpy()
    small = E["board"] == "S"
    for k in ("size_cr", "traded_cr"):
        E[k] = [mb.fact(facts, k, d, s) if b else None for d, s, b in zip(E["date"], E["key"], small)]
        E[k] = E[k].astype(float)

    def ep(r):
        if r.lane.startswith("NB"):
            return {"board": "main", "first_grade": r.grade, "first_leader": r.score}
        base = {"size_cr": r.size_cr, "traded_cr": r.traded_cr}
        if r.lane in ("SME", "M"):
            return {**base, "board": "sme", "migrant": r.lane == "M"}
        return {**base, "board": "ipo", "ipo_board": "SME" if r.board == "S" else "MAIN", "ipo_tier": r.lane}

    lab = [mb.label(ep(r), r.rung) for r in E.itertuples()]
    E["must"], E["small"] = [x["must_buy"] for x in lab], [bool(x.get("must_small")) for x in lab]
    E["source"] = np.where(E["lane"].str.startswith("NB"), "Next Bull", "SME board")
    E = add_trades(E, px)
    E["j"] = [px.col[(b, k)] for b, k in zip(E["board"], E["key"])]
    E["trade"] = [marked(px, e.t, e.j, e.entry, COST[e.board]) for e in E.itertuples()]
    E[["top", "top_wait"]] = [to_top(px, e.t, e.j, e.entry) for e in E.itertuples()]
    E["top_wait"] = E["top_wait"].astype(int)
    E["y"] = E["date"].dt.year
    return E.sort_values("date").reset_index(drop=True)


def above_200(P, px: Prices, rung: pd.Series) -> pd.DataFrame:
    """The Next Bull signal at a price above Rs 200, grade A+ or A with a leader score of LEADER_MIN or more:
    `must` marks those that meet the must-buy rule. Not in signals(): the dashboard never queues them."""
    from leader_score import LEADER_MIN
    E = next_bull_events(P, px, cheap=False)
    cheap = P.signal_matrix().to_numpy()
    t, j = P.close.index.get_indexer(E["date"]), P.close.columns.get_indexer(E["key"])
    new = np.array([mb.fresh_above(cheap, a, b) for a, b in zip(t, j)], bool)
    E = E[new & E["grade"].isin(["A+", "A"]) & (E["score"] >= LEADER_MIN)].assign(price=lambda d: P.c_raw[t, j][d.index])
    E["rung"] = rung.reindex(E["date"], method="ffill").to_numpy()
    E["must"] = [not mb.check_leader(r.grade, r.score, r.rung) for r in E.itertuples()]
    E["lane"], E["size_cr"], E["y"] = "NB " + E["grade"], np.nan, E["date"].dt.year
    E = add_trades(E, px)
    E["j"] = [px.col[(b, k)] for b, k in zip(E["board"], E["key"])]
    E["trade"] = [marked(px, e.t, e.j, e.entry, COST["M"]) for e in E.itertuples()]
    E[["top", "top_wait"]] = [to_top(px, e.t, e.j, e.entry) for e in E.itertuples()]
    E["top_wait"] = E["top_wait"].astype(int)
    return E.sort_values("date").reset_index(drop=True)


def marked(px: Prices, t: int, j: int, entry: float, cost: float) -> float:
    """Return of the trade so far: at the stop, after 504 sessions, or at the last close."""
    x = px.close[t + 1:t + 1 + H, j]
    x = x[np.isfinite(x)] / entry
    if not len(x):
        return np.nan
    hit = np.flatnonzero(x <= (1 - TRAIL) * np.maximum.accumulate(np.maximum(x, 1.0)))
    return float(x[hit[0] if len(hit) else -1] * (1 - cost) - 1)


def to_top(px: Prices, t: int, j: int, entry: float) -> tuple[float, int]:
    """Highest close ever reached after the buy, as a multiple of it, and the sessions it took."""
    x = px.close[t + 1:, j]
    k = int(np.nanargmax(x))
    return float(x[k] / entry), k + 1


def tops(d: pd.DataFrame) -> dict:
    """How many signals reached each multiple at their absolute top."""
    if d.empty:
        return {"n": 0}
    five = d[d["top"] >= 5]
    return {"n": int(len(d)), "reached": {str(m): int((d["top"] >= m).sum()) for m in MULTIPLES},
            "median": round(float(d["top"].median()), 2), "under_1_2": int((d["top"] < 1.2).sum()),
            "years_to_5x_top": round(float(five["top_wait"].median()) / 252, 1) if len(five) else None}


def stats(d: pd.DataFrame) -> dict:
    if d.empty:
        return {"n": 0}
    r = lambda v: None if not np.isfinite(v) else round(float(v), 3)          # noqa: E731
    p = d["peak"]
    return {"n": int(len(d)), "n5": int((p >= 5).sum()), "x5": r((p >= 5).mean()), "x3": r((p >= 3).mean()),
            "x2": r((p >= 2).mean()), "one_year": r(d["r1y"].median()), "trade": r(d["trade"].mean()),
            "middle": r(d["trade"].median()), "lost30": r((d["trade"] < -.3).mean())}


def yardstick(d: pd.DataFrame, px: Prices) -> dict:
    """One group of 2016-24 in the live scorecard's terms (scorecard.py): the share that doubled, tripled and made 5x
    within two years, and the share that closed 30% under the buy within one."""
    d = d[d["y"].between(2016, 2024)]
    low = np.array([np.nanmin(px.close[e.t + 1:e.t + 253, e.j]) / e.entry for e in d.itertuples()])
    return {"n": int(len(d)), **{f"x{m}": round(float((d["peak"] >= m).mean()), 3) for m in (2, 3, 5)},
            "fell30": round(float((low <= .7).mean()), 3)}


def by_span(d: pd.DataFrame) -> dict:
    return {n: stats(d[d["y"].between(a, b)]) for n, (a, b) in SPANS.items()}


def shuffle(d: pd.DataFrame, flag, goal: float, rounds: int = 4000) -> dict:
    """Gap in the share reaching `goal` between flagged and other signals of the same year, and how
    often random flags inside each year do as well."""
    y, m, h = d["y"].to_numpy(), np.asarray(flag, bool), (d["peak"] >= goal).to_numpy(float)
    gs = [g for g in (np.flatnonzero(y == v) for v in np.unique(y)) if 0 < m[g].sum() < len(g)]
    if not gs:
        return {}
    rng, total = np.random.default_rng(0), sum(map(len, gs))

    def gap(k):
        return sum(len(g) * (h[g][k[g]].mean() - h[g][~k[g]].mean()) for g in gs) / total
    real, n = gap(m), 0
    for _ in range(rounds):
        k = m.copy()
        for g in gs:
            k[g] = rng.permutation(k[g])
        n += gap(k) >= real
    return {"gap": round(real, 3), "p": round((n + 1) / (rounds + 1), 4)}


def same_day_small(E: pd.DataFrame, S: dict, px: Prices, each: int = 15) -> dict:
    """Other small SMEs on the same days, with the same size and traded-value limits but no signal:
    what being small earned without the breakout. Every signal day weighs the same."""
    facts, sme = mb.small_facts(S), (S["is_sme"] == True)                       # noqa: E712
    ok = ((facts["size_cr"] <= mb.SIZE_MAX_CR) & (facts["traded_cr"] >= mb.TRADED_MIN_CR) & sme
          & S["close"].notna())
    M = E[E["small"]]
    fired = E.groupby("t")["key"].agg(set).to_dict()
    rng, rows = np.random.default_rng(0), []
    for n, e in enumerate(M.itertuples()):
        pool = [k for k in ok.columns[ok.loc[e.date].to_numpy()] if k not in fired[e.t]]
        rows += [{"board": "S", "key": k, "t": e.t, "date": e.date, "y": e.y, "signal": n}
                 for k in rng.permutation(pool)[:each]]
    R = add_trades(pd.DataFrame(rows), px)
    out = {}
    for name, (a, b) in SPANS.items():
        c, m = R[R["y"].between(a, b)], M[M["y"].between(a, b)]
        if len(c) and len(m):
            day = lambda goal: round(float((c["peak"] >= goal).groupby(c["signal"]).mean().mean()), 3)   # noqa: E731
            out[name] = {"signals": int(len(m)), "x5": round(float((m["peak"] >= 5).mean()), 3),
                         "x2": round(float((m["peak"] >= 2).mean()), 3), "other_x5": day(5), "other_x2": day(2)}
    return out


def late(E: pd.DataFrame, px: Prices) -> dict:
    """The must buys again, bought k sessions after the signal."""
    out, M = {}, E[E["must"]]
    for k in (0, 5, 10, 20, 40):
        x = M[["board", "key", "t"]].assign(t=M["t"] + k)
        x = x[x["t"] < px.T - 1]
        d = add_trades(x.assign(y=px.dates[x["t"]].year), px)
        out[str(k)] = {n: {"n": int(len(q)), "x5": round(float((q["peak"] >= 5).mean()), 3),
                           "x2": round(float((q["peak"] >= 2).mean()), 3)}
                       for n, q in (("2016-24", d[d["y"] <= 2024]), ("2025-26", d[d["y"] >= 2025]))}
    return out


def run() -> dict:
    warnings.filterwarnings("ignore")
    import market_ladder
    import sme_watch
    from bagger_data import load as load_main
    from bagger_lab import Panel
    from ipo_data import load as load_ipo
    from sme_data import load as load_sme
    W, S = load_main(), load_sme()
    P = Panel(W)
    market_ladder._B200 = P.breadth200                # one panel is enough for the clock too
    rung = market_ladder.frame(P.breadth200)["state"]
    px = Prices(W, S)
    E = signals(P, S, load_ipo(), sme_watch.bull_clock(), px, rung)
    A = above_200(P, px, rung)
    dear, near_nb = A[A["must"]], E[E["must"]]
    # early leaders at any price, as the page lists them (grade A+ or A already), against those the market had caught up with
    early, caught_up = (pd.concat([a, b]).sort_values("date").reset_index(drop=True) for a, b in (
        (d[(d["source"] == "Next Bull") & (d["score"] >= mb.LEADER_MIN) & d["rung"].isin(mb.EARLY_RUNGS)] for d in (E, A.assign(source="Next Bull"))),
        (near_nb, dear)))
    must, small, board, nb = E["must"], E["small"], E["source"] == "SME board", E["source"] == "Next Bull"
    sm = E[board & ~E["lane"].isin(["M", "B"]) & (E["traded_cr"] >= mb.TRADED_MIN_CR) & E["rung"].isin(mb.SME_RUNGS)]

    queue = {"NB A+": 2, "NB A": 3, "A": 1, "SME": 4, "B": 5}        # today's queue without the label
    live = E[E["lane"].isin(queue)]

    def pack(d, pri):
        return pd.DataFrame({"t": d["t"], "j": d["j"], "pri": pri, "score": d["score"].fillna(50),
                             "cost": d["board"].map(COST), "size": 1.0})
    p0 = live["lane"].map(queue).astype(float)
    B = books({"Queue without the label": pack(live, p0),
               "Must buys first, then the queue": pack(live, np.where(live["must"], 0, p0)),
               "Must buys and small SMEs first, then the queue (until 27 Dec 2026)": pd.concat([
                   pack(live, np.where(live["must"] | live["small"], 0, p0)), pack(E[small & ~E["lane"].isin(queue)], 0)], ignore_index=True),
               "Must buys only": pack(E[must], 0),
               "Must buys and those above ₹200 first, then the queue": pd.concat([
                   pack(live, np.where(live["must"], 0, p0)), pack(dear, 0)], ignore_index=True),
               "Must buys and those above ₹200 only": pd.concat([pack(E[must], 0), pack(dear, 0)], ignore_index=True)}, px)

    months = E[must & (E["y"] >= 2020)].groupby(E["date"].dt.to_period("M")).size().reindex(
        pd.period_range("2020-01", px.dates[-1], freq="M"), fill_value=0)
    last = pd.DataFrame(px.close).ffill().iloc[-1].to_numpy()

    def past(d):
        return [{"symbol": e.symbol, "date": str(e.date.date()),
                 "setup": e.lane.replace("NB", "Next Bull") if e.lane.startswith("NB") else SETUP[e.lane],
                 "size_cr": None if not np.isfinite(e.size_cr) else round(e.size_cr),
                 "best": round(float(e.peak), 2), "top": round(e.top, 2),
                 "top_date": str(px.dates[e.t + e.top_wait].date()), "trade": round(e.trade, 3),
                 "one_year": None if not np.isfinite(e.r1y) else round(float(e.r1y), 3),
                 "now": round(float(last[e.j] / e.entry - 1), 3)} for e in d.iloc[::-1].itertuples()]

    both = pd.concat([near_nb.assign(cheap=True), dear.assign(cheap=False)], ignore_index=True)
    above = {n: {"above": {**stats(a), "top5": tops(a).get("reached", {}).get("5", 0)},
                 "cheap": {**stats(c), "top5": tops(c).get("reached", {}).get("5", 0)}}
             for n, (lo, hi) in (("2016-24", (2016, 2024)), ("2025-26", (2025, 2026)))
             for a, c in ((dear[dear["y"].between(lo, hi)], near_nb[near_nb["y"].between(lo, hi)]),)}
    out = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "as_of": str(px.dates[-1].date()), "rule": mb.RULE,
        "score": {"Must buy": by_span(E[must]), "Other signals": by_span(E[~must])},
        "small": {"score": {"Small SME": by_span(E[small]), "Larger SME signals": by_span(sm[~sm["small"]])}, "past": past(E[small])},
        "to_top": {"spans": {n: {"Must buy": tops(E[must & E["y"].between(a, b)]),
                                 "Other signals": tops(E[~must & E["y"].between(a, b)])}
                             for n, (a, b) in TOP_SPANS.items()},
                   "years": {str(y): tops(g) for y, g in E[must].groupby("y")}},
        "luck": {"Small SME against larger SME signals": {f"{g}x": shuffle(sm, sm["small"], g) for g in (2, 3, 5)},
                 "Next Bull must buys against other Next Bull": {f"{g}x": shuffle(E[nb], must[nb], g) for g in (2, 3, 5)}},
        "size_cuts": {str(c): {"small": stats(sm[sm["size_cr"] <= c]), "large": stats(sm[sm["size_cr"] > c])}
                      for c in (75, 100, 150, 200, 250, 300)},
        "same_day_small": same_day_small(E, S, px), "late": late(E, px), "books": B,
        "frequency": {"per_month": round(float(months.mean()), 1), "months": int(len(months)),
                      "none": int((months == 0).sum()), "most": int(months.max()),
                      "by_year": {str(y): int(n) for y, n in months.groupby(months.index.year).sum().items()}},
        "above": {"spans": above, "luck": {
            "Against other good grades above ₹200": {f"{g}x": shuffle(A, A["must"], g) for g in (2, 3, 5)},
            "Cheaper Next Bull must buys against these": {f"{g}x": shuffle(both, both["cheap"], g) for g in (2, 3, 5)}},
            "past": [{**r, "price": round(float(p), 1)} for r, p in zip(past(dear), dear["price"].iloc[::-1])]},
        "early": {**{n: {"early": stats(early[early["y"].between(a, b)]), "confirmed": stats(caught_up[caught_up["y"].between(a, b)])}
                     for n, (a, b) in (("2016-24", (2016, 2024)), ("2025-26", (2025, 2026)))}, "past": past(early)},
        "yardstick": {"must": yardstick(E[must], px), "small": yardstick(E[small], px), "early": yardstick(early, px), "above": yardstick(dear, px)},
        "past": past(E[must])}
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=1), encoding="utf-8")
    write_md(out)
    return out


def write_md(o: dict) -> None:
    pc = lambda v, s=False: "–" if v is None else f"{v * 100:+.0f}%" if s else f"{v * 100:.0f}%"    # noqa: E731
    L = ["# Must-buy lab", "", f"Data to {o['as_of']}. Entry at the next open, 50% trailing stop or 504 sessions, "
         "costs 1% main board / 3% SME. Made by `must_buy_lab.py`.", "",
         f"- **Must buy:** {o['rule']['main']}.", f"- **Small SME, a must buy until 27 Dec 2026:** {o['rule']['small']}.", "",
         "The label was chosen on these same signals after trying about fifty facts, so its record is flattering. "
         "2025-26 trades have not had their two years.", ""]
    for title, block in (("Must buys against the other signals", o["score"]), ("Small SMEs, no must buys since 27 Dec 2026", o["small"]["score"])):
        L += [f"## {title}", "", "| Period | Group | Signals | Reached 5x | 3x | 2x | Middle 1-year return | Average trade | Lost over 30% |",
              "|---|---|---|---|---|---|---|---|---|"]
        for span in SPANS:
            for name, d in block.items():
                s = d[span]
                if s["n"]:
                    L.append(f"| {span} | {name} | {s['n']} | {pc(s['x5'])} ({s['n5']}) | {pc(s['x3'])} | {pc(s['x2'])} | "
                             f"{pc(s['one_year'], True)} | {pc(s['trade'], True)} | {pc(s['lost30'])} |")
        L.append("")
    L += ["## From buy to the absolute top", "", "Highest close ever reached since the buy, with no exit and no time limit.", "",
          "| Signals from | Group | Signals | " + " | ".join(f"{m}x+" for m in MULTIPLES) + " | Middle top | Years to top, 5x+ |",
          "|---|---|---|" + "---|" * (len(MULTIPLES) + 2)]
    for span, block in [*o["to_top"]["spans"].items(), *((y, {"Must buy": d}) for y, d in o["to_top"]["years"].items())]:
        for name, d in block.items():
            if d["n"]:
                L.append(f"| {span} | {name} | {d['n']} | " + " | ".join(f"{v} ({pc(v / d['n'])})" for v in d["reached"].values())
                         + f" | {d['median']:.1f}x | {d['years_to_5x_top'] or '–'} |")
    L += ["", "## Could it be luck?", "", "Gap to the other signals of the same years, and the chance that random labels do as well.", "",
          "| Comparison | 2x | 3x | 5x |", "|---|---|---|---|"]
    for n, d in o["luck"].items():
        L.append(f"| {n} | " + " | ".join(f"{d[k]['gap'] * 100:+.0f} points ({d[k]['p']:.3f})" for k in ("2x", "3x", "5x")) + " |")
    L += ["", "## Does the ₹150 crore line matter?", "", "SME-board signals trading ₹5 lakh a day or more.", "",
          "| Cut (₹ crore) | At or under it: reached 5x | Over it |", "|---|---|---|"]
    for c, d in o["size_cuts"].items():
        L.append(f"| {c} | {pc(d['small']['x5'])} of {d['small']['n']} | {pc(d['large']['x5'])} of {d['large']['n']} |")
    L += ["", "## Is it the signal, or just being small?", "",
          "Other SMEs on the same days with the same size and traded value but no signal.", "",
          "| Period | Small SMEs | Reached 5x | Others | Doubled | Others |", "|---|---|---|---|---|---|"]
    for n, d in o["same_day_small"].items():
        L.append(f"| {n} | {d['signals']} | {pc(d['x5'])} | {pc(d['other_x5'])} | {pc(d['x2'])} | {pc(d['other_x2'])} |")
    L += ["", "## Buying late", "", "| Sessions after the signal | 2016-24: reached 5x | 2x | 2025-26: reached 5x | 2x |", "|---|---|---|---|---|"]
    for k, d in o["late"].items():
        L.append(f"| {k} | " + " | ".join(f"{pc(d[p]['x5'])} | {pc(d[p]['x2'])}" for p in ("2016-24", "2025-26")) + " |")
    spans = list(next(iter(o["books"].values())))
    L += ["", "## A 20-stock book", "", "Median of 24 runs on random 75% samples; in brackets the gap in points a year to the first row and the share of runs that did better.", "",
          "| Rules | " + " | ".join(f"{s}: a year | Worst fall" for s in spans) + " |", "|---|" + "---|---|" * len(spans)]
    for k, (n, d) in enumerate(o["books"].items()):
        L.append(f"| {n} | " + " | ".join(f"{pc(d[s]['cagr'])}" + ("" if k == 0 else f" ({d[s]['vs_old'] * 100:+.1f}, {d[s]['better']:.0%})")
                                          + f" | {pc(d[s]['drawdown'])}" for s in spans) + " |")
    L += ["", "## The same rule above ₹200", "", "Next Bull signals at a share price above ₹200 that meet the leader rule. They have their "
          "own group on the Must Buy page and are never queued.", "",
          "| Signals from | Group | Signals | Doubled | 3x | 5x | 5x at the absolute top | Middle trade | Lost over 30% |", "|---|---|---|---|---|---|---|---|---|"]
    for n, d in o["above"]["spans"].items():
        for k, name in (("above", "Above ₹200"), ("cheap", "Next Bull must buys, up to ₹200")):
            s = d[k]
            if s["n"]:
                L.append(f"| {n} | {name} | {s['n']} | {pc(s['x2'])} | {pc(s['x3'])} | {pc(s['x5'])} ({s['n5']}) | {pc(s['top5'] / s['n'])} | {pc(s['middle'], True)} | {pc(s['lost30'])} |")
    L += ["", "| Same-year gap (chance of luck) | 2x | 3x | 5x |", "|---|---|---|---|"]
    for n, d in o["above"]["luck"].items():
        L.append(f"| {n} | " + " | ".join(f"{d[k]['gap'] * 100:+.0f} points ({d[k]['p']:.3f})" for k in ("2x", "3x", "5x")) + " |")
    L += ["", "## Leaders that fired before the market recovered", "", "Next Bull signals at any share price that met everything but the market level, against those that met it too.", "",
          "| Signals from | Group | Signals | Doubled | 3x | 5x | Middle trade | Lost over 30% |", "|---|---|---|---|---|---|---|---|"]
    for n in ("2016-24", "2025-26"):
        for k, name in (("early", "Market sold out or bouncing"), ("confirmed", "Market at prove it or confirmed")):
            s = o["early"][n][k]
            if s["n"]:
                L.append(f"| {n} | {name} | {s['n']} | {pc(s['x2'])} | {pc(s['x3'])} | {pc(s['x5'])} ({s['n5']}) | {pc(s['middle'], True)} | {pc(s['lost30'])} |")
    f = o["frequency"]
    L += ["", "## How often", "", f"{f['per_month']} a month on average since 2020, but in bursts: none in {f['none']} of {f['months']} months, "
          f"{f['most']} in the busiest. By year: " + ", ".join(f"{y} {n}" for y, n in f["by_year"].items()) + ".", "",
          "## Every must buy", "", "Best = highest close within two years as a multiple of the entry. Top = the same with no time limit.", "",
          "| Signal | Stock | Setup | Size ₹cr | Best | Top | After 1 year | Trade |", "|---|---|---|---|---|---|---|---|"]
    L += [f"| {r['date']} | {r['symbol']} | {r['setup']} | {r['size_cr'] or '–'} | {r['best']:.1f}x | {r['top']:.1f}x | {pc(r['one_year'], True)} | {pc(r['trade'], True)} |"
          for r in o["past"]]
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    import time
    t = time.time()
    run()
    print(OUT_MD.read_text(encoding="utf-8").split("## Every must buy")[0])
    print(f"{time.time() - t:.0f}s")
