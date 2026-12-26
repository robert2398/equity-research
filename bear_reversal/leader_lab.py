"""Leader lab: the December 2026 rules, tested through the functions the daily scans use.

What it answers
  1. Does the leader score (leader_score.py) separate later 5x winners from the rest, in the pool
     the BUY uses and in pools it was not chosen on?
  2. How did each setup do, period by period, including the second list (H, R, M)?
  3. Would a 20-stock book have done better on the new rules than on the old ones (V2 quality 50+
     for grades A+ / A, 62+ for the dropped one-veto grade X buys)?

Method: entry at the NEXT session's open, 50% trailing stop from the highest close or 504 sessions,
costs 1% a round trip on the main board and 3% on SMEs. "5x" = the highest close within 504
sessions reached five times the entry. An episode starts after 60 quiet sessions. Books hold 20
equal positions, take signals up to 5 sessions old by priority then score, and are rerun on random
75% samples of the signals, because one 20x stock can carry a single path. Run k drops the same
shared signals from every rule set, so rule sets are compared run by run.

Read it with care: the score's inputs were picked on 2016-24, industry labels are today's, company
data starts thin before 2018, and 2025-26 trades are not two years old yet.

    python bear_reversal/leader_lab.py      # reports/LEADER_LAB.md + ui_data/leader_lab.json (~2 min)
"""
from __future__ import annotations

import copy
import json
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

OUT_JSON, OUT_MD = HERE / "ui_data" / "leader_lab.json", HERE / "reports" / "LEADER_LAB.md"
H, TRAIL, QUIET, START = 504, 0.50, 60, "2016-01-01"
COST = {"M": 0.01, "S": 0.03}
PERIODS = {"2016-19": ("2016", "2019"), "2020-21": ("2020", "2021"),
           "2022-24": ("2022", "2024"), "2025-26": ("2025", "2026")}
GOOD = ("WASHOUT", "EARLY BULL")
OLD_VETO_QUALITY = 62.0      # V2 quality the one-veto grade X buys needed; dropped 26 Dec 2026


# --------------------------------------------------------------------------- prices
class Prices:
    """Adjusted closes and next-session opens of both boards on one calendar."""

    def __init__(self, W: dict, S: dict):
        self.dates = W["close"].index.union(S["close"].index)
        self.col, c, o = {}, [], []
        for board, w in (("M", W), ("S", S)):
            cl, op = (w[k].reindex(self.dates) for k in ("close", "open"))
            for k in cl.columns:
                self.col[(board, k)] = len(self.col)
            c.append(cl.to_numpy("float32"))
            o.append(op.to_numpy("float32"))
        self.close = np.concatenate(c, axis=1)
        op = np.concatenate(o, axis=1)
        self.next_open = np.vstack([op[1:], np.full((1, op.shape[1]), np.nan, "float32")])
        self.T = len(self.dates)


def quiet_episodes(fires: np.ndarray) -> list[tuple[int, int]]:
    """(row, column) of every first signal after more than QUIET silent sessions."""
    out = []
    for j in np.flatnonzero(fires.any(axis=0)):
        last = -10 ** 9
        for t in np.flatnonzero(fires[:, j]):
            if t - last > QUIET:
                out.append((int(t), int(j)))
            last = t
    return out


def add_trades(E: pd.DataFrame, px: Prices) -> pd.DataFrame:
    """peak multiple, trailing-stop return and 1-year return of each event (rows without a next
    open are dropped)."""
    rows = []
    for e in E.itertuples():
        j = px.col[(e.board, e.key)]
        entry = px.next_open[e.t, j]
        x = px.close[e.t + 1:e.t + 1 + H, j]
        ok = np.flatnonzero(np.isfinite(x))
        if not (np.isfinite(entry) and entry > 0 and len(ok)):
            rows.append((np.nan,) * 5)
            continue
        s = x[ok] / entry
        hit = np.flatnonzero(s <= (1 - TRAIL) * np.maximum.accumulate(np.maximum(s, 1.0)))
        k = hit[0] if len(hit) else len(s) - 1
        done = len(x) == H or len(hit) > 0
        r1y = s[ok < 252][-1] - 1 if len(x) >= 252 else np.nan
        rows.append((entry, s.max(), s[k] * (1 - COST[e.board]) - 1 if done else np.nan, r1y, float(done)))
    T = pd.DataFrame(rows, columns=["entry", "peak", "ret", "r1y", "done"], index=E.index)
    return E.join(T).dropna(subset=["entry"]).reset_index(drop=True)


