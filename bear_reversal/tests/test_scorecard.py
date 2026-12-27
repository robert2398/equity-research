"""Live scorecard: what is written down stays, and nothing is bought at a price that was already known."""
import json

import numpy as np
import pandas as pd
import pytest

import scorecard as sc

DAYS = pd.bdate_range("2026-12-28", periods=800)


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "STATE", tmp_path / "state" / "scorecard.json")
    monkeypatch.setattr(sc, "OUT", tmp_path / "ui" / "scorecard.json")


def _board(n, closes: dict, opens: dict | None = None, raw: dict | None = None):
    c = pd.DataFrame(closes, index=DAYS[:len(next(iter(closes.values())))], dtype=float).iloc[:n]
    o = pd.DataFrame(opens or closes, index=DAYS[:len(next(iter(closes.values())))], dtype=float).iloc[:n]
    r = pd.DataFrame(raw or closes, index=DAYS[:len(next(iter(closes.values())))], dtype=float).iloc[:n]
    return sc.Board(o, c, r, c.columns)


def _row(symbol, day=0, age=0, **k):
    return {"id": f"{symbol}:{DAYS[day].date()}", "symbol": symbol, "key": symbol, "board": "main", "grade": "A", "first_grade": "A",
            "first_date": str(DAYS[day].date()), "first_signal_age_sessions": age, "must_buy": False, **k}


FLAT = [100.0] * 30


def test_a_signal_counts_by_the_label_of_its_own_day():
    rows = [_row("MUST", must_buy=True), _row("ABOVE", must_above=True, above_200=True), _row("EARLY", must_early=True, age=20),
            _row("PLAIN"), _row("OLD", must_buy=True, age=21), _row("AHEAD", must_buy=True, age=-1),
            # leaving these out would flatter the record: they went wrong after they fired
            _row("XNOW", must_early=True, grade="X"), _row("FAILED", must_buy=True, failed=True),
            _row("SMALL", must_small=True, board="ipo", ipo_tier="R"), _row("BIG", must_small=False, board="sme"),
            _row("HELD", must_buy=True, status="BOUGHT")]                    # your own decision does not matter
    near = [_row("NEAR", must_early=True, above_200=True), _row("WEAK", must_early=False, above_200=True)]
    got = {r["symbol"]: g for g, r in sc.open_now({"rows": rows, "above_near": near})}
    assert got == {"MUST": "must", "ABOVE": "above", "EARLY": "early", "XNOW": "early", "FAILED": "must", "HELD": "must", "NEAR": "early",
                   "SMALL": "small"}


def test_a_signal_is_bought_at_the_first_open_after_it_was_written_down():
    close, opens = [100.0, 110, 120, 130, 90], [99.0, 105, np.nan, 125, 95]
    view = {"rows": [_row("AAA", must_buy=True)], "above_near": []}
    px = lambda n: {"M": _board(n, {"AAA": close}, {"AAA": opens}), "S": _board(n, {"ZZZ": close})}      # noqa: E731
    out = sc.run(view, px(2))
    assert out["added"] == ["AAA"] and out["rows"][0]["seen"] == str(DAYS[1].date()) and out["rows"][0]["buy_date"] is None
    assert out["groups"]["must"] == {**out["groups"]["must"], "n": 1, "bought": 0, "middle": None}
    assert sc.run(view, px(3))["rows"][0]["buy_date"] is None                                            # it did not trade at the open
    r = sc.run(view, px(5))["rows"][0]
    assert (r["buy_date"], r["buy_price"], r["sessions"]) == (str(DAYS[3].date()), 125, 2)
    assert r["ret"] == round(90 / 125 - 1, 4) and r["best"] == 1.04 and not r["fell30"]


def test_a_signal_stays_in_its_group_when_the_scans_change_their_mind():
    px = {"M": _board(3, {"AAA": FLAT, "BBB": FLAT}), "S": _board(3, {"ZZZ": FLAT})}
    sc.run({"rows": [_row("AAA", must_early=True)]}, px)
    first = sc.STATE.read_text(encoding="utf-8")
    for rows in ([_row("AAA", must_buy=True)], [_row("AAA", must_early=True, grade="X")], []):
        out = sc.run({"rows": rows}, px)
        assert out["added"] == [] and out["groups"]["early"]["n"] == 1 and out["groups"]["must"]["n"] == 0
        assert sc.STATE.read_text(encoding="utf-8") == first                                             # written once
    # the same breakout moved by a corrected price is not a second signal, a new one months later is
    out = sc.run({"rows": [_row("AAA", day=2, must_early=True), _row("AAA", day=60, must_buy=True), _row("BBB", day=2, must_early=True)]}, px)
    assert out["added"] == ["AAA", "BBB"] and out["groups"]["must"]["n"] == 1 and out["groups"]["early"]["n"] == 2


