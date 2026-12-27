"""Unseen lab: the SME, IPO, Next Bull and Must Buy rules on prices and companies they were not chosen on.

The rules run through the functions the daily scans use, unchanged. The samples, the measure and what counts as a pass were
written down in docs/UNSEEN_TEST_2026-12-27.md before the first result. Prices: unseen_data.py. Nothing here changes a scan.

  tripled       highest close within 504 sessions at three times the buy or more; the buy is the first open after the signal
  ordinary      stocks of the same board on the same day that pass the same limits and gave no signal
  sure          how often the lead over them keeps its sign when calendar quarters are redrawn 4,000 times

    python bear_reversal/unseen_lab.py accounts   # company pages of the signals, from screener.in, 3 seconds apart, resumable
    python bear_reversal/unseen_lab.py            # about two minutes -> ui_data/unseen_lab.json, reports/UNSEEN_LAB.md
"""
from __future__ import annotations

import json
import sys
import time
import warnings
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import unseen_data as ud                                                    # noqa: E402

OUT_JSON, OUT_MD = HERE / "ui_data" / "unseen_lab.json", HERE / "reports" / "UNSEEN_LAB.md"
YEAR, TWO_YEARS, WAIT = 252, 504, 10
LAST = pd.Timestamp("2024-12-20")                       # later signals have not had two years
ENOUGH = 30


# --------------------------------------------------------------------------- market and prices
def market() -> tuple[pd.Series, pd.Series]:
    """(bull clock, ladder rung) on every session since 2000: the live breadth from 2015, the joined old files before."""
    import market_ladder as ml
    from bagger_lab import RECOVERY, WASHOUT_6M
    live, n = ml._breadth()
    old = ud.STATE / "old_breadth.parquet"
    if not old.exists():
        import winner_lab as wl
        px = wl.Px()
        wl.market_rung(px)
        pd.DataFrame({"b": px.breadth, "n": np.isfinite(px.close).sum(1)}).to_parquet(old)
    o = pd.read_parquet(old)
    cut = pd.Timestamp("2015-01-01")
    b = pd.concat([o["b"][o.index < cut], live[live.index >= cut]])
    m = pd.concat([o["n"][o.index < cut], n[n.index >= cut]])
    low = b.rolling(126, min_periods=1).min()
    clock = np.select([(low < WASHOUT_6M) & (b - low >= RECOVERY), low < WASHOUT_6M, b >= .70],
                      ["EARLY BULL", "WASHOUT", "BROAD BULL"], "NEUTRAL")          # ipo_lab.clock on this breadth
    return pd.Series(clock, index=b.index), ml.frame(b, ml.config(), m)["state"]


def prices(S: dict | None, W: dict | None = None):
    from leader_lab import Prices
    none = {k: pd.DataFrame(index=pd.DatetimeIndex([])) for k in ("close", "open")}
    return Prices(W or none, S or none)


def outcome(px, t: int, j: int) -> tuple | None:
    """(best within two years, lowest within one, return after one, 1 if it has had two years) against the first open after
    session t."""
    o = px.next_open[t:t + WAIT, j]
    k = np.flatnonzero(np.isfinite(o) & (o > 0))
    if not len(k):
        return None
    a, entry = t + 1 + k[0], o[k[0]]
    x = px.close[a:a + TWO_YEARS, j] / entry
    one = x[:YEAR][np.isfinite(x[:YEAR])]
    if not np.isfinite(x).any() or not len(one):
        return None
    return float(np.nanmax(x)), float(one.min()), float(one[-1] - 1)


def judge(E: pd.DataFrame, ordinary: np.ndarray, dates: pd.DatetimeIndex, px, board: str, cols, rounds: int = 4000) -> dict:
    """Score the signals E (t, j = column of `cols`) against `ordinary` (session x stock) on the same days."""
    at = np.array([px.col[(board, k)] for k in cols])
    where = px.dates.get_indexer(dates)
    rows, seen = [], {}

    def out(t, j):
        if (t, j) not in seen:
            seen[t, j] = outcome(px, where[t], at[j])
        return seen[t, j]
    for e in E.itertuples():
        me = out(e.i, e.jj)
        if me is None:
            continue
        mates = [r for r in (out(e.i, j) for j in np.flatnonzero(ordinary[e.i]) if j != e.jj) if r]
        rows.append({"lane": getattr(e, "lane", None), "q": e.date.year * 4 + e.date.quarter, "y": e.date.year, "key": e.key, "date": e.date, "best": me[0], "low": me[1],
                     "one": me[2], "n_mates": len(mates), **{f"o{m}": np.mean([r[0] >= m for r in mates]) if mates else np.nan for m in (2, 3, 5)},
                     "o_fell": np.mean([r[1] <= .7 for r in mates]) if mates else np.nan, "o_one": np.median([r[2] for r in mates]) if mates else np.nan})
    return {"rows": pd.DataFrame(rows), "rounds": rounds}