# --------------------------------------------------------------------------- events
def signal_day_traits(P, E: pd.DataFrame, tv60: np.ndarray, elig: np.ndarray) -> pd.DataFrame:
    """Panel.features_at on each signal day, for the signal columns only (the whole market would
    take minutes). The one cross-sectional input of the old quality score is ranked separately."""
    parts = []
    names = [k for k, v in vars(P).items() if getattr(v, "ndim", 0) == 2 and v.shape == P.c.shape]
    for t, g in E.groupby("i"):
        js = g["j"].to_numpy()
        sub = copy.copy(P)
        for k in names:
            v = getattr(P, k)
            setattr(sub, k, v.iloc[:, js] if isinstance(v, pd.DataFrame) else v[:, js])
        sub.symbol = P.symbol.iloc[js]
        f = sub.features_at(int(t)).reindex(P.close.columns[js])
        pct = pd.Series(np.where(elig[t], tv60[t], np.nan)).rank(pct=True).to_numpy() * 100
        parts.append(f.assign(tv_pct=pct[js]).set_index(g.index))
    return pd.concat(parts).reindex(E.index)


def next_bull_events(P, px: Prices, cheap: bool = True, rs=(90.0, 101.0), quality: bool = False) -> pd.DataFrame:
    """Next Bull episodes with grade and leader score on the signal day, as the ledger computes
    them. cheap=False: the same signal above the Rs 200 line."""
    from bagger_lab import SIG_ACCEL
    from leader_score import group_strength, labels, score_leader
    from nextbull_lab import HARD_VETOES, fund_features, grade
    from quality_score import score_nextbull
    P.signal_matrix()
    q, r = P.signal_parts(), P._rs126
    fires = (q["eligible"] & q["accel_ok"] & (r >= rs[0]) & (r < rs[1])
             & (q["price_ok"] if cheap else ~q["price_ok"])).to_numpy(copy=True)
    if rs[1] <= 100:                                  # a fresh pool: never near a real signal
        hot = (q["eligible"] & q["accel_ok"] & (r >= rs[1])).rolling(QUIET + 1, min_periods=1).max() > 0
        fires &= ~hot.to_numpy()
    keys, cols = P.close.index, P.close.columns
    E = pd.DataFrame([(t, j) for t, j in quiet_episodes(fires) if keys[t] >= pd.Timestamp(START)],
                     columns=["i", "j"])
    c = P.close
    tv60 = pd.DataFrame(P.tv, index=c.index, columns=cols).rolling(60, min_periods=1).median().to_numpy() / 1e7
    rng = ((c.rolling(10, min_periods=1).max() - c.rolling(10, min_periods=1).min()) / c).to_numpy()
    lab, sym, R = labels(), P.symbol.astype(str), r.to_numpy()
    grp = np.full(len(E), np.nan)
    for t, g in E.groupby("i"):
        f = pd.DataFrame({"symbol": sym.to_numpy(), "rs126": R[t]}, index=cols).dropna(subset=["rs126"])
        grp[g.index] = group_strength(f, lab)["group_rs"].reindex(cols[g["j"]]).to_numpy()
    X = pd.DataFrame({"symbol": sym.to_numpy()[E["j"]], "date": keys[E["i"]], "close": P.c[E["i"], E["j"]],
                      "turnover_cr": tv60[E["i"], E["j"]], "tight10": rng[E["i"], E["j"]],
                      "group_rs": grp, "key": cols[E["j"]]})
    if quality:                                       # the score the old rules used
        q_in = signal_day_traits(P, E, tv60, q["eligible"].to_numpy())
        X = X.join(q_in[[c for c in q_in.columns if c not in X.columns]])
    F = fund_features(X)
    clock = pd.Series([P.regime_at(int(t))["phase"] for t in E["i"]])
    G = grade(F, clock)
    return pd.DataFrame({"board": "M", "key": X["key"], "symbol": X["symbol"], "date": X["date"],
                         "t": px.dates.get_indexer(X["date"]), "clock": clock, "grade": G["grade"],
                         "n_hard": [sum(v in HARD_VETOES for v in x) for x in G["vetoes"]],
                         "score": score_leader(F), "turnover_cr": X["turnover_cr"],
                         "quality": score_nextbull(F) if quality else np.nan})


