"""The 100x study (winner_lab.py) on small made-up prices."""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent.parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import winner_lab as wl                                                     # noqa: E402


def _px(*cols):
    c = np.array(cols, "float32").T
    r1 = np.full_like(c, np.nan)
    r1[1:] = c[1:] / c[:-1]
    dates = pd.bdate_range("2001-01-01", periods=len(c))
    return SimpleNamespace(close=c, raw=c.copy(), tv=np.full_like(c, 5e6), fill=c, r1=r1, dates=dates, T=c.shape[0], N=c.shape[1],
                           sym=np.array([f"S{j}" for j in range(c.shape[1])]), year=dates.year.to_numpy())


def test_a_giant_is_low_to_a_later_high_and_never_across_a_data_fault():
    up = np.r_[np.linspace(20, 10, 100), np.geomspace(10, 1500, 300), np.linspace(1500, 300, 100)]     # falls, rises 150x, falls
    fault = np.r_[np.full(250, 10.0), np.full(250, 2000.0)]                                             # a jump no market made
    down = np.linspace(1500, 10, 500)                                                                  # high first: no rise
    G = wl.giants(_px(up, fault, down))
    assert list(G["symbol"]) == ["S0"]
    g = G.iloc[0]
    assert round(g.x) == 150 and g.price == 10 and not g.bad and round(g.since, 1) == -.8 and round(g.below_high, 1) == -.5
    assert abs(g.worst) < 1e-6                                                                          # the fall came after the top


def test_a_rise_the_share_count_cannot_explain_is_marked_bad():
    px = _px(np.geomspace(10, 1500, 400))
    px.raw = np.full_like(px.raw, 10)
    px.raw[-1] = 10 * 150 / 400                                                                         # adjusted 150x, quoted 0.375x
    assert wl.giants(px)["bad"].tolist() == [True]


def test_a_signal_counts_once_until_60_quiet_days():
    m = np.zeros((300, 1), bool)
    m[[10, 11, 40, 101, 161, 230]] = True
    I, J = wl.first_days(m)
    assert I.tolist() == [10, 101, 230] and set(J) == {0}        # 40 is 30 days after one, 161 exactly 60, 230 is 69


def test_outcomes_start_from_the_next_close_and_stop_at_a_fault():
    x = np.r_[np.full(10, 10.0), 20, np.linspace(20, 12, 50), np.linspace(12, 60, 300)]
    y = np.r_[np.full(12, 10.0), 30, np.full(348, 300.0)]                                              # 3x in a day, then 10x
    px = _px(x, y)
    d = wl.outcomes(px, [9, 9], [0, 1], np.array(["ATTEMPT"] * px.T, object))
    assert d["rung"].tolist() == ["ATTEMPT"] * 2
    a, b = d.iloc[0], d.iloc[1]
    assert round(a.best, 2) == 3 and round(a.low, 2) == .6 and b.best == 1 and b.top == 1
    assert wl.score(d)["x3"] == .5 and wl.score(d.iloc[:0]) == {"n": 0}


def test_the_gap_is_inside_each_year():
    d = pd.DataFrame({"y": [2001] * 100 + [2002] * 100, "h": np.r_[np.ones(100), np.zeros(100)]})
    mark = np.r_[np.ones(80), np.zeros(20), np.ones(20), np.zeros(80)].astype(bool)
    g = wl.by_year(d, mark, "h")
    assert g["gap"] == 0 and g["years"] == 2                                                            # the year did it, not the mark
    d["h"] = mark.astype(float)
    g = wl.by_year(d, mark, "h")
    assert g["gap"] == 1 and g["sure"] == 1 and g["years_up"] == 2


def test_a_trait_passes_only_when_both_periods_agree(monkeypatch):
    rng = np.random.default_rng(1)
    rows = []
    for y in range(2001, 2025):
        good, flips = rng.random(500), rng.random(500)
        p = .2 + .3 * (good > .8) + (.2 if y <= 2013 else -.2) * (flips > .8)
        rows.append(pd.DataFrame({"i": y, "y": y, "rank": 50.0, "small_tv": good, "mom12_1": flips,
                                  "best": np.where(rng.random(500) < p, 4.0, 1.0), "low": 1.0}))
    S = pd.concat(rows, ignore_index=True)
    S.loc[S.index % 2 == 0, "rank"] = 95.0
    monkeypatch.setattr(wl, "TRAITS", {k: wl.TRAITS[k] for k in ("small_tv", "mom12_1")})
    t = {r["key"]: r for r in wl.trait_table(S)}
    assert t["small_tv"]["all"]["passed"] == 1 and t["mom12_1"]["all"]["passed"] == 0
    assert t["mom12_1"]["all"]["2001-13"]["h3"]["gap"] > 0 > t["mom12_1"]["all"]["2014-24"]["h3"]["gap"]
