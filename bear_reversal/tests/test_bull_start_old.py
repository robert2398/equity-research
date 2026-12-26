"""The older price files (bull_start_old.py): following a stock through its names, and splits, without an ISIN."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bull_start as bs                         # noqa: E402
import bull_start_old as old                    # noqa: E402
from scanner.data.pit import back_adjust        # noqa: E402

D = pd.Timestamp


def _changes(*rows):
    return pd.DataFrame([(a, b, D(d)) for a, b, d in rows], columns=["old", "new", "date"])


def _names(rows, changes):
    s = pd.DataFrame(rows, columns=["symbol", "date"])
    return list(old.latest_symbol(s["symbol"], pd.to_datetime(s["date"]), changes))


def test_a_stock_is_followed_through_two_name_changes():
    ch = _changes(("AAA", "BBB", "2003-06-02"), ("BBB", "CCC", "2008-06-02"))
    assert _names([("AAA", "2003-05-30"), ("BBB", "2003-06-02"), ("BBB", "2008-05-30"), ("CCC", "2008-06-02")], ch) == ["CCC"] * 4


def test_a_symbol_given_to_another_company_later_stays_apart():
    ch = _changes(("AAA", "BBB", "2003-06-02"))
    assert _names([("AAA", "2003-05-30"), ("AAA", "2010-01-04"), ("ZZZ", "2003-05-30")], ch) == ["BBB", "AAA", "ZZZ"]


def test_a_later_change_of_the_new_name_is_not_applied_backwards():
    # BBB was another company's name until 2002; it became XXX before AAA took the name
    ch = _changes(("BBB", "XXX", "2002-01-01"), ("AAA", "BBB", "2003-06-02"))
    assert _names([("BBB", "2001-12-31"), ("AAA", "2003-05-30"), ("BBB", "2003-06-02")], ch) == ["XXX", "BBB", "BBB"]


def test_a_rename_and_a_split_leave_no_gap(monkeypatch):
    monkeypatch.setattr(old, "symbol_changes", lambda: _changes(("AAA", "BBB", "2003-01-06")))
    days = pd.bdate_range("2003-01-01", periods=8)                       # renamed on the 4th day, 1:2 split on the 6th
    close = [100, 100, 100, 100, 100, 50, 50, 50.0]
    raw = pd.DataFrame({"date": days, "symbol": ["AAA"] * 3 + ["BBB"] * 5, "series": "EQ", "isin": "", "open": close,
                        "high": close, "low": close, "close": close, "prevclose": [100, 100, 100, 100, 100, 100, 50, 50.0],
                        "volume": 1.0, "turnover": 1e6})
    fund = raw.assign(symbol="NIFTYBEES")
    adj = back_adjust(old.one_line_per_stock(pd.concat([raw, fund], ignore_index=True)))
    assert set(adj["key"]) == {"BBB"} and len(adj) == 8
    assert np.allclose(adj["close"], 50)


def _rows(close, open_=None, key="AAA"):
    days = pd.bdate_range("2003-01-01", periods=len(close))
    o = close if open_ is None else open_
    return pd.DataFrame({"date": days, "key": key, "open": o, "high": close, "low": close, "close": close,
                         "prevclose": [close[0], *close[:-1]], "volume": 1.0, "turnover": 1e6})


def test_an_unrecorded_split_and_bonus_is_found_but_a_crash_during_the_day_is_not():
    split = back_adjust(_rows([1500.0, 1500, 108, 108]))                 # 10:1 and 1:2 on one day: no standard ratio
    x = old.unrecorded(split)
    assert list(x["ex_date"]) == [pd.Timestamp("2003-01-03")] and abs(x["mult"].iloc[0] - 108 / 1500) < 1e-9
    fixed = back_adjust(_rows([1500.0, 1500, 108, 108]), x)
    assert np.allclose(fixed["close"], 108)
    crash = back_adjust(_rows([180.0, 180, 40, 40], open_=[180.0, 180, 178, 40]))        # Satyam, 7 Jan 2009
    assert old.unrecorded(crash).empty


def test_a_stock_on_two_lines_keeps_the_busier_line_of_the_month(monkeypatch):
    monkeypatch.setattr(old, "symbol_changes", lambda: _changes())
    eq, be = _rows([100.0] * 6).assign(series="EQ", turnover=[9, 1, 9, 9, 9, 9.0]), _rows([90.0] * 6).assign(series="BE", turnover=2.0)
    raw = pd.concat([eq, be], ignore_index=True).assign(symbol="AAA", isin="").drop(columns="key")
    out = old.one_line_per_stock(raw)
    assert set(out["series"]) == {"EQ"} and len(out) == 6


def test_index_of_the_most_traded_stocks():
    days = pd.bdate_range("2003-01-01", periods=120)
    close = pd.DataFrame({"big": 100 * 1.01 ** np.arange(120), "small": 100.0}, index=days)
    tv = pd.DataFrame({"big": 5e6, "small": 1e6}, index=days)
    grow = lambda **k: bs.market_index(close, tv, "2003-01-01", **k).iloc[-1]
    assert grow(top=1) > grow(top=2) > 1 and grow() == 1                 # neither trades Rs 1 crore a day