def test_a_damaged_record_is_never_started_over():
    sc.STATE.parent.mkdir(parents=True)
    px = {"M": _board(3, {"AAA": FLAT}), "S": _board(3, {"ZZZ": FLAT})}
    for bad in ('{"started": "2026-12-27", "signals": [', '{"started": "2026-12-27"}'):
        sc.STATE.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            sc.run({"rows": [_row("AAA", must_buy=True)]}, px)
        assert sc.STATE.read_text(encoding="utf-8") == bad


def test_splits_symbols_and_the_board_of_each_signal():
    # a 1:2 split after the buy: adjusted 50 was quoted 100, and a renamed key is found by its symbol
    b = {"M": _board(4, {"INE1": [50.0, 50, 60, 75]}, raw={"INE1": [100.0, 100, 60, 75]}), "S": _board(4, {"SMALL": [10.0, 10, 20, 30]})}
    b["M"].by_symbol = {"AAA": 0}
    sig = {"id": "AAA:x", "symbol": "AAA", "key": "NEW:AAA", "panel": "M", "seen": str(DAYS[0].date()), "group": "must"}
    r = sc.result(sig, b["M"])
    assert r["buy_price"] == 100 and r["ret"] == .5 and "key" not in r
    assert sc.result({**sig, "symbol": "GONE"}, b["M"])["buy_date"] is None
    view = {"rows": [_row("SMALL", board="ipo", key="IPO.SMALL", must_buy=True)]}
    state = sc.add_new([], view, {"M": b["M"], "S": _board(1, {"SMALL": [10.0, 10, 20, 30]})})
    assert state[0]["panel"] == "S" and sc.result(state[0], b["S"])["best_2y"] == 3


def test_the_middle_stock_leaves_funds_out_and_runs_over_the_same_days():
    c = pd.DataFrame({"A": [10.0, 10, 11], "B": [10.0, 10, 12], "C": [10.0, 10, np.nan], "GOLDBEES": [10.0, 10, 90]}, index=DAYS[:3])
    b = sc.Board(c, c, c, c.columns, [False, False, False, True])
    assert b.middle(1, 2) == pytest.approx(.1)                               # 1.1, 1.2 and C, which last traded at 1.0


def test_windows_are_two_years_for_a_rise_and_one_for_a_fall():
    x = np.full(800, 100.0)
    x[300], x[600], x[700] = 60, 250, 400                                    # falls 40% in year two, peaks in year three
    b = _board(800, {"A": x})
    r = sc.result({"symbol": "A", "key": "A", "seen": "2026-12-27", "group": "must"}, b)
    assert not r["fell30"] and r["best_2y"] == 1 and r["best"] == 4 and r["year"] == 0 and r["year_market"] == 0
    x[200] = 65
    x[400] = 210
    r = sc.result({"symbol": "A", "key": "A", "seen": "2026-12-27", "group": "must"}, _board(800, {"A": x}))
    s = sc.summary([r, {"buy_date": None}])
    assert (s["n"], s["bought"], s["x2"], s["x3"], s["fell30"], s["year_old"]) == (2, 1, 1, 0, 1, 1)
    young = sc.result({"symbol": "A", "key": "A", "seen": "2026-12-27", "group": "must"}, _board(251, {"A": x}))
    assert "year" not in young and sc.summary([young])["year_old"] == 0


def test_the_file_for_the_page_is_plain_json():
    px = {"M": _board(3, {"AAA": FLAT}), "S": _board(3, {"ZZZ": FLAT})}
    sc.run({"rows": [_row("AAA", must_buy=True)]}, px)
    d = json.loads(sc.OUT.read_text(encoding="utf-8"))
    assert set(d["groups"]) == set(sc.GROUPS) and d["judge_at"] == 20 and "NaN" not in sc.OUT.read_text(encoding="utf-8")
    assert sc.line(d) == "must 1 · small 0 · early 0 · above 0 · new: AAA"
