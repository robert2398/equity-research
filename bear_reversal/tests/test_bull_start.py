"""Start signal (market_ladder.start_frame), the one breadth number and the tracker, on synthetic data."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bull_start as bs                         # noqa: E402
import market_ladder as ml                      # noqa: E402

CFG = {**ml.DEFAULTS, "size": dict(ml.DEFAULTS["size"]), "window": 60}


def _frame(values, stocks=1000):
    ix = pd.bdate_range("2020-01-01", periods=len(values))
    return ml.frame(pd.Series(values, index=ix, dtype=float), CFG, pd.Series(stocks, index=ix))


def _signals(values):
    return list(ml.start_frame(_frame(values), CFG)["signal"])


def test_the_yardstick_counts_only_days_with_a_full_year_behind_them():
    ix = pd.Series(1.001 ** np.arange(400), index=pd.bdate_range("2020-01-01", periods=400))
    e = bs.every_day(ix, ix.index)
    assert e["days"] == 400 and e["worked"] == 1 and e["worst"] == 0             # +29% a year, every day
    assert abs(e["m12"] - (1.001 ** 252 - 1)) < 1e-4 and abs(e["m6"] - (1.001 ** 126 - 1)) < 1e-4


def test_a_line_counts_only_after_five_sessions_in_a_row():
    s = _signals([0.30] + [0.46] * 4 + [0.44] + [0.46] * 5)
    assert s[:10] == ["NOT YET"] * 10 and s[10] == "GET READY"       # the dip restarted the count
    s = _signals([0.30] + [0.62] * 5)
    assert s[4] == "NOT YET" and s[5] == "START CONFIRMED"


def test_get_ready_ends_after_five_sessions_under_the_line_or_at_a_washout():
    s = _signals([0.30] + [0.46] * 5 + [0.44] * 5)
    assert s[5:10] == ["GET READY"] * 5 and s[10] == "NOT YET"
    assert _signals([0.30] + [0.46] * 5 + [0.34])[-1] == "NOT YET"


def test_a_confirmed_start_survives_a_dip_but_not_a_new_washout():
    up = [0.30] + [0.62] * 5
    assert set(_signals(up + [0.40] * 20)[5:]) == {"START CONFIRMED"}
    assert _signals(up + [0.40] * 3 + [0.33])[-1] == "NOT YET"
    legs = ml.start_frame(_frame(up + [0.40] * 3 + [0.33, 0.32] + [0.46] * 5), CFG)["leg"]
    assert legs.iloc[5] == 1 and legs.iloc[-1] == 2 and legs.nunique() == 2      # one new leg, not one per day


def test_no_start_without_a_washout_before_it():
    assert set(_signals([0.50] + [0.75] * 30)) == {"NOT YET"}
    # the washout has left the window: the same breadth is no longer a start
    f = _frame([0.30] + [0.50] * 58 + [0.62] * 30)
    s = ml.start_frame(f, CFG)
    assert s["signal"].iloc[-1] == "NOT YET" and s["leg"].iloc[-1] == 0
    assert "no new start to wait for" in ml.start_status(f, CFG)["text"]


def test_signal_uses_only_the_past():
    rng = np.random.default_rng(3)
    v = np.clip(0.45 + np.cumsum(rng.normal(0, .03, 300)), .05, .9)
    full = ml.start_frame(_frame(v), CFG)
    for k in (80, 150, 220):
        pd.testing.assert_frame_equal(ml.start_frame(_frame(v[:k]), CFG), full.iloc[:k], check_freq=False)


def test_status_says_what_is_missing_and_which_way_breadth_moves():
    lad = ml.summary(_frame([0.10] + [0.50] * 3 + list(np.linspace(0.44, 0.329, 25)), stocks=2333), CFG)
    st = lad["start"]
    assert (lad["stocks"], lad["trend"], lad["headline"]) == (2333, "falling", "Recovery attempt, falling")
    assert (lad["peak"], lad["peak_date"]) == (0.5, "2020-01-02")
    assert (st["signal"], st["ready"]["gap_pp"], st["ready"]["stocks_short"]) == ("NOT YET", 12.1, 283)
    assert st["confirmed"]["gap_pp"] == 27.1 and st["alert"] is None
    assert "12.1 points to go, about 283 more stocks" in st["text"]


def test_alert_counts_the_days_then_reports_the_signal_then_goes_away():
    alert = lambda v: ml.start_status(_frame(v), CFG)["alert"]
    assert "day 2 of the 5" in alert([0.30, 0.40, 0.46, 0.47])["text"]
    on = [0.30, 0.40] + [0.47] * 5
    assert alert(on)["text"].startswith("Get ready: breadth held 45%")
    assert alert(on + [0.47] * 4) and alert(on + [0.47] * 5) is None
    assert "above 60%: day 1" in alert(on + [0.61])["text"]
    assert alert(on + [0.61] * 5)["text"].startswith("The bull start is confirmed")
    lost = alert(on + [0.40] * 5)
    assert lost["tone"] == "warn" and "ended" in lost["text"]


def test_the_plain_guide_says_one_thing_at_every_stage():
    g = lambda v: ml.start_status(_frame(v), CFG)["guide"]
    low, ready, full = [0.30], [0.46] * 5, [0.62] * 5
    assert (g(low)["step"], g(low)["title"]) == ("wait", "No start yet: make your list")
    assert g(low + [0.46] * 2)["title"] == "Day 2 of 5 above 45%"
    x = g(low + ready)
    assert x["step"] == "enter" and "Next: 5 closes in a row at 60%" in x["text"] and "8 Jan 2020" in x["text"]
    assert "2 of the 5 days" in g(low + ready + [0.61] * 2)["text"]
    assert "under 45% for 1 day." in g(low + ready + [0.44])["text"]
    assert g(low + full)["step"] == "full" and g(low + full + [0.44] * 4)["step"] == "full"
    assert g(low + full + [0.44] * 5)["title"].startswith("The run has faded")          # confirmed, but under 45% again
    assert "false start" in g(low + ready + [0.40] * 5)["text"]
    assert "false start" not in g(low + full + [0.30])["text"]                          # that one did confirm
    assert g([0.50] + [0.75] * 30)["step"] == "none"


def _panel(days=330, stocks=8):
    rng = np.random.default_rng(1)
    ix = pd.bdate_range("2019-01-01", periods=days)
    c = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, .02, (days, stocks)), axis=0)), index=ix,
                     columns=[f"K{i}" for i in range(stocks)])
    c.iloc[:200, 0] = np.nan                     # listed late: not counted until 160 closes exist
    c.iloc[-1, 1] = np.nan                       # did not trade today
    return c


def test_every_page_uses_the_same_200_day_number():
    from bagger_lab import Panel
    from breadth_history import breadth_frame
    c = _panel()
    w = {"symbol": pd.Series(c.columns, index=c.columns), "close": c, "close_raw": c, "turnover": c * 1e6, "deliv": c}
    p = Panel(w)
    above, n = ml.above_200dma(c)
    h = breadth_frame(c)
    assert n.iloc[-1] == 6 and (p.breadth_stocks == n).all()
    np.testing.assert_allclose(p.breadth200.iloc[200:], (above / n).iloc[200:])
    np.testing.assert_allclose(h["ma200"].iloc[200:], 100 * p.breadth200.iloc[200:])
    assert (h["n200"] == n).all()


def test_returns_after_a_signal():
    ix = pd.bdate_range("2020-01-01", periods=400)
    x = pd.Series(100.0, index=ix)
    x.iloc[50:] = 80.0
    x.iloc[100:] = 130.0
    r = bs.after(x, ix[0])
    assert (r["m6"], r["m12"], r["worst"], r["complete"]) == (0.3, 0.3, -0.2, True)
    late = bs.after(x, ix[350])
    assert late["m6"] is None and not late["complete"] and late["to_date"] == 0.0


def test_index_uses_yesterdays_members_and_drops_bad_prints():
    ix = pd.bdate_range("2015-01-01", periods=80)
    c = pd.DataFrame({"BIG": 100.0, "THIN": 100.0}, index=ix)
    c.iloc[-1] = [110.0, 200.0]
    tv = pd.DataFrame({"BIG": 5e7, "THIN": 1e5}, index=ix)
    assert bs.market_index(c, tv).iloc[-1] == pytest.approx(1.10)       # the thin stock is not held
    c.iloc[-1, 0] = 1000.0
    assert bs.market_index(c, tv).iloc[-1] == pytest.approx(1.0)


def test_one_row_per_recovery():
    v = [0.50] * 5 + [0.30, 0.20] + [0.47] * 6 + [0.62] * 6 + [0.30] + [0.47] * 6
    ix = pd.bdate_range("2020-01-01", periods=len(v))
    f = ml.frame(pd.Series(v, index=ix), CFG)
    rows = bs.recoveries(f, ml.start_frame(f, CFG), pd.Series(np.linspace(100, 120, len(v)), index=ix))
    assert [r["low"] for r in rows] == [0.20, 0.30]
    assert rows[0]["start"]["wait"] == 11 and rows[0]["ready"]["wait"] == 5 and rows[1]["start"] is None
