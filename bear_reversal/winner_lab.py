"""Winner lab: what the biggest winners of 2000-2026 had in common, with the losers left in.

Three questions, on one price panel from January 2000 (NSE's old daily files joined to the live panel,
companies that vanished included):

  1. Which stocks rose 100x, how long did it take, and what did holding them feel like?
  2. Do the traits that 100-bagger studies and quant funds swear by mark big winners in advance?
  3. Does our own Next Bull signal work in 2001-2013, years no scan was ever chosen on?

Fixed on 27 Dec 2026, before any result was seen: 2001-2013 (OLD) and 2014-2024 (NEW) are scored apart; a trait
passes only when its same-date gap in 3x has the same sign in both, each in 95% of year-resamples. Universe: the 40%
most traded stocks of the day, a year of history, quoted at Rs 5 or more. A hit is the highest close of the next 504
sessions against the next close. Nothing here changes a scan.

    python bear_reversal/winner_lab.py              # about two minutes -> ui_data/winner_lab.json, reports/WINNER_LAB.md
    python bear_reversal/winner_lab.py --rebuild    # also rebuild the old price panel from the zip files

Sources of the ideas: docs/WINNERS_2026-12-27.md.
"""
from __future__ import annotations

import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

OUT_JSON, OUT_MD = HERE / "ui_data" / "winner_lab.json", HERE / "reports" / "WINNER_LAB.md"
OLD_PRICES = HERE / "state" / "old_prices.parquet"      # bull_start_old.panel(), kept because it is slow to build
ERAS = {"2001-13": (2001, 2013), "2014-24": (2014, 2024)}
STEP, YEAR, TWO_YEARS = 21, 252, 504
TOP_SHARE, MIN_PRICE, JUMP = .40, 5.0, 1.6              # an unexplained one-day jump over 60% is a data fault
START_TV = 1e6                                          # a 100x run must start in a stock trading Rs 10 lakh a day
QUIET = 60
EARLY, LATE, CONFIRMED = ("WASHOUT", "ATTEMPT"), ("MATURE BULL", "NEUTRAL"), ("PROVE IT", "CONFIRMED")
# trait: (plain name, who says so, True when it is yes/no rather than a ranking)
TRAITS = {
    "small_tv": ("Thinly traded (stand-in for small)", "every 100-bagger study", False),
    "lowprice": ("Share price ₹200 or less", "our own rule", True),
    "jump": ("A big up day on 5x normal trading", "earnings-surprise funds", False),
    "mom12_1": ("Strong past year, last month left out", "AQR, Jegadeesh and Titman", False),
    "accel": ("Traded value rising", "our own rule", False),
    "speed_up": ("Rising faster than before", "momentum traders", False),
    "base_break": ("First 3-year high in a year", "O'Neil, Weinstein", True),
    "resid_mom": ("Strong on its own, not with the market", "Robeco", False),
    "nse_mom": ("Return for the risk, 6 and 12 months", "Nifty Momentum indices", False),
    "trend": ("Straight, steep trend", "Clenow", False),
    "tight": ("Quiet, narrow price range", "Minervini", False),
    "beaten": ("Far below its 3-year high", "De Bondt and Thaler, Bessembinder", False),
    "near52": ("Close to its one-year high", "George and Hwang", False),
    "smooth": ("Smooth climber, many small up days", "Da, Gurun and Warachka", False),
    "holds_up": ("Falls less on bad days", "O'Neil", False),
    "calm_month": ("No wild days in the last month", "Bali, Cakici and Whitelaw", False),
    "lowvol": ("Low volatility", "low-volatility funds", False)}