def sme_events(S: dict, clk: pd.Series, px: Prices) -> pd.DataFrame:
    """SME BUY and lane M breakouts as sme_watch fires them (promoter filter included)."""
    from sme_watch import PROM_MIN, buy_features, score_breakouts
    f = buy_features(S)
    d = f["breakout"].index
    good = clk.reindex(d).ffill().isin(GOOD).to_numpy()[:, None]
    out = []
    for lane, fr in (("SME", f["breakout"]), ("M", f["migrant"])):
        for t, j in quiet_episodes(fr.to_numpy() & good):
            row = {"lane": lane, "symbol": str(fr.columns[j]), "breakout_date": d[t],
                   "close": float(f["cf"].iat[t, j]), "turnover_cr": float(f["tv60"].iat[t, j]) / 1e7}
            row.update({k: float(f[k].iat[t, j]) for k in ("base_w", "ret1m", "ext50", "vratio", "vol63")})
            out.append(row)
    score_breakouts(out)
    E = pd.DataFrame(out)
    E = E[~(E["prom"] < PROM_MIN)]
    return pd.DataFrame({"board": "S", "key": E["symbol"], "symbol": E["symbol"], "date": E["breakout_date"],
                         "t": px.dates.get_indexer(E["breakout_date"]), "lane": E["lane"],
                         "clock": clk.reindex(px.dates).ffill().reindex(E["breakout_date"]).to_numpy(),
                         "score": E["score"], "turnover_cr": E["turnover_cr"]}).reset_index(drop=True)


def ipo_events(ipo: dict, clk: pd.Series, px: Prices) -> pd.DataFrame:
    """Every IPO breakout with its rule (ipo_watch.lane), in and out of the rule's clock."""
    from ipo_lab import RULE_CLOCK, breakouts, min_base_for
    from ipo_watch import lane
    t = ipo["table"].set_index("id")
    out = []
    for iid, g in ipo["prices"].groupby("id", sort=False):
        r = t.loc[iid]
        g = g.sort_values("date")
        c, h, tv = (g[k].to_numpy(float) for k in ("close", "high", "turnover"))
        for k, (tb, _) in enumerate(breakouts(c, h, tv, min_base=min_base_for(r["board"]))):
            rule = lane(r["board"], r["mcap_list_cr"], r["listing_gain"], k)
            day = g["date"].iloc[tb]
            if rule is None or day < pd.Timestamp(START):
                continue
            ck = str(clk.asof(day))
            out.append({"board": "M" if r["board"] == "MAIN" else "S", "key": r["key"],
                        "symbol": r["symbol_now"], "date": day, "lane": rule, "clock": ck,
                        "in_clock": ck in RULE_CLOCK[rule],
                        # smaller listings first: the main ingredient of the live IPO score
                        "score": 100 - min(float(np.nan_to_num(r["mcap_list_cr"], nan=300.0)), 1000.0) / 10,
                        "turnover_cr": float(np.nanmedian(tv[max(0, tb - 20):tb])) / 1e7})
    E = pd.DataFrame(out)
    E["t"] = px.dates.get_indexer(E["date"])
    return E[[(b, k) in px.col for b, k in zip(E["board"], E["key"])]].reset_index(drop=True)


# --------------------------------------------------------------------------- statistics
def stats(d: pd.DataFrame) -> dict:
    if d.empty:
        return {"n": 0}
    done = d[d["done"] == 1]
    med = lambda s: None if s.dropna().empty else round(float(s.median()), 3)    # noqa: E731
    return {"n": int(len(d)), "median": med(done["ret"]), "one_year": med(d["r1y"]),
            "x2": round(float((d["peak"] >= 2).mean()), 3), "x5": round(float((d["peak"] >= 5).mean()), 3),
            "n5": int((d["peak"] >= 5).sum()), "n10": int((d["peak"] >= 10).sum())}