def sureness(q: np.ndarray, gap: np.ndarray, rounds: int = 4000) -> float | None:
    """Share of redraws of calendar quarters in which the mean gap is above zero."""
    g = pd.DataFrame({"q": q, "g": gap}).dropna().groupby("q")["g"].agg(["sum", "size"])
    if len(g) < 3:
        return None
    p = np.random.default_rng(7).integers(0, len(g), (rounds, len(g)))
    return round(float((g["sum"].to_numpy()[p].sum(1) / g["size"].to_numpy()[p].sum(1) > 0).mean()), 3)


def against_others(must: pd.DataFrame, other: pd.DataFrame, mult: int = 3) -> dict | None:
    """Must buys against the same scan's other signals of the same calendar quarter: the gap in the share that reached
    `mult` times the buy, and how often it stays above zero when quarters are redrawn. A quarter weighs as its smaller side."""
    if not len(must) or not len(other):
        return None
    g = [d.assign(hit=d["best"] >= mult).groupby("q")["hit"].agg(["mean", "size"]) for d in (must, other)]
    both = g[0].join(g[1], rsuffix="_o", how="inner")
    if len(both) < 3:
        return None
    w, d = both[["size", "size_o"]].min(axis=1).to_numpy(float), (both["mean"] - both["mean_o"]).to_numpy()
    p = np.random.default_rng(7).integers(0, len(d), (4000, len(d)))
    return {"gap": round(float((w * d).sum() / w.sum()), 3), "quarters": int(len(d)),
            "sure": round(float(((w[p] * d[p]).sum(1) / w[p].sum(1) > 0).mean()), 3)}


def score(R: pd.DataFrame) -> dict:
    if not len(R):
        return {"n": 0}
    r = lambda v: None if v is None or not np.isfinite(v) else round(float(v), 3)     # noqa: E731
    out = {"n": int(len(R)), "quarters": int(R["q"].nunique()), "years": f"{R['y'].min()}-{R['y'].max()}",
           "one": r(R["one"].median()), "o_one": r(R["o_one"].median()), "fell": r((R["low"] <= .7).mean()), "o_fell": r(R["o_fell"].mean())}
    for m in (2, 3, 5):
        out[f"x{m}"], out[f"o{m}"] = r((R["best"] >= m).mean()), r(R[f"o{m}"].mean())
    has = R["o3"].notna()
    out["lead3"] = r(((R["best"] >= 3) - R["o3"])[has].mean())
    out["lead2"] = r(((R["best"] >= 2) - R["o2"])[has].mean())
    out["sure3"], out["sure2"] = (sureness(R["q"].to_numpy(), ((R["best"] >= m) - R[f"o{m}"]).to_numpy()) for m in (3, 2))
    return out


def verdict(both: dict, parts: list[dict]) -> str:
    """The marks fixed in docs/UNSEEN_TEST_2026-12-27.md."""
    if both["n"] < ENOUGH:
        return "too few"
    if both["lead3"] <= 0:
        return "failed"
    ok = all(p["n"] < ENOUGH or p["lead3"] >= 0 for p in parts)
    return "passed" if ok and (both["sure3"] or 0) >= .95 else "leaning yes"


# --------------------------------------------------------------------------- company accounts, apart from the live store
PAGES, STORE = ud.STATE / "screener", ud.STATE / "fundamentals"