# --------------------------------------------------------------------------- prices
class Px:
    """close, raw, tv (session x stock arrays), dates and symbols for 2000 to today."""

    def __init__(self, rebuild: bool = False):
        from bagger_data import is_fund, load
        if rebuild or not OLD_PRICES.exists():
            from bull_start_old import panel
            panel()[["date", "key", "close", "turnover", "factor"]].to_parquet(OLD_PRICES)
        a = pd.read_parquet(OLD_PRICES).sort_values(["key", "date"])
        lf = np.log(a["factor"]).groupby(a["key"])
        a["raw"] = a["close"] / np.exp(lf.transform("sum") - lf.cumsum())      # the price quoted that day
        old = {f: a.pivot(index="date", columns="key", values=f).sort_index() for f in ("close", "turnover", "raw")}
        W = load()
        live = {s: k for k, s in W["symbol"].astype(str).items()}
        cut = W["close"].index[0]
        before, both = old["close"].index[old["close"].index < cut], old["close"].index[old["close"].index >= cut]
        cols = list(W["close"].columns)
        # join a stock where both files have it: 60 common days whose price ratio does not move
        scale, gone = {}, []
        for k in old["close"].columns:
            if k in live:
                r = (W["close"][live[k]].reindex(both) / old["close"][k].reindex(both)).dropna().iloc[:60]
                if len(r) >= 20 and r.max() / r.min() < 1.02:
                    scale[k] = float(r.median())
            elif old["close"][k].reindex(before).notna().sum() >= 20:
                gone.append(k)
        self.dates = before.append(W["close"].index)
        at = {c: j for j, c in enumerate(cols)}
        out = {}
        for f, wf in (("close", "close"), ("turnover", "turnover"), ("raw", "close_raw")):
            M = np.full((len(self.dates), len(cols) + len(gone)), np.nan, "float32")
            M[len(before):, :len(cols)] = W[wf].reindex(columns=cols).to_numpy("float32")
            head = old[f].reindex(before)
            for k, m in scale.items():
                M[:len(before), at[live[k]]] = head[k].to_numpy() * (m if f == "close" else 1)
            for n, k in enumerate(gone, len(cols)):
                M[:, n] = old[f][k].reindex(self.dates).to_numpy()
            out[f] = M
        sym = np.array([*W["symbol"].astype(str), *gone])
        keep = ~np.array([is_fund(s) for s in sym])
        self.sym = sym[keep]
        self.close, self.raw = out["close"][:, keep], out["raw"][:, keep]
        self.tv = np.nan_to_num(out["turnover"][:, keep])
        self.fill = pd.DataFrame(self.close).ffill(limit=10).to_numpy("float32")
        self.r1 = np.full_like(self.close, np.nan)
        self.r1[1:] = self.close[1:] / self.fill[:-1]
        self.T, self.N = self.close.shape
        self.age = np.isfinite(self.close).cumsum(0)
        self.year = self.dates.year.to_numpy()


# --------------------------------------------------------------------------- 1. the 100x list
def giants(px: Px, least: float = 5.0) -> pd.DataFrame:
    """Each stock's largest rise from a buyable close to a later close, with no time limit. A run that crosses a data
    fault, or whose share count moved in a way no split explains, is marked bad."""
    ahead = pd.DataFrame(px.tv)[::-1].rolling(60, min_periods=20).median()[::-1].to_numpy()
    rows = []
    for j in range(px.N):
        k = np.flatnonzero(np.isfinite(px.close[:, j]))
        if len(k) < 260:
            continue
        c = px.close[k, j].astype(float)
        edge = np.concatenate([[0], np.flatnonzero(c[1:] / c[:-1] > JUMP) + 1, [len(c)]])
        best = None
        for a, b in zip(edge[:-1], edge[1:]):
            if b - a < 60:
                continue
            buyable = (ahead[k[a:b], j] >= START_TV) & (px.raw[k[a:b], j] >= 1)
            low = np.minimum.accumulate(np.where(buyable, c[a:b], np.inf))
            e = int(np.argmax(c[a:b] / low))
            if best is None or c[a + e] / low[e] > best[0]:
                best = (c[a + e] / low[e], a + int(np.argmin(np.where(buyable, c[a:b], np.inf)[:e + 1])), a + e)
        if best is None or best[0] < least:
            continue
        x, s, e = best
        path = c[s:e + 1]
        ten = np.flatnonzero(path >= 10 * path[0])
        moved = x / (px.raw[k[e], j] / px.raw[k[s], j])
        rows.append({"j": j, "symbol": px.sym[j], "t0": k[s], "t1": k[e], "start": px.dates[k[s]], "peak": px.dates[k[e]],
                     "x": x, "years": (px.dates[k[e]] - px.dates[k[s]]).days / 365.25, "price": px.raw[k[s], j],
                     "traded_cr": ahead[k[s], j] / 1e7, "below_high": c[s] / c[max(0, s - 756):s + 1].max() - 1,
                     "worst": (path / np.maximum.accumulate(path) - 1).min(), "to_10x": ten[0] / 250 if len(ten) else np.nan,
                     "since": c[-1] / c[e] - 1, "still": c[-1] / c[s], "bad": bool(moved > 300 or moved < .5 or x > 4000)})
    return pd.DataFrame(rows).sort_values("x", ascending=False).reset_index(drop=True)


# --------------------------------------------------------------------------- the signal, as the live scan computes it
def market_rung(px: Px) -> np.ndarray:
    import market_ladder as ml
    above, n = ml.above_200dma(pd.DataFrame(px.close, index=px.dates))
    px.breadth = above / n.clip(lower=1)
    return ml.frame(px.breadth, ml.config(), n)["state"].to_numpy()