def by_period(d: pd.DataFrame) -> dict:
    return {p: stats(d[(d["date"] >= f"{a}-01-01") & (d["date"] <= f"{b}-12-31")])
            for p, (a, b) in PERIODS.items()}


def shuffle_p(d: pd.DataFrame, cut: float, rounds: int = 4000) -> dict:
    """5x rate above and below the cut on 2016-24, and how often shuffling the scores inside each
    year gives a gap at least as large."""
    d = d[d["date"] < "2025-01-01"]
    hi, win = (d["score"] >= cut).to_numpy(), (d["peak"] >= 5).to_numpy()
    if hi.all() or not hi.any():
        return {}
    years, rng = d["date"].dt.year.to_numpy(), np.random.default_rng(0)
    groups = [np.flatnonzero(years == y) for y in np.unique(years)]
    gap = win[hi].mean() - win[~hi].mean()
    n = 0
    for _ in range(rounds):
        h = hi.copy()
        for g in groups:
            h[g] = rng.permutation(h[g])
        n += (win[h].mean() - win[~h].mean()) >= gap
    return {"high": round(float(win[hi].mean()), 3), "n_high": int(hi.sum()),
            "low": round(float(win[~hi].mean()), 3), "n_low": int((~hi).sum()), "p": round((n + 1) / (rounds + 1), 4)}


# --------------------------------------------------------------------------- the 20-stock book
_px = None


def _init(close, next_open, dates):
    global _px
    _px = (close, next_open, dates)


def book(c: pd.DataFrame, slots: int, start: str, end: str | None, fresh: int = 5) -> dict:
    """One path: next-open fills, priority then score, 50% trail or 504 sessions. A position takes
    `size` of a slot (the dropped one-veto grade X buys took half)."""
    raw, nxo, dates = _px
    t0 = int(dates.searchsorted(pd.Timestamp(start)))
    t1 = len(dates) - 1 if end is None else int(dates.searchsorted(pd.Timestamp(end), "right")) - 1
    c = c[(c["t"] >= t0) & (c["t"] < t1)]
    by_day = {t: g for t, g in c.groupby("t")}
    cash, pos, queue, eq, big = 1.0, {}, [], [], 0
    for x in range(t0, t1 + 1):
        value = 0.0
        for j, p in pos.items():
            v = raw[x, j]
            if np.isfinite(v):
                p["last"], p["peak"], p["seen"] = v, max(p["peak"], v), x
            value += p["shares"] * p["last"]
        total = cash + value
        eq.append(total)
        for j in list(pos):
            p = pos[j]
            if p["last"] <= (1 - TRAIL) * p["peak"] or x - p["t"] >= H or x - p["seen"] > 60:
                out = nxo[x, j] if np.isfinite(nxo[x, j]) else p["last"]
                cash += p["shares"] * out * (1 - p["cost"] / 2)
                big += p["peak"] / p["entry"] >= 5
                del pos[j]
        if x in by_day:
            queue += [(r.pri, -r.score, r.t, r.j, r.cost, r.size) for r in by_day[x].itertuples()]
        queue = [q for q in queue if x - q[2] < fresh]
        used = sum(p["size"] for p in pos.values())
        for q in sorted(queue):
            j, size = q[3], q[5]
            if used + size > slots:
                continue
            if j in pos or not (np.isfinite(nxo[x, j]) and nxo[x, j] > 0):
                continue
            amount = min(size * total / slots, cash)
            if amount < 0.2 * size * total / slots:
                break
            pos[j] = {"shares": amount * (1 - q[4] / 2) / nxo[x, j], "entry": nxo[x, j], "last": nxo[x, j],
                      "peak": nxo[x, j], "t": x, "seen": x, "cost": q[4], "size": size}
            used += size
            cash -= amount
            queue.remove(q)
    big += sum(p["peak"] / p["entry"] >= 5 for p in pos.values())
    e = np.array(eq)
    return {"cagr": e[-1] ** (252 / len(e)) - 1, "dd": float((e / np.maximum.accumulate(e) - 1).min()), "x5": big}