@contextmanager
def own_accounts():
    """Point the accounts code at the store of this test. A company only the live store has is read from there; nothing
    is written to it."""
    import leader_score as ls
    import screener_fund as sf
    old, labels, live = (sf.CACHE, sf.STORE, sf._store_path), ls.labels, ls.labels()
    sector_of, path = dict(zip(live["broad_industry"], live["sector"])), sf._store_path

    def either(sym):
        p = path(sym)
        q = old[1] / p.name
        return q if q.exists() and not p.exists() else p
    sf.CACHE, sf.STORE, sf._store_path = PAGES, STORE, either
    try:
        PAGES.mkdir(parents=True, exist_ok=True)
        STORE.mkdir(parents=True, exist_ok=True)
        mine = {}
        for p in PAGES.glob("*.html"):
            lab = ls.parse_labels(p.read_text(encoding="utf-8", errors="ignore"), sector_of)
            if lab:
                mine.setdefault(p.stem.rsplit("_", 1)[0], lab)
        both = pd.concat([live, pd.DataFrame.from_dict(mine, orient="index", columns=["sector", "broad_industry", "industry"])])
        ls.labels = lambda: both
        yield sf
    finally:
        (sf.CACHE, sf.STORE, sf._store_path), ls.labels = old, labels


def fetch_accounts(symbols: list[str]) -> dict:
    """Company pages of the signals that no store has yet, fetched slowly, once."""
    n, bad = {"fetched": 0, "empty": 0}, []
    with own_accounts() as sf:
        with sf._client() as c:
            for s in symbols:
                if sf._store_path(s).exists():
                    continue
                try:
                    n["fetched" if len(sf.fetch(s, c)) else "empty"] += 1
                except sf.SlowDown:
                    bad.append("asked to slow down: stopped")
                    break
                except sf.FetchError as e:
                    bad.append(f"{s}: {e}")
                    if len(bad) > 10:
                        break
    return {**n, "errors": bad}


def size_now(symbols) -> pd.Series:
    """Shares outstanding from the newest page (market cap / price), for companies without a usable year before the signal."""
    import screener_fund as sf
    out = {}
    for s in symbols:
        h = (sf.load_full(s) or {}).get("headline") or {}
        if h.get("mcap_cr") and h.get("price"):
            out[s] = h["mcap_cr"] * 1e7 / h["price"]
    return pd.Series(out, dtype=float)


# --------------------------------------------------------------------------- SME board
def base(key: pd.Series) -> pd.Series:
    return key.astype(str).str.split("#").str[0]


def sme_ipos(S: dict) -> dict:
    """The listings of an SME panel in ipo_data's form. BSE does not give the issue price: the gain on listing day is unknown,
    so ipo_watch.lane puts a first breakout under rule H, which counts in a washout or early bull only, where A counts too."""
    f, rows, frames = S["facts"], [], []
    for k in S["close"].columns:
        if k not in f.index:
            continue                                                     # came back after a stop: not a listing
        c = S["close"][k].dropna()
        if not bool(S["is_sme"][k].loc[c.index[0]]):
            continue
        issue = f.at[k, "issue"]
        gain = f.at[k, "first_close"] / issue - 1 if issue > 0 else np.nan
        rows.append({"id": k, "key": k, "symbol_now": k, "board": "SME", "mcap_list_cr": np.nan, "listing_gain": gain})
        frames.append(pd.DataFrame({"id": k, "date": c.index, **{x: S[x][k].loc[c.index].to_numpy(float) for x in ("close", "high", "turnover")}}))
    return {"table": pd.DataFrame(rows), "prices": pd.concat(frames, ignore_index=True)}