def signals(px: Px) -> dict[str, np.ndarray]:
    """session x stock: rank (6-month strength), signal, dear (the same above Rs 200), leaders and live (the signal
    with the scan's own floor of Rs 2 crore a day)."""
    from bagger_lab import MIN_TURNOVER, SIG_ACCEL, SIG_PRICE, SIG_RS
    tv = pd.DataFrame(px.tv)
    tv60 = tv.rolling(60, min_periods=20).median()
    accel = (tv.rolling(20, min_periods=15).median() / tv.shift(20).rolling(120, min_periods=60).median()).to_numpy() >= SIG_ACCEL
    now = np.isfinite(px.close)
    fault = pd.DataFrame(np.nan_to_num(px.r1)).rolling(YEAR, min_periods=1).max().to_numpy() > JUMP
    base = now & (px.age >= 260) & (px.raw >= MIN_PRICE) & ~fault
    share = tv60.where(now & (tv60.to_numpy() > 0)).rank(axis=1, pct=True).to_numpy()
    r6 = np.full_like(px.close, np.nan)
    r6[126:] = px.fill[126:] / px.fill[:-126] - 1
    out = {}
    for name, pool in (("wide", base & (share > 1 - TOP_SHARE)), ("live", base & (tv60.to_numpy() >= MIN_TURNOVER))):
        rank = pd.DataFrame(np.where(pool, r6, np.nan)).rank(axis=1, pct=True).to_numpy("float32") * 100
        lead = pool & (rank >= SIG_RS)
        if name == "wide":
            out |= {"pool": pool, "rank": rank, "leaders": lead, "dear": lead & accel & (px.raw > SIG_PRICE)}
        out["signal" if name == "wide" else "live"] = lead & accel & (px.raw <= SIG_PRICE)
    return out