def _job(a):
    c, slots, start, end, seed = a
    # the draw depends only on the signal and the seed, so two versions of the rules keep or lose
    # the SAME shared signals in run k and their difference is not sampling noise
    x = (c["t"].to_numpy("uint64") * np.uint64(1000003) + c["j"].to_numpy("uint64") * np.uint64(7919)
         + np.uint64(seed + 1) * np.uint64(15485863))
    x = (x ^ (x >> np.uint64(15))) * np.uint64(2654435761) % np.uint64(2 ** 32)
    x = (x ^ (x >> np.uint64(13))) * np.uint64(3266489917) % np.uint64(2 ** 32)
    return book(c[x / 2 ** 32 < 0.75], slots, start, end)


def books(rules: dict[str, pd.DataFrame], px: Prices, samples: int = 24) -> dict:
    """Median book per rule set and span, and its run-by-run difference to the first rule set."""
    spans = {"2016-26": (START, None), "2020-24": ("2020-01-01", "2024-12-31"), "2025-26": ("2025-01-01", None)}
    jobs = [(n, s, (c, 20, a, b, k)) for n, c in rules.items() for s, (a, b) in spans.items() for k in range(samples)]
    with ProcessPoolExecutor(8, initializer=_init, initargs=(px.close, px.next_open, px.dates)) as ex:
        res = list(ex.map(_job, [j[2] for j in jobs], chunksize=6))
    runs: dict = {}
    for (n, s, _), r in zip(jobs, res):
        runs.setdefault(n, {}).setdefault(s, []).append(r)
    first = next(iter(rules))
    out: dict = {}
    for n, d in runs.items():
        for s, v in d.items():
            c = np.array([r["cagr"] for r in v])
            diff = c - np.array([r["cagr"] for r in runs[first][s]])
            out.setdefault(n, {})[s] = {
                "cagr": round(float(np.median(c)), 3), "low": round(float(np.quantile(c, .1)), 3),
                "high": round(float(np.quantile(c, .9)), 3),
                "drawdown": round(float(np.median([r["dd"] for r in v])), 3),
                "held_5x": round(float(np.mean([r["x5"] for r in v])), 1),
                "vs_old": round(float(np.median(diff)), 3), "better": round(float((diff > 0).mean()), 2)}
    return out