def sme_signals(S: dict, clk: pd.Series, rung: pd.Series, px) -> pd.DataFrame:
    """SME BUY and SME IPO signals through the live functions, with what Must Buy looks at."""
    import leader_lab
    import must_buy as mb
    from nextbull_lab import fund_features
    from sme_watch import PROM_MIN
    start, leader_lab.START = leader_lab.START, "2012-01-01"
    try:
        i = leader_lab.ipo_events(sme_ipos(S), clk, px)
    finally:
        leader_lab.START = start
    s = leader_lab.sme_events(S, clk, px)
    E = pd.concat([s[s["lane"] == "SME"], i[i["in_clock"].astype(bool)]], ignore_index=True)
    E["symbol"] = base(E["key"])
    F = fund_features(E[["symbol", "date"]].assign(close=[S["close"].at[d, k] for d, k in zip(E["date"], E["key"])]))
    E["prom"] = F["prom"].to_numpy() if "prom" in F else np.nan
    by_page = E["symbol"].map(size_now(E["symbol"].unique())) * [S["close"][k].loc[:d].iloc[-1] for d, k in zip(E["date"], E["key"])] / 1e7
    E["size_cr"] = pd.Series(F["mcap_pit"] if "mcap_pit" in F else np.nan, index=E.index).where(lambda v: v > 0).fillna(by_page).astype(float)
    traded = S["turnover"].rolling(60, min_periods=5).median() / 1e7
    E["traded_cr"] = [traded.at[d, k] for d, k in zip(E["date"], E["key"])]
    E["rung"] = rung.reindex(E["date"], method="ffill").to_numpy()
    small = lambda size: [not mb.label({"board": "sme" if e.lane == "SME" else "ipo", "ipo_board": "SME", "ipo_tier": e.lane, "size_cr": z,     # noqa: E731
                                        "traded_cr": e.traded_cr, "low_promoter": bool(e.prom < PROM_MIN), "prom": e.prom}, e.rung)["must_miss"]
                          for e, z in zip(E.itertuples(), size)]
    E["must"] = small(E["size_cr"])
    E["must_any"] = small(E["size_cr"].fillna(1.0))                      # an unknown size counted as small
    return E[E["date"] <= LAST]


def live_sme() -> dict:
    """The panel the SME rules were chosen on, with the issue prices the IPO scan uses."""
    from ipo_data import load as load_ipo
    from sme_data import load
    t = load_ipo()["table"]
    t = t[t["board"] == "SME"].drop_duplicates("key").set_index("key")
    return {**load(), "facts": pd.DataFrame({"issue": t["issue_price"], "first_close": t["issue_price"] * (1 + t["listing_gain"]), "name": t["symbol"]})}


def sme_board(name: str, S: dict, clk, rung, first="2012", last="2025") -> dict[str, pd.DataFrame]:
    """Scored rows of every SME rule on one panel."""
    from sme_watch import buy_features
    px = prices(S)
    E = sme_signals(S, clk, rung, px)
    E = E[(E["date"] >= first) & (E["date"] < last)]
    f, C = buy_features(S), S["close"]
    E["i"], E["jj"] = C.index.get_indexer(E["date"]), C.columns.get_indexer(E["key"])
    fired = np.zeros(C.shape, bool)
    fired[E["i"], E["jj"]] = True
    now, age = C.notna().to_numpy(), C.notna().cumsum().to_numpy()
    sme = (S["is_sme"] == True).to_numpy() & now                                       # noqa: E712
    listed = np.array([k in S["facts"].index for k in C.columns])
    traded = (S["turnover"].rolling(60, min_periods=5).median().to_numpy() >= 5e5) & sme
    pools = {"SME BUY": (E["lane"] == "SME", (f["elig"] & f["seasoned"]).to_numpy() & ~fired),
             "SME IPO": (E["lane"] != "SME", sme & listed & (age > 15) & (age <= 253) & ~fired),
             "Must Buy, small SME": (E["must"], traded & ~fired),
             "Must Buy, unknown size as small": (E["must_any"], traded & ~fired),
             "Not must buy": (~E["must_any"], traded & ~fired)}
    out = {}
    for k, (m, pool) in pools.items():
        # a stock that fires two rules on one day is one signal
        out[k] = judge(E[m].drop_duplicates(["key", "date"]), pool, C.index, px, "S", C.columns)["rows"].assign(sample=name)
    out["signals"] = E.assign(sample=name)
    return out