def first_days(m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(session, stock) of every first day after QUIET days without one."""
    seen = np.vstack([np.zeros((1, m.shape[1]), "int32"), m.cumsum(0, dtype="int32")])
    t = np.arange(len(m))
    return np.nonzero(m & (seen[t] == seen[np.maximum(0, t - QUIET)]))


def outcomes(px: Px, I, J, rung) -> pd.DataFrame:
    rows = []
    for i, j in zip(I, J):
        if i + 2 >= px.T:
            continue
        entry = px.close[i + 1, j] if np.isfinite(px.close[i + 1, j]) else px.fill[i, j]
        fault = np.flatnonzero(np.nan_to_num(px.r1[i + 2:, j]) > JUMP)
        x = px.close[i + 2:i + 2 + (fault[0] if len(fault) else px.T), j] / entry
        two, one = x[:TWO_YEARS - 1], x[:YEAR]
        ok = one[np.isfinite(one)]
        rows.append((i, j, px.year[i], rung[i], max(1.0, np.nanmax(two)) if np.isfinite(two).any() else 1.0,
                     max(1.0, np.nanmax(x)) if np.isfinite(x).any() else 1.0, ok.min() if len(ok) else 1.0,
                     ok[-1] - 1 if len(ok) else 0.0))
    return pd.DataFrame(rows, columns=["i", "j", "y", "rung", "best", "top", "low", "one_year"])


def score(d: pd.DataFrame) -> dict:
    if not len(d):
        return {"n": 0}
    r = lambda v: round(float(v), 3)                                                  # noqa: E731
    return {"n": int(len(d)), "x2": r((d.best >= 2).mean()), "x3": r((d.best >= 3).mean()), "x5": r((d.best >= 5).mean()),
            "fell30": r((d.low <= .7).mean()), "one_year": r(d.one_year.median()), "top10": r((d.top >= 10).mean())}


# --------------------------------------------------------------------------- 2. traits, every 21 sessions
def samples(px: Px, sig: dict, rung) -> pd.DataFrame:
    x = np.arange(90) - 44.5
    r1 = np.clip(px.r1 - 1, -.25, .25)
    spread = lambda q: (np.nanmax(q, 0) - np.nanmin(q, 0)) / np.nanmin(q, 0)          # noqa: E731
    out = []
    for i in range(280, px.T, STEP):
        J = np.flatnonzero(sig["pool"][i])
        if px.year[i] < 2001 or len(J) < 50:
            continue
        f, tv = px.fill[max(0, i - 1005):i + 1][:, J], px.tv[i - 139:i + 1][:, J]
        r, c, w = r1[i - 251:i + 1][:, J], f[-1], f[-252:]
        half, full = c / f[-127] - 1, c / f[-253] - 1
        sd6, sd12 = np.nanstd(r[-126:], 0), np.nanstd(r, 0)
        o = {"i": i, "j": J, "y": px.year[i], "rung": rung[i], "rank": sig["rank"][i, J]}
        o["near52"] = c / np.nanmax(w, 0)
        o["smooth"] = np.where(full > 0, (np.nansum(r > 0, 0) - np.nansum(r < 0, 0)) / np.isfinite(r).sum(0), np.nan)
        o["calm_month"] = -np.sort(np.nan_to_num(r[-21:]), 0)[-5:].mean(0)
        o["lowvol"], o["mom12_1"], o["nse_mom"] = -sd6, f[-22] / f[-253] - 1, (half / sd6 + full / sd12) / 2
        y = np.log(f[-90:])
        b = (x[:, None] * (y - y.mean(0))).sum(0) / (x ** 2).sum()
        o["trend"] = (np.exp(b * 250) - 1) * b ** 2 * (x ** 2).sum() / ((y - y.mean(0)) ** 2).sum(0)
        m = np.nanmean(r, 1)
        a, q = m[:-21] - m[:-21].mean(), r[:-21]
        own = q - np.nansum((q - np.nanmean(q, 0)) * a[:, None], 0) / (a ** 2).sum() * m[:-21, None]
        o["resid_mom"] = np.nansum(own, 0) / np.nanstd(own, 0)
        down = m[-126:] < 0
        o["holds_up"] = np.nanmean(r[-126:][down] - m[-126:][down, None], 0)
        o["beaten"] = -(c / np.nanmax(f[-756:], 0)) if i >= 755 else np.nan
        if i >= 1006:
            high = pd.DataFrame(f).rolling(755, min_periods=400).max().shift(1).to_numpy()[-251:]
            new = f[-251:] > high
            o["base_break"] = (new[-21:].any(0) & ~new[:-21].any(0)).astype(float)
        else:
            o["base_break"] = np.nan
        o["tight"] = -spread(f[-20:]) / spread(f[-120:])
        o["speed_up"] = c / f[-64] - f[-64] / f[-127]
        usual = np.repeat(np.stack([np.median(tv[k - 60:k], 0) for k in range(77, 140, 7)]), 7, 0)
        o["jump"] = np.max(np.where(tv[-63:] >= 5 * np.maximum(usual, 1), np.nan_to_num(r[-63:]), 0), 0)
        o["small_tv"], o["lowprice"] = -np.median(tv[-60:], 0), (px.raw[i, J] <= 200).astype(float)
        o["accel"] = np.median(tv[-20:], 0) / np.maximum(np.median(tv[:120], 0), 1)
        if i + TWO_YEARS < px.T:
            entry = np.where(np.isfinite(px.close[i + 1, J]), px.close[i + 1, J], c)
            z = px.close[i + 2:i + 1 + TWO_YEARS][:, J] / entry
            fault = np.nanmax(px.r1[i + 2:i + 1 + TWO_YEARS][:, J], 0) > JUMP
            o["best"] = np.where(fault, np.nan, np.fmax(np.nanmax(z, 0), 1.0))
            o["low"] = np.fmin(np.nanmin(z[:YEAR], 0), 1.0)
        out.append(pd.DataFrame(o))
    return pd.concat(out, ignore_index=True)


def by_year(d: pd.DataFrame, mask, hit: str, rounds: int = 2000) -> dict:
    """Gap of the marked rows against the others of the same calendar year, and how sure its sign is."""
    a = (pd.DataFrame({"y": d["y"].to_numpy(), "m": np.asarray(mask, bool), "h": d[hit].to_numpy(float)})
         .groupby(["y", "m"])["h"].agg(["sum", "size"]).unstack(fill_value=0))
    n1, n0, s1, s0 = (a[(k, b)].to_numpy(float) for k, b in (("size", True), ("size", False), ("sum", True), ("sum", False)))
    k = (n1 > 0) & (n0 > 0)
    return _sure((n1 * n0 / (n1 + n0))[k], (s1[k] / n1[k] - s0[k] / n0[k]), rounds)


def _sure(weight: np.ndarray, gap: np.ndarray, rounds: int = 2000) -> dict:
    p = np.random.default_rng(7).integers(0, len(weight), (rounds, len(weight)))
    b = (weight[p] * gap[p]).sum(1) / weight[p].sum(1)
    return {"gap": round(float((weight * gap).sum() / weight.sum()), 4), "years_up": int((gap > 0).sum()), "years": int(len(gap)),
            "sure": round(float(max((b > 0).mean(), (b < 0).mean())), 3)}


def trait_table(S: pd.DataFrame) -> list[dict]:
    """The fifth of stocks with the most of each trait against the other four fifths of the same day."""
    S = S[S["best"].notna()]
    S = S.assign(h3=(S["best"] >= 3) * 1.0, fell=(S["low"] <= .7) * 1.0)
    rows = []
    for key, (name, who, yes) in TRAITS.items():
        row = {"key": key, "name": name, "who": who}
        for pool, P in (("all", S), ("leaders", S[S["rank"] >= 90])):
            res = {}
            for era, (lo, hi) in ERAS.items():
                d = P[P["y"].between(lo, hi) & P[key].notna()]
                top = d[key] > 0 if yes else d.groupby("i")[key].rank(pct=True) > .8
                one = {}
                for h in ("h3", "fell"):
                    rest = d[h].where(~top).groupby(d["i"]).transform("mean")
                    g = (d[h] - rest)[top].dropna().groupby(d["y"]).agg(["mean", "size"])
                    one[h] = _sure(g["size"].to_numpy(float), g["mean"].to_numpy())
                    one[h + "_share"] = [round(float(d.loc[top, h].mean()), 3), round(float(rest[top].mean()), 3)]
                res[era] = one
            a, b = (res[e]["h3"] for e in ERAS)
            ok = a["gap"] * b["gap"] > 0 and min(a["sure"], b["sure"]) >= .95
            row[pool] = {**res, "passed": (1 if a["gap"] > 0 else -1) if ok else 0}
        rows.append(row)
    return rows


# --------------------------------------------------------------------------- industry, and what luck could do
def industry(px: Px, sig: dict, E: pd.DataFrame, cut: float = 55.0, rounds: int = 120) -> dict:
    """First signal days in a strong industry (average rank of the other stocks in it, leader_score's measure) against
    the rest, and the same after handing the industry names out at random. Names exist for companies alive today."""
    from leader_score import labels
    lab = labels()
    if lab.empty:
        return {}
    codes = [pd.factorize(lab[c].reindex(px.sym).to_numpy(object))[0] for c in ("broad_industry", "sector")]
    have = np.flatnonzero(codes[0] >= 0)
    E = E[codes[0][E["j"]] >= 0].assign(h3=lambda d: (d["best"] >= 3) * 1.0).reset_index(drop=True)
    I, J = E["i"].to_numpy(), E["j"].to_numpy()
    rank, on = np.nan_to_num(sig["rank"][np.unique(I)]), np.isfinite(sig["rank"][np.unique(I)])
    day = np.searchsorted(np.unique(I), I)

    def strength(cs):
        parts = []
        for c in cs:
            total = np.stack([np.bincount(c[have], r[have], minlength=c.max() + 1) for r in rank])
            n = np.stack([np.bincount(c[have], o[have], minlength=c.max() + 1) for o in on])
            others = n[day, c[J]] - on[day, J]
            parts.append(np.where(others >= 4, (total[day, c[J]] - rank[day, J]) / np.maximum(others, 1), np.nan))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return np.nanmean(parts, 0)

    real, rng, out = strength(codes), np.random.default_rng(11), {}
    shuffled = []
    for _ in range(rounds):
        c2 = [c.copy() for c in codes]
        p = rng.permutation(have)
        for a, c in zip(c2, codes):
            a[have] = c[p]
        shuffled.append(strength(c2))
    for era, (lo, hi) in ERAS.items():
        m = E["y"].between(lo, hi).to_numpy() & np.isfinite(real)
        d, s = E[m], real[m] >= cut
        g = by_year(d, s, "h3")
        luck = [by_year(d, v[m] >= np.nanquantile(v[m], 1 - s.mean()), "h3", 1)["gap"] for v in shuffled]
        out[era] = {"strong": score(d[s]), "rest": score(d[~s]), **g, "luck": round(float((np.array(luck) >= g["gap"]).mean()), 3),
                    "named": round(float(len(E[E["y"].between(lo, hi)]) / max(1, (E["y"].between(lo, hi)).sum())), 2)}
    return out


# --------------------------------------------------------------------------- quant-fund styles, and holding on
def fund_styles(px: Px, S: pd.DataFrame) -> list[dict]:
    """Twenty stocks refreshed every 21 sessions at 0.5% a side, always invested and with the market rule of the Bull
    Start page (out after five closes with breadth under 45%, back after five above)."""
    last = pd.DataFrame(px.close).ffill().to_numpy("float32")
    days = np.sort(S["i"].unique())
    after = dict(zip(days[:-1], days[1:]))
    b = px.breadth.reset_index(drop=True)
    up, down = (b.rolling(5).min() >= .45).to_numpy(), (b.rolling(5).max() < .45).to_numpy()
    on, state = np.ones(px.T, bool), True
    for t in range(px.T):
        state = True if up[t] else False if down[t] else state
        on[t] = state
    fwd = np.full(len(S), np.nan)
    for i, g in S.groupby("i").indices.items():
        if i in after:
            J, e = S["j"].to_numpy()[g], min(after[i] + 1, px.T - 1)
            buy = np.where(np.isfinite(px.close[i + 1, J]), px.close[i + 1, J], last[i, J])
            fault = (np.nan_to_num(px.r1[i + 2:e + 1][:, J]) > JUMP).any(0)
            fwd[g] = np.where(fault, 0, last[e, J] / buy - 1)
    S = S.assign(fwd=fwd)
    k = {c: S.groupby("i")[c].rank(pct=True) for c in ("mom12_1", "nse_mom", "trend", "resid_mom", "near52", "lowvol", "small_tv")}
    styles = {"Every stock, equal amounts": None, "Strong past year (AQR style)": k["mom12_1"],
              "Return for the risk (Nifty Momentum style)": k["nse_mom"], "Straight trends (Clenow)": k["trend"],
              "Own strength (Robeco)": k["resid_mom"], "Near the one-year high": k["near52"], "Low volatility": k["lowvol"],
              "Strong year and low volatility": k["mom12_1"] + k["lowvol"], "Strong year and small": k["mom12_1"] + k["small_tv"]}
    by = {i: g for i, g in S.groupby("i")}

    def run(rank, lo, hi, gate):
        held, eq, curve = {}, 1.0, []
        for i in days:
            if not lo <= px.year[i] <= hi or i not in after:
                continue
            g = by[i]
            if gate and not on[i]:
                w = {}
            else:
                pick = g["j"] if rank is None else g.loc[rank[g.index].dropna().nlargest(20).index, "j"]
                w = dict.fromkeys(pick, 1 / len(pick))
            move = dict(zip(g["j"], np.nan_to_num(g["fwd"])))
            cost = .005 * sum(abs(w.get(j, 0) - held.get(j, 0)) for j in {*w, *held})
            r = sum(v * move[j] for j, v in w.items())
            eq *= (1 - cost) * (1 + r)
            held = {j: v * (1 + move[j]) / (1 + r) for j, v in w.items()}
            curve.append(eq)
        c = np.array(curve)
        return {"year": round(float(c[-1] ** (250 / STEP / len(c)) - 1), 3),
                "fall": round(float((c / np.maximum.accumulate(c) - 1).min()), 3)}

    spans = {"2001-13": (2001, 2013), "2014-26": (2014, 2026)}
    return [{"style": n, **{e: {"in": run(r, *s, False), "rule": run(r, *s, True)} for e, s in spans.items()}} for n, r in styles.items()]


def holding(px: Px, sig: dict, G: pd.DataFrame) -> dict:
    """The 100x stocks that gave our signal: what was left, and what a stop below the highest close would have kept."""
    G = G[~G["bad"] & (G["x"] >= 100)]
    rows = []
    for e in G.itertuples():
        k = np.flatnonzero(sig["signal"][e.t0:e.t1, e.j])
        if not len(k):
            continue
        i = e.t0 + k[0]
        x = px.fill[i + 1:e.t1 + 1, e.j] / px.fill[i, e.j]
        x = x[np.isfinite(x)]
        top = np.maximum(np.maximum.accumulate(x), 1)
        out = [x[h[0]] if len(h) else x[-1] for h in (np.flatnonzero(x <= (1 - s) * top) for s in (.25, .5))]
        rows.append((k[0] / 250, px.fill[i, e.j] / px.fill[e.t0, e.j], x[-1], *out, (x / top - 1).min()))
    d = pd.DataFrame(rows, columns=["wait", "up", "left", "stop25", "stop50", "worst"])
    r = lambda v, n=1: round(float(v), n)                                             # noqa: E731
    return {"giants": int(len(G)), "signalled": int(len(d)), "wait_years": r(d.wait.median()), "already_up": r(d.up.median()),
            "left": r(d.left.median(), 0), "still_100x": int((d.left >= 100).sum()), "halved": r((d.worst <= -.5).mean(), 2),
            "stop25": r(d.stop25.median(), 2), "stop50": r(d.stop50.median(), 2),
            "stop50_10x": int((d.stop50 >= 10).sum()), "stop25_10x": int((d.stop25 >= 10).sum())}


# --------------------------------------------------------------------------- put together
def run(rebuild: bool = False) -> dict:
    warnings.filterwarnings("ignore")
    t0, say = time.time(), lambda s: print(f"  {time.time() - t0:5.0f}s  {s}", flush=True)
    px = Px(rebuild)
    say(f"prices: {px.T} sessions, {px.N} stocks")
    G = giants(px)
    sig, rung = signals(px), market_rung(px)
    say("signals")
    S = samples(px, sig, rung)
    say("traits")
    bad = set(G.loc[G["bad"], "j"])
    groups = {k: outcomes(px, *first_days(sig[k]), rung) for k in ("signal", "dear", "leaders", "live")}
    groups = {k: d[~d["j"].isin(bad)] for k, d in groups.items()}
    E = groups["signal"]
    say("outcomes")
    known = S[S["best"].notna()]
    any_ = lambda d: {"n": int(len(d)), "x2": round(float((d.best >= 2).mean()), 3), "x3": round(float((d.best >= 3).mean()), 3),   # noqa: E731
                      "x5": round(float((d.best >= 5).mean()), 3), "fell30": round(float((d.low <= .7).mean()), 3)}
    eras = {}
    for era, (lo, hi) in ERAS.items():
        cut = lambda d: d[d["y"].between(lo, hi)]                                     # noqa: E731, B023
        e, a = cut(E), cut(known)
        e = e.assign(h3=(e.best >= 3) * 1.0)
        eras[era] = {"any": any_(a), **{k: score(cut(d)) for k, d in groups.items()},
                     "market": {n: {"signal": score(e[e.rung.isin(r)]), "any": any_(a[a.rung.isin(r)])}
                                for n, r in (("early", EARLY), ("confirmed", CONFIRMED), ("late", LATE))},
                     "not_late": by_year(e, ~e.rung.isin(LATE), "h3"),
                     "early_v_confirmed": by_year(e[~e.rung.isin(LATE)], e[~e.rung.isin(LATE)].rung.isin(EARLY), "h3")}
    good = G[~G["bad"]]
    top = good[good["x"] >= 100]
    q = lambda c, n=1: [round(float(v), n) for v in top[c].quantile([.1, .5, .9])]    # noqa: E731
    out = {"as_of": str(px.dates[-1].date()), "from": str(px.dates[0].date()), "stocks": int((px.age[-1] >= 260).sum()),
           "giants": {"n": int(len(top)), "still": int((top.still >= 100).sum()), "lost80": int((top.since <= -.8).sum()),
                      "under10y": int((top.years < 10).sum()), "years": q("years"), "worst": q("worst", 2), "price": q("price", 0),
                      "to_10x": q("to_10x"), "beaten": round(float((top.below_high <= -.5).mean()), 2),
                      "cheap": round(float((top.price <= 200).mean()), 2),
                      "started": {n: int(top.start.dt.year.between(*s).sum()) for n, s in
                                  (("2000-03", (2000, 2003)), ("2004-08", (2004, 2008)), ("2009", (2009, 2009)), ("2010-19", (2010, 2019)), ("2020-26", (2020, 2026)))},
                      "steps": [{"x": x, "n": int((good.x >= x).sum()), "still": int((good.x.ge(x) & good.still.ge(x)).sum()),
                                 "years": round(float(good.years[good.x >= x].median()), 1), "worst": round(float(good.worst[good.x >= x].median()), 2)}
                                for x in (10, 20, 50, 100)],
                      "list": [{"symbol": r.symbol, "start": str(r.start.date()), "peak": str(r.peak.date()), "x": round(r.x), "years": round(r.years, 1),
                                "price": round(float(r.price), 1), "worst": round(float(r.worst), 2), "since": round(float(r.since), 2)} for r in top.itertuples()]},
           "holding": holding(px, sig, G), "eras": eras,
           "years": [{"y": int(y), "x3": round(float((d.best >= 3).mean()), 3)} for y, d in known.groupby("y")],
           "traits": trait_table(S)}
    say("trait table")
    out["industry"] = industry(px, sig, E)
    say("industry")
    out["funds"] = fund_styles(px, S)
    say("fund styles")
    OUT_JSON.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    write_md(out)
    return out


def write_md(o: dict) -> None:
    pc = lambda v, s=False: f"{v * 100:{'+' if s else ''}.0f}%"                       # noqa: E731
    g, h = o["giants"], o["holding"]
    L = ["# Winner lab: the biggest winners of 2000-2026, with the losers left in", "",
         f"Written by `bear_reversal/winner_lab.py`. Prices {o['from']} to {o['as_of']}. Method and sources: `docs/WINNERS_2026-12-27.md`.", "",
         "## 100x stocks", "",
         f"{g['n']} stocks rose 100x from a buyable low to a later high. {g['still']} are still at 100x, {g['lost80']} lost 80% or more from the top, "
         f"{g['under10y']} did it in under ten years. The middle one took {g['years'][1]} years and fell {pc(-g['worst'][1])} on the way.", "",
         "| Rise | Stocks | Still there | Middle years | Middle worst fall |", "|---|---:|---:|---:|---:|",
         *[f"| {s['x']}x | {s['n']} | {s['still']} | {s['years']} | {pc(s['worst'])} |" for s in g["steps"]], "",
         f"Runs began in: {', '.join(f'{k}: {v}' for k, v in g['started'].items())}.", "",
         f"Our signal fired in {h['signalled']} of the {h['giants']}, {h['wait_years']} years after the low and {h['already_up']}x up, with {h['left']:.0f}x left (middle). "
         f"{pc(h['halved'])} of them halved on the way. A stop 25% below the highest close kept {h['stop25']}x, 50% below kept {h['stop50']}x (middle).", "",
         "## Our signal on both halves", "",
         "| Period | Group | Cases | Doubled | 3x | 5x | Fell 30% in a year |", "|---|---|---:|---:|---:|---:|---:|"]
    for era, d in o["eras"].items():
        rows = [("Any stock, any month", d["any"]), ("Leaders (top 10% on 6 months)", d["leaders"]), ("**Next Bull signal**", d["signal"]),
                ("Same, live floor of Rs 2 crore a day", d["live"]), ("Same signal above Rs 200", d["dear"])]
        rows += [(f"Signal, market {n}", d["market"][n]["signal"]) for n in ("early", "confirmed", "late")]
        rows += [(f"Any stock, market {n}", d["market"][n]["any"]) for n in ("early", "confirmed", "late")]
        L += [f"| {era} | {n} | {s['n']:,} | {pc(s['x2'])} | {pc(s['x3'])} | {pc(s['x5'])} | {pc(s['fell30'])} |" for n, s in rows if s["n"]]
    gap = lambda x: f"{x['gap'] * 100:+.1f} ({x['sure']:.0%})"                        # noqa: E731
    L += ["", "Market early = washout or attempt, confirmed = prove it or confirmed, late = mature bull or neutral.", "",
          "| Same-year gap in 3x, points (how sure) | " + " | ".join(o["eras"]) + " |", "|---|---|---|",
          "| Signals outside a late market against the rest | " + " | ".join(gap(d["not_late"]) for d in o["eras"].values()) + " |",
          "| Early signals against confirmed ones | " + " | ".join(gap(d["early_v_confirmed"]) for d in o["eras"].values()) + " |", "",
          "## Share of stocks that tripled within two years, by year of purchase", "",
          "| " + " | ".join(str(y["y"]) for y in o["years"]) + " |", "|" + "---|" * len(o["years"]), "| " + " | ".join(pc(y["x3"]) for y in o["years"]) + " |", "",
          "## Traits", "", "Gap in the share that tripled, in points: the fifth with the most of the trait against the rest of the same day (how sure). "
          "Passed = same sign and 95% sure in both halves.", "",
          "| Trait | Source | All, 2001-13 | All, 2014-24 | Passed | Leaders, 2001-13 | Leaders, 2014-24 | Passed | Fell 30%, all |", "|---|---|---|---|---|---|---|---|---|"]
    word = {1: "yes, helps", -1: "yes, hurts", 0: ""}
    for t in o["traits"]:
        a, b = t["all"], t["leaders"]
        L.append(f"| {t['name']} | {t['who']} | " + " | ".join(gap(a[e]["h3"]) for e in ERAS) + f" | {word[a['passed']]} | "
                 + " | ".join(gap(b[e]["h3"]) for e in ERAS) + f" | {word[b['passed']]} | " + " / ".join(f"{a[e]['fell']['gap'] * 100:+.0f}" for e in ERAS) + " |")
    if o["industry"]:
        L += ["", "## Strong industry (average rank of its other stocks 55 or more), signals only", "",
              "| Period | Strong: tripled | Rest: tripled | Same-year gap | Random industry names did as well |", "|---|---|---|---|---|"]
        L += [f"| {e} | {pc(d['strong']['x3'])} of {d['strong']['n']} | {pc(d['rest']['x3'])} of {d['rest']['n']} | {gap(d)} | {pc(d['luck'])} |" for e, d in o["industry"].items()]
        L += ["", "Industry names exist only for companies alive today, which flatters both columns of 2001-13."]
    L += ["", "## Quant-fund styles", "", "Twenty stocks, refreshed monthly, 0.5% cost a side. A year / worst fall. The market rule is out after five closes with breadth under 45%, back after five above.", "",
          "| Style | 2001-13 | with the market rule | 2014-26 | with the market rule |", "|---|---|---|---|---|"]
    L += [f"| {f['style']} | " + " | ".join(f"{pc(f[e][k]['year'])} / {pc(f[e][k]['fall'])}" for e in ("2001-13", "2014-26") for k in ("in", "rule")) + " |" for f in o["funds"]]
    L += ["", "## All 100x runs", "", "| Stock | Low | High | Rise | Years | Price at the low | Worst fall on the way | Since the high |", "|---|---|---|---:|---:|---:|---:|---:|"]
    L += [f"| {r['symbol']} | {r['start']} | {r['peak']} | {r['x']}x | {r['years']} | {r['price']} | {pc(r['worst'])} | {pc(r['since'], True)} |" for r in g["list"]]
    OUT_MD.write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    run("--rebuild" in sys.argv)
    print(f"-> {OUT_JSON}\n-> {OUT_MD}")