# --------------------------------------------------------------------------- run
def run() -> dict:
    warnings.filterwarnings("ignore")
    from bagger_data import load as load_main
    from bagger_lab import Panel
    from ipo_data import load as load_ipo
    from leader_score import LEADER_MIN
    from market_ladder import frame
    from sme_data import load as load_sme
    import market_ladder
    import sme_watch
    W, S = load_main(), load_sme()
    P = Panel(W)
    market_ladder._B200 = P.breadth200                # one panel is enough for the clock too
    clk = sme_watch.bull_clock()
    px = Prices(W, S)
    rung = frame(P.breadth200)["state"]

    nb = add_trades(next_bull_events(P, px, quality=True), px)
    hi = add_trades(next_bull_events(P, px, cheap=False), px)
    fresh = add_trades(next_bull_events(P, px, rs=(80.0, 90.0)), px)
    sme = add_trades(sme_events(S, clk, px), px)
    ipo = add_trades(ipo_events(load_ipo(), clk, px), px)
    for d in (nb, hi):
        d["rung"] = rung.reindex(d["date"]).to_numpy()

    take, veto = nb["grade"].isin(["A+", "A"]), (nb["grade"] == "X") & (nb["n_hard"] == 1)
    lead, proved = nb["score"] >= LEADER_MIN, nb["rung"].isin(["PROVE IT", "CONFIRMED"])
    good_f = fresh["clock"].isin(GOOD)
    above = hi["grade"].isin(["A+", "A"])
    pools = {"Next Bull grade A+ / A (the BUY pool)": nb[take],
             "Next Bull grade X": nb[(nb["grade"] == "X") & nb["clock"].isin(GOOD)],
             "Same signal above ₹200, grade A+ / A": hi[above],
             "Fresh pool: RS rank 80-90, ₹200 or less": fresh[good_f]}
    score = {n: {"test": shuffle_p(d, LEADER_MIN),
                 "high": by_period(d[d["score"] >= LEADER_MIN]), "low": by_period(d[d["score"] < LEADER_MIN])}
             for n, d in pools.items()}

    def gate(d, keep):
        return {p: {"kept": int(keep[m].sum()), "winners": int((d["peak"][m & keep] >= 5).sum()),
                    "all_signals": int(m.sum()), "all_winners": int((d["peak"][m] >= 5).sum())}
                for p, m in (("2016-24", d["date"] < "2025-01-01"), ("2025-26", d["date"] >= "2025-01-01"))}

    from quality_score import NB_MIN_QUALITY
    pool = nb[take]
    gates = {"old gate: V2 quality 50 or more": gate(pool, pool["quality"] >= NB_MIN_QUALITY),
             "new gate: leader score 50 or more": gate(pool, pool["score"] >= LEADER_MIN)}

    inc = ipo["in_clock"]
    lanes = {"IPO A": ipo[(ipo["lane"] == "A") & inc], "Next Bull A+": nb[(nb["grade"] == "A+") & lead],
             "Next Bull A": nb[(nb["grade"] == "A") & lead], "SME BUY": sme[sme["lane"] == "SME"],
             "IPO H (hot listing)": ipo[(ipo["lane"] == "H") & inc],
             "IPO R (later base)": ipo[(ipo["lane"] == "R") & inc],
             "Next Bull X, one veto (dropped)": nb[veto & lead & proved & (nb["quality"] >= OLD_VETO_QUALITY)],
             "SME M (moved to main board)": sme[sme["lane"] == "M"],
             "IPO B": ipo[(ipo["lane"] == "B") & inc]}
    x_name, second = "Next Bull X, one veto (dropped)", ["IPO H (hot listing)", "IPO R (later base)", "SME M (moved to main board)"]

    def pack(parts):
        cat = pd.concat([d.assign(pri=p) for d, p in parts], ignore_index=True)
        cat["j"] = [px.col[(b, k)] for b, k in zip(cat["board"], cat["key"])]
        cat["cost"] = cat["board"].map(COST)
        cat["size"] = np.where(cat.get("grade") == "X", 0.5, 1.0) if "grade" in cat else 1.0
        return cat[["t", "j", "pri", "score", "cost", "size"]]

    by_q = nb.assign(score=nb["quality"])             # the old rules gated and ranked by quality
    good_q = by_q["quality"] >= NB_MIN_QUALITY
    old_nb = [(by_q[(by_q["grade"] == "A+") & good_q], 2), (by_q[(by_q["grade"] == "A") & good_q], 3)]
    new_nb = [(lanes["Next Bull A+"], 2), (lanes["Next Bull A"], 3)]
    rest = [(lanes["IPO A"], 1), (lanes["SME BUY"], 4), (lanes["IPO B"], 5)]
    new = new_nb + rest
    B = books({"Old rules": pack(old_nb + rest + [(by_q[veto & proved & (by_q["quality"] >= OLD_VETO_QUALITY)], 5)]),
               "New rules": pack(new),
               "New rules, second list (H, R, M) in free slots": pack(new + [(lanes[n], 6) for n in second]),
               "New rules, second list ranked with SME BUY": pack(new + [(lanes[n], 4) for n in second]),
               "New rules, also buying one-veto grade X": pack(new + [(lanes[x_name], 5)]),
               "New rules, also buying above ₹200": pack(new + [(hi[above & (hi["score"] >= LEADER_MIN)], 5)])}, px)
    B2 = books({"Next Bull only, old rules": pack(old_nb), "Next Bull only, new rules": pack(new_nb)}, px)
    out = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "as_of": str(px.dates[-1].date()), "leader_min": LEADER_MIN, "score": score, "gates": gates,
           "lanes": {n: by_period(d) for n, d in lanes.items()},
           "liquidity": {n: round(float(d.loc[d["peak"] >= 5, "turnover_cr"].median()), 2)
                         for n, d in lanes.items() if (d["peak"] >= 5).any()},
           "out_of_clock": {n: by_period(ipo[(ipo["lane"] == n) & ~inc]) for n in ("A", "H", "R")},
           "books": B, "books_next_bull": B2}
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=1), encoding="utf-8")
    write_md(out)
    return out


def _pct(x, signed=True):
    return "–" if x is None else f"{x * 100:+.0f}%" if signed else f"{x * 100:.0f}%"


