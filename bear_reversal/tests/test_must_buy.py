"""The must-buy label: rule edges, point-in-time company size, and its place in the ledger."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import must_buy as mb                           # noqa: E402
import signal_ledger as sl                      # noqa: E402

SMALL = {"size_cr": 150.0, "traded_cr": 0.05}


def test_small_sme_rule_edges():
    ep = {"board": "sme", **SMALL}
    assert mb.label(ep, "ATTEMPT")["must_buy"] and "₹150 crore" in mb.label(ep, "ATTEMPT")["must_why"]
    for change, word in (({"size_cr": 150.4}, "150.4"), ({"size_cr": None}, "not on file"),
                         ({"traded_cr": 0.049}, "a day"), ({"traded_cr": None}, "too little")):
        got = mb.label({**ep, **change}, "ATTEMPT")
        assert not got["must_buy"] and len(got["must_miss"]) == 1 and word in got["must_miss"][0]
    for rung in ("MATURE BULL", "NEUTRAL", "UNKNOWN", None):      # the ladder allows no new position
        assert not mb.label(ep, rung)["must_buy"]


def test_setups_that_can_never_qualify():
    for ep in ({"board": "sme", "migrant": True}, {"board": "sme", "repeat_signal": True},
               {"board": "sme", "low_promoter": True}, {"board": "bear"},
               {"board": "ipo", "ipo_board": "MAIN", "ipo_tier": "B"}):
        assert mb.label({**SMALL, **ep}, "CONFIRMED") == {"must_buy": False, "must_why": None, "must_miss": None}
    for tier in ("A", "H", "R"):
        assert mb.label({**SMALL, "board": "ipo", "ipo_board": "SME", "ipo_tier": tier}, "WASHOUT")["must_buy"]


def test_next_bull_rule_uses_the_first_day():
    ep = {"board": "main", "first_grade": "A", "first_leader": 70.0, "grade": "X", "leader_score": 10}
    assert mb.label(ep, "PROVE IT")["must_buy"] and mb.label(ep, "CONFIRMED")["must_buy"]
    assert "prove it" in mb.label(ep, "ATTEMPT")["must_miss"][0]
    assert mb.label({**ep, "first_leader": 69.9}, "PROVE IT")["must_miss"] == ["leader score 69, needs 70"]
    assert not mb.label({**ep, "first_grade": "B"}, "PROVE IT")["must_buy"]
    assert not mb.label({"board": "main", "grade": "A+", "leader_score": 90}, "PROVE IT")["must_buy"]   # old file


def test_company_size_is_point_in_time(tmp_path, monkeypatch):
    import ipo_data
    monkeypatch.setattr(ipo_data, "SME_MCAP", tmp_path)
    d = pd.bdate_range("2026-01-01", periods=6)
    # AAA splits 1:2 after session 2 (raw halves, adjusted does not); shares double with it
    raw = pd.DataFrame({"AAA": [100.0, 100, 100, 50, 50, 60], "NEW": [np.nan] * 6}, index=d)
    adj = pd.DataFrame({"AAA": [50.0, 50, 50, 50, 50, 60], "NEW": [np.nan] * 6}, index=d)
    pd.DataFrame({"date": [d[1]], "symbol": ["AAA"], "shares": [1e6]}).to_parquet(tmp_path / "20260102.parquet")
    pd.DataFrame({"date": [d[4]], "symbol": ["AAA"], "shares": [3e6]}).to_parquet(tmp_path / "20260107.parquet")
    f = mb.small_facts({"close": adj, "close_raw": raw, "turnover": raw * 1e5})
    got = [mb.fact(f, "size_cr", x, "AAA") for x in d]
    assert got[:4] == pytest.approx([10.0] * 4)                 # the first count covers day 0; the split changes nothing
    assert got[4] == pytest.approx(15.0) and got[5] == pytest.approx(18.0)     # new shares only from their own date
    assert mb.fact(f, "size_cr", d[5], "NEW") is None and mb.fact(f, "size_cr", d[5], "GONE") is None
    assert mb.fact(None, "size_cr", d[5], "AAA") is None and mb.fact(f, "size_cr", "2025-01-01", "AAA") is None
    row = {}
    mb.add_size(row, f, "AAA", d[3], "ATTEMPT", True)
    assert row == {"size_cr": 10.0, "must_ready": False}        # traded value needs five sessions
    mb.add_size(row, f, "AAA", d[5], "ATTEMPT", True)
    assert row["must_ready"]
    mb.add_size(row, f, "AAA", d[5], "NEUTRAL", True)
    assert not row["must_ready"]


def test_must_buys_lead_the_ledger_and_wait_20_sessions(tmp_path, monkeypatch):
    for name in ("MARKET", "SME_MARKET", "IPO_MARKET", "BEAR_MARKET", "USER", "LADDER"):
        monkeypatch.setattr(sl, name, tmp_path / f"{name}.json")
    dates = [str(x.date()) for x in pd.bdate_range("2026-01-01", periods=30)]
    sl.LADDER.write_text(json.dumps({"apply_to": [], "sizes": {}, "history": {"dates": dates, "state": ["PROVE IT"] * 30}}))

    def ep(symbol, age, board="ipo", **kw):
        k = len(dates) - 1 - age
        return {"id": f"{symbol}:{dates[k]}", "symbol": symbol, "key": symbol, "board": board, "first_date": dates[k],
                "first_price": 10, "first_tier_a": False, "first_small": False, "tier_a_now": False, "small_now": False,
                "on_list_today": True, "last_on": dates[-1], "sessions_on": 1, "streaks": 1, "sessions_since_last": 0,
                "live": True, "start": k, "close": [10] * age + [12], "raw": [10] * age + [12],
                "ipo_board": "SME", **SMALL, **kw}

    sl.MARKET.write_text(json.dumps({"as_of": dates[-1], "dates": dates, "episodes": [
        ep("BIGA", 1, ipo_tier="A", size_cr=900.0, quality_score=99), ep("HOT", 3, ipo_tier="H", quality_score=10),
        ep("EDGE", 20, ipo_tier="A", quality_score=5), ep("LATE", 21, ipo_tier="A"),
        ep("SLIP", 2, board="sme", failed=True, vs_pivot=-.2, queue_current=False), ep("HELD", 2, ipo_tier="A"),
        ep("TURNEDX", 2, board="main", first_grade="A", first_leader=90, grade="X", leader_score=90)]}))
    sl.USER.write_text(json.dumps({"entries": {f"HELD:{dates[-3]}": {"status": "BOUGHT", "buy_price": 10, "buy_date": dates[-2]}}}))
    v = sl.view()
    by = {r["symbol"]: r for r in v["rows"]}
    assert [r["symbol"] for r in v["rows"] if r["in_queue"]] == ["HOT", "EDGE", "BIGA"]   # must buys before a better-scored A
    assert {s for s, r in by.items() if r["must_open"]} == {"HOT", "EDGE"} and v["counts"]["must"] == 2
    assert by["HOT"]["priority_label"] == "Must" and not by["HOT"]["second_list"]
    assert by["LATE"]["must_buy"] and not by["LATE"]["must_open"] and by["HELD"]["must_buy"]
    # the label records the signal day, but grade X is never a buy
    assert by["TURNEDX"]["must_buy"] and not by["TURNEDX"]["must_open"] and by["TURNEDX"]["priority_label"] == "P7"
    assert not by["BIGA"]["must_buy"] and by["BIGA"]["priority_label"] == "P1"
    assert by["HOT"]["best_since_signal"] == pytest.approx(.2) and v["rules"]["must"]["size_max_cr"] == mb.SIZE_MAX_CR


def test_buy_to_top_has_no_exit_and_no_time_limit():
    from types import SimpleNamespace
    import must_buy_lab as lab
    x = np.full(800, 2.0, "float32")
    x[:3], x[5], x[700], x[701] = 1.0, np.nan, 14.0, 3.0            # an 80% fall and 700 sessions do not stop it
    x[10] = 0.4
    px = SimpleNamespace(close=x[:, None])
    assert lab.to_top(px, 2, 0, 2.0) == (7.0, 698)                  # signal on session 2, top on session 700
    d = pd.DataFrame({"top": [7.0, 2.0, 1.1, 20.0], "top_wait": [698, 3, 1, 252]})
    got = lab.tops(d)
    assert got["reached"] == {"2": 3, "3": 2, "5": 2, "10": 1, "20": 1} and got["under_1_2"] == 1
    assert got["years_to_5x_top"] == round(475 / 252, 1) and lab.tops(d.iloc[:0]) == {"n": 0}


def test_ledger_grades_the_first_day_too(monkeypatch):
    import nextbull_lab

    class P:
        dates = pd.bdate_range("2026-01-01", periods=10)

        def features_at(self, k):
            return pd.DataFrame({"symbol": ["AAA"], "close": [10.0], "rs126": [95.0], "turnover_cr": [3.0 if k < 5 else 30.0],
                                 "tight10": [0.05]}, index=pd.Index(["K1"]))

        def regime_at(self, k):
            return {"phase": "WASHOUT"}

    monkeypatch.setattr(nextbull_lab, "fund_features", lambda X: X.assign(has_fund=False))
    e = {"id": "AAA:x", "key": "K1", "symbol": "AAA", "on_list_today": True, "start": 0}
    sl._grade_episodes(P(), [e], first=2, i=9)
    assert (e["first_grade"], e["grade"]) == ("A+", "X") and e["first_leader"] == 50.0       # crowded only today
