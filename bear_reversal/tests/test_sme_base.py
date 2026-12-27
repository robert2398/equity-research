"""First or later base, and the run before it (sme_base.py)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sme_base as sb                             # noqa: E402


def _stock():
    """Lists at 100, falls to 50, breaks out at 110 on session 60, climbs to 200 by 80, rests, breaks out again on 150."""
    c = np.r_[100.0, np.linspace(99, 50, 29), np.full(30, 60.0), np.linspace(110, 200, 21), np.full(69, 160.0), 210.0, 205.0]
    tv = np.full(len(c), 1e6)
    tv[[60, 70, 80, 150]] = 3e6
    return c, tv


def test_a_base_is_first_later_or_the_same_move():
    c, tv = _stock()
    days = sb.breakout_days(c, tv)
    assert list(days) == [60, 70, 80, 150]        # new highs on ordinary volume do not count
    assert sb.describe(c, days, 60) == {"base": "first", "base_run": 1.0, "move_start": None}
    assert sb.describe(c, days, 60, listing=False)["base"] is None
    mid = sb.describe(c, days, 80)
    assert mid["base"] == "first" and mid["move_start"] == 60 and mid["base_run"] == round(c[70] / 50, 2)
    assert sb.describe(c, days, 150) == {"base": "later", "base_run": 4.0, "move_start": None}      # 200 from a low of 50


def test_nothing_after_the_signal_changes_what_it_says():
    c, tv = _stock()
    for t in sb.breakout_days(c, tv):
        cut = slice(0, t + 1)
        assert sb.describe(c, sb.breakout_days(c, tv), t) == sb.describe(c[cut], sb.breakout_days(c[cut], tv[cut]), t)


def test_the_reader_counts_a_stocks_own_sessions(monkeypatch):
    monkeypatch.setattr(sb, "listings", lambda: {"NEW"})
    c, tv = _stock()
    dates = pd.bdate_range("2025-01-01", periods=2 * len(c) + 1)
    own = np.arange(1, 2 * len(c), 2)             # trades every other day, and lists after the prices start
    close, traded = (pd.DataFrame(np.nan, index=dates, columns=["NEW", "RENAMED"]) for _ in range(2))
    close.iloc[own], traded.iloc[own] = c[:, None], tv[:, None]
    read = sb.reader({"close": close, "turnover": traded})
    assert read("NEW", own[80]) == {"base": "first", "base_run": sb.describe(c, [60, 70, 80], 80)["base_run"], "move_since": str(dates[own[60]].date())}
    assert read("RENAMED", own[60])["base"] is None and read("RENAMED", own[150])["base"] == "later"
    assert read("NEW", own[80] + 1) == {}         # it did not trade that day
    fired = pd.DataFrame(False, index=dates, columns=close.columns)
    fired.iloc[own[118], 0] = True                # a breakout of the scan itself keeps the move going
    assert sb.reader({"close": close, "turnover": traded}, fired)("NEW", own[150])["move_since"] == str(dates[own[60]].date())