# --------------------------------------------------------------------------- BSE-only main board
def joined() -> dict:
    """The live NSE panel with the BSE-only stocks as extra columns ("BSE<code>"). Their trading is blanked while NSE
    quotes them too, so they can signal only on days no scan could see them."""
    from bagger_data import load
    W, B = load(), ud.load("bse_only")
    f = B["facts"]
    # no ISIN on file (gone before 2016): whether NSE quoted it cannot be told, so it stays out
    ok = set(f.index[~f["fund"].astype(bool) & (f["isin"].fillna("") != "")])
    cols = [c for c in B["close"].columns if c.split("#")[0] in ok]
    idx = W["close"].index
    out = {}
    for k in ("open", "high", "low", "close", "turnover", "close_raw", "deliv"):
        x = B[k][cols].reindex(idx).astype("float32") if k in B else pd.DataFrame(np.nan, index=idx, columns=cols, dtype="float32")
        if k == "turnover":
            x = x.where(~(B["on_nse"][cols].reindex(idx) > 0), 0.0)
        out[k] = pd.concat([W[k].astype("float32"), x.rename(columns=lambda c: "BSE" + c)], axis=1)
    sym = pd.Series([c.split("#")[0] for c in cols], index=["BSE" + c for c in cols])
    out["symbol"], out["mcap"] = pd.concat([W["symbol"], sym]), None
    out["on_nse"] = B["on_nse"][cols].reindex(idx).fillna(0).rename(columns=lambda c: "BSE" + c)
    return out


def next_bull_events(J: dict, floor: float | None = None):
    """(events, panel, prices) of the live Next Bull signal on the joined panel; `floor` = another trading floor in Rs a day."""
    import bagger_lab
    import leader_lab
    import market_ladder as ml
    px, P = prices(None, J), bagger_lab.Panel(J)
    P.breadth200 = ml._breadth()[0].reindex(P.dates)                     # the market is the live one
    kept = leader_lab.START, bagger_lab.MIN_TURNOVER
    leader_lab.START, bagger_lab.MIN_TURNOVER = "2015-01-01", floor or kept[1]
    try:
        return leader_lab.next_bull_events(P, px), P, px
    finally:
        leader_lab.START, bagger_lab.MIN_TURNOVER = kept


def next_bull(clk: pd.Series, rung: pd.Series, J: dict, floor: float | None = None) -> tuple[pd.DataFrame, dict]:
    """Next Bull signals on both boards with grade, leader score and rung, and the scored rows. `bse` marks the unseen."""
    import must_buy as mb
    E, P, px = next_bull_events(J, floor)
    E["bse"] = E["key"].astype(str).str.startswith("BSE")
    E["i"], E["jj"] = P.dates.get_indexer(E["date"]), P.close.columns.get_indexer(E["key"])
    on = J["on_nse"].reindex(columns=P.close.columns).to_numpy()
    E = E[(E["date"] <= LAST) & ~(on[E["i"], E["jj"]] > 0)].reset_index(drop=True)
    E["rung"] = rung.reindex(E["date"], method="ffill").to_numpy()
    E["must"] = [not mb.check_leader(e.grade, e.score, e.rung) for e in E.itertuples()]
    bse = np.array([str(c).startswith("BSE") for c in P.close.columns])
    elig = P.signal_parts()["eligible"].to_numpy() & ~P.signal_matrix().to_numpy() & ~(np.nan_to_num(on) > 0)
    out = {}
    for name, side in (("BSE only", bse), ("NSE", ~bse)):
        e = E[E["bse"] == (name == "BSE only")]
        for k, m in (("Next Bull", e["key"] == e["key"]), ("Must Buy, leader", e["must"]), ("Not must buy", ~e["must"])):
            out[name, k] = judge(e[m], elig & side, P.dates, px, "M", P.close.columns)["rows"].assign(sample=name)
    return E, out