def _cell(s: dict) -> str:
    if not s.get("n"):
        return "–"
    return f"{s['n']} · {_pct(s['one_year'])} · {_pct(s['x2'], False)} · **{s['x5'] * 100:.1f}%** ({s['n5']})"


def write_md(o: dict) -> None:
    ps = list(PERIODS)
    L = ["# Leader lab", "",
         f"Data to {o['as_of']}. Entry at the next open, 50% trailing stop or 504 sessions, costs 1% main "
         "board / 3% SME. Made by `leader_lab.py` through the live scan functions.", "",
         "Cells: trades · median 1-year return · doubled · **reached 5x** (count). Trades from 2025-26 "
         "have not had two years yet, so their 2x and 5x rates will still rise.", "",
         "## Does the leader score find the big winners?", "",
         "| Pool, 2016-24 | Score 50+: reached 5x | Under 50 | Chance of a gap this large by luck |", "|---|---|---|---|"]
    for n, d in o["score"].items():
        t = d["test"]
        if t:
            L.append(f"| {n} | {t['high'] * 100:.1f}% of {t['n_high']} | {t['low'] * 100:.1f}% of {t['n_low']} | {t['p']:.4f} |")
    L += ["", "Which gate keeps the winners? Grade A+ / A signals:", "",
          "| Gate | 2016-24: signals kept | 5x winners kept | 2025-26: signals kept | 5x winners kept |", "|---|---|---|---|---|"]
    for n, d in o["gates"].items():
        L.append(f"| {n} | " + " | ".join(f"{d[p]['kept']} of {d[p]['all_signals']} | {d[p]['winners']} of {d[p]['all_winners']}"
                                           for p in ("2016-24", "2025-26")) + " |")
    L += ["", "| Pool | Score | " + " | ".join(ps) + " |", "|---|---|" + "---|" * len(ps)]
    for n, d in o["score"].items():
        for k, name in (("high", "50+"), ("low", "under 50")):
            L.append(f"| {n} | {name} | " + " | ".join(_cell(d[k][p]) for p in ps) + " |")
    L += ["", "## Each setup", "", "| Setup | " + " | ".join(ps) + " | Typical daily value of its 5x winners |",
          "|---|" + "---|" * (len(ps) + 1)]
    for n, d in o["lanes"].items():
        liq = o["liquidity"].get(n)
        L.append(f"| {n} | " + " | ".join(_cell(d[p]) for p in ps) + f" | {'–' if liq is None else f'₹{liq:.2f} cr'} |")
    L += ["", "The IPO rules outside their market clock (not signals):", "",
          "| Rule | " + " | ".join(ps) + " |", "|---|" + "---|" * len(ps)]
    for n, d in o["out_of_clock"].items():
        L.append(f"| {n} | " + " | ".join(_cell(d[p]) for p in ps) + " |")
    L += ["", "## A 20-stock book", "",
          "Median of 24 runs on random 75% samples of the signals. \"vs old\" is the median run-by-run "
          "difference to the old rules in points a year, and the share of runs that did better. Full "
          "position sizes (grade X half); the market ladder's smaller sizes lower return and drawdown.", ""]
    spans = list(next(iter(o["books"].values())))
    for title, bk in (("All scans", o["books"]), ("Next Bull alone", o["books_next_bull"])):
        L += [f"**{title}**", "", "| Rules | " + " | ".join(f"{s}: a year | vs old | drawdown | 5x held" for s in spans) + " |",
              "|---|" + "---|---|---|---|" * len(spans)]
        for k, (n, d) in enumerate(bk.items()):
            L.append(f"| {n} | " + " | ".join(
                f"{d[s]['cagr'] * 100:.0f}% ({d[s]['low'] * 100:.0f} to {d[s]['high'] * 100:.0f}) | "
                + ("–" if k == 0 else f"{d[s]['vs_old'] * 100:+.1f} ({d[s]['better']:.0%})")
                + f" | {d[s]['drawdown'] * 100:.0f}% | {d[s]['held_5x']}" for s in spans) + " |")
        L.append("")
    L += ["The score was built on 2016-24, so those two columns flatter the new rules; 2025-26 is the only "
          "period it had not seen."]
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    import time
    t = time.time()
    run()
    print(OUT_MD.read_text(encoding="utf-8"))
    print(f"{time.time() - t:.0f}s")