# --------------------------------------------------------------------------- main-board IPOs before 2016
def old_ipos(clk: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rule B on the listings of 2001-15: (signals, scored rows)."""
    import winner_lab as wl
    from ipo_lab import RULE_CLOCK, breakouts, min_base_for
    from ipo_watch import lane
    from bagger_data import load
    P = pd.read_parquet(ud.STATE / "old_ipos.parquet").sort_values(["key", "date"])
    W = load()
    cap, key_of = W["mcap"], {s: k for k, s in W["symbol"].astype(str).items()}
    X = wl.Px()
    col = {s: j for j, s in enumerate(X.sym)}

    class Old:                                                           # what outcome() needs
        close, dates = X.close, X.dates
    # the joined panel keeps closes only: the buy is the next close, as in winner_lab
    Old.next_open = np.vstack([X.close[1:], np.full((1, X.N), np.nan, "float32")])
    first, out, ages = {}, [], np.zeros(X.close.shape, "int16")
    for k, g in P.groupby("key"):
        if k not in col:
            continue
        j, d0 = col[k], g["date"].iloc[0]
        t0 = X.dates.get_loc(d0) if d0 in X.dates else None
        if t0 is None or not np.isfinite(X.close[t0, j]):
            continue
        first[k] = t0
        live = np.isfinite(X.close[t0:t0 + 400, j]).cumsum()
        ages[t0:t0 + 400, j] = np.where(np.isfinite(X.close[t0:t0 + 400, j]), live, 0)[:len(ages[t0:t0 + 400, j])]
        c = cap[key_of[k]].dropna() if k in key_of and key_of[k] in cap.columns else []
        size = float(c.iloc[0]) * X.close[t0, j] / X.close[X.dates.get_loc(c.index[0]), j] if len(c) else np.nan
        gain = g["raw"].iloc[0] / g["prevclose"].iloc[0] - 1
        for n, (t, _) in enumerate(breakouts(*(g[c].to_numpy(float) for c in ("close", "high", "turnover")), min_base=min_base_for("MAIN"))):
            day = g["date"].iloc[t]
            if gain > -.5 and lane("MAIN", 0.0 if np.isnan(size) else size, gain, n) == "B" and str(clk.asof(day)) in RULE_CLOCK["B"]:
                out.append({"key": k, "date": day, "size_cr": size, "gain": gain, "i": X.dates.get_loc(day), "jj": j})
    E = pd.DataFrame(out)
    fired = np.zeros(X.close.shape, bool)
    fired[E["i"], E["jj"]] = True
    Old.col = {("M", j): j for j in range(X.N)}
    R = judge(E, (ages > 25) & (ages <= 253) & ~fired, X.dates, Old, "M", range(X.N))["rows"]
    return E, R.assign(sample="NSE 2001-15")


# --------------------------------------------------------------------------- report
def pct(v, sign=False):
    return "–" if v is None else f"{100 * v:{'+' if sign else ''}.0f}%"


def line(name: str, s: dict, mark: str = "") -> str:
    if not s["n"]:
        return f"| {name} | 0 | | | | | | {mark} |"
    return (f"| {name} | {s['n']} | {pct(s['x3'])} v {pct(s['o3'])} | {pct(s['x2'])} v {pct(s['o2'])} | {pct(s['x5'])} v {pct(s['o5'])} | "
            f"{pct(s['fell'])} v {pct(s['o_fell'])} | {'–' if s['sure3'] is None else pct(s['sure3'])} | {mark} |")


SME_RULES = ("SME BUY", "SME IPO", "Must Buy, small SME", "Must Buy, unknown size as small", "Not must buy")


def _small_companies():
    warnings.filterwarnings("ignore")
    clk, rung = market()
    chosen = sme_board("NSE 2020-24", live_sme(), clk, rung, "2020")
    with own_accounts():
        A = sme_board("NSE 2012-19", ud.load("nse_sme"), clk, rung, "2012", "2020")
        B = sme_board("BSE 2012-24", ud.load("bse_sme"), clk, rung)
    return chosen, A, B, *old_ipos(clk)


def _main_board():
    warnings.filterwarnings("ignore")
    clk, rung = market()
    with own_accounts():
        J = joined()
        return *next_bull(clk, rung, J), *next_bull(clk, rung, J, ud.WIDE_FLOOR)


def run() -> dict:
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(2) as pool:
        small, main = pool.submit(_small_companies), pool.submit(_main_board)
        (chosen, A, B, old_e, old_r), (nb, N, wide, V) = small.result(), main.result()
    rules = {k: [A[k], B[k]] for k in SME_RULES}
    rules |= {"Main-board IPO": [old_r], "Next Bull": [N["BSE only", "Next Bull"]], "Must Buy, leader": [N["BSE only", "Must Buy, leader"]],
              "Next Bull, not must buy": [N["BSE only", "Not must buy"]],
              "Next Bull, wider sample": [V["BSE only", "Next Bull"]], "Must Buy, leader, wider sample": [V["BSE only", "Must Buy, leader"]],
              "Next Bull, not must buy, wider sample": [V["BSE only", "Not must buy"]]}
    out = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rules": {}}
    for k, parts in rules.items():
        parts = [p for p in parts if len(p)]
        R = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        each = {p["sample"].iloc[0]: score(p) for p in parts}
        s = score(R)
        out["rules"][k] = {"all": s, "samples": each, "verdict": verdict(s, list(each.values())) if s["n"] else "too few"}
    out["chosen_on"] = {**{k: score(chosen[k]) for k in SME_RULES},
                        **{("Next Bull, not must buy" if k == "Not must buy" else k): score(N["NSE", k][N["NSE", k]["y"] >= 2016])
                           for k in ("Next Bull", "Must Buy, leader", "Not must buy")}}
    known = [pd.concat([X["Not must buy"] for X in (A, B)]), chosen["Not must buy"]]
    out["against_others"] = {
        "Small SME": against_others(pd.concat([X["Must Buy, small SME"] for X in (A, B)]), known[0]),
        "Small SME, NSE 2020-24": against_others(chosen["Must Buy, small SME"], known[1]),
        "Next Bull leader": against_others(N["BSE only", "Must Buy, leader"], N["BSE only", "Not must buy"]),
        "Next Bull leader, wider sample": against_others(V["BSE only", "Must Buy, leader"], V["BSE only", "Not must buy"]),
        "Next Bull leader, NSE 2016-24": against_others(*(N["NSE", k][N["NSE", k]["y"] >= 2016] for k in ("Must Buy, leader", "Not must buy")))}
    ud.STATE.mkdir(parents=True, exist_ok=True)
    pd.concat([A["signals"], B["signals"]]).to_parquet(ud.STATE / "sme_signals.parquet")
    pd.concat([nb.assign(floor="live"), wide.assign(floor="wide")]).to_parquet(ud.STATE / "next_bull_signals.parquet")
    old_e.to_parquet(ud.STATE / "old_ipo_signals.parquet")
    for k, parts in rules.items():
        parts = [p for p in parts if len(p)]
        if parts:
            pd.concat(parts).to_parquet(ud.STATE / f"rows_{k.lower().replace(' ', '_').replace(',', '')}.parquet")
    return out


def write(o: dict) -> None:
    L = ["# Unseen lab", "", "Signals of the unchanged rules on prices and companies they were not chosen on, against ordinary stocks of the same",
         "board on the same day. Marks fixed beforehand: docs/UNSEEN_TEST_2026-12-27.md.", "",
         "| Rule | Signals | Tripled | Doubled | 5x | Fell 30% in a year | Sure | Verdict |", "|---|---|---|---|---|---|---|---|"]
    for k, r in o["rules"].items():
        L.append(line(f"**{k}**", r["all"], r["verdict"]))
        if len(r["samples"]) > 1:
            L += [line(f"· {n}", s) for n, s in r["samples"].items()]
    L += ["", "The same measure on the years the rules were chosen on:", "", *L[5:7], *(line(k, s) for k, s in o["chosen_on"].items()), "",
          "Must buys against the same scan's other signals of the same quarter, share that tripled:", "",
          "| Half | Gap | Sure it is above zero | Quarters |", "|---|---|---|---|",
          *(f"| {k} | {100 * v['gap']:+.0f} points | {pct(v['sure'])} | {v['quarters']} |" if v else f"| {k} | too few | | |"
            for k, v in o["against_others"].items()), ""]
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(L), encoding="utf-8")
    OUT_JSON.write_text(json.dumps(o, indent=1, allow_nan=False), encoding="utf-8")


def signal_symbols() -> list[str]:
    """Companies whose pages the test needs: every SME signal and every BSE-only Next Bull signal. No result is computed."""
    clk, rung = market()
    with own_accounts():
        out = []
        for name in ("nse_sme", "bse_sme"):
            S = ud.load(name)
            out += list(sme_signals(S, clk, rung, prices(S))["symbol"].unique())
        E, *_ = next_bull_events(joined(), ud.WIDE_FLOOR)
        E = E[E["key"].astype(str).str.startswith("BSE") & (E["date"] <= LAST)]
    return list(dict.fromkeys([*out, *E["symbol"].astype(str)]))


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    t0 = time.time()
    if "accounts" in sys.argv:
        names = signal_symbols()
        print(len(names), "companies", f"{time.time() - t0:.0f}s", flush=True)
        if "--count" not in sys.argv:
            print(fetch_accounts(names), f"{time.time() - t0:.0f}s")
    else:
        r = run()
        write(r)
        print(OUT_MD.read_text(encoding="utf-8"), f"{time.time() - t0:.0f}s")
