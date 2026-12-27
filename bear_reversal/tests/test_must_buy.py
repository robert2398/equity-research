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
LEADER = {"board": "main", "first_grade": "A", "first_leader": 80, "grade": "A", "leader_score": 80}


def test_small_sme_rule_edges():
    ep = {"board": "sme", **SMALL}
    assert mb.label(ep, "ATTEMPT")["must_small"] and "₹150 crore" in mb.label(ep, "ATTEMPT")["must_why"]
    for change, word in (({"size_cr": 150.4}, "150.4"), ({"size_cr": None}, "not on file"),
                         ({"traded_cr": 0.049}, "a day"), ({"traded_cr": None}, "too little")):
        got = mb.label({**ep, **change}, "ATTEMPT")
        assert not got["must_small"] and len(got["must_miss"]) == 1 and word in got["must_miss"][0]
    for rung in ("MATURE BULL", "NEUTRAL", "UNKNOWN", None):      # the ladder allows no new position
        assert not mb.label(ep, rung)["must_small"]


def test_no_small_sme_is_a_must_buy_since_the_unseen_test():
    for ep in ({"board": "sme"}, *({"board": "ipo", "ipo_board": "SME", "ipo_tier": t} for t in "AHR")):
        for rung in mb.SME_RUNGS:
            got = mb.label({**SMALL, **ep}, rung)
            assert got["must_small"] and not got["must_buy"] and got["must_miss"] == []


def test_setups_that_can_never_qualify():
    low = mb.label({**SMALL, "board": "sme", "low_promoter": True, "prom": 47.8}, "CONFIRMED")
    assert low == {"must_buy": False, "must_small": False, "must_why": None, "must_miss": ["promoters hold 48%, under 50%"]}
    for ep in ({"board": "sme", "migrant": True}, {"board": "sme", "repeat_signal": True}, {"board": "bear"},
               {"board": "ipo", "ipo_board": "MAIN", "ipo_tier": "B"}):
        assert mb.label({**SMALL, **ep}, "CONFIRMED") == {"must_buy": False, "must_why": None, "must_miss": None}


def test_next_bull_rule_uses_the_first_day():
    ep = {"board": "main", "first_grade": "A", "first_leader": 70.0, "grade": "X", "leader_score": 10}
    assert mb.label(ep, "PROVE IT")["must_buy"] and mb.label(ep, "CONFIRMED")["must_buy"]
    assert "prove it" in mb.label(ep, "ATTEMPT")["must_miss"][0]
    assert mb.label({**ep, "first_leader": 69.9}, "PROVE IT")["must_miss"] == ["leader score 69, needs 70"]
    assert not mb.label({**ep, "first_grade": "B"}, "PROVE IT")["must_buy"]
    assert not mb.label({"board": "main", "grade": "A+", "leader_score": 90}, "PROVE IT")["must_buy"]   # old file


def test_early_leader_missed_only_the_market_level():
    ep = {"board": "main", "first_grade": "A", "first_leader": 75.0}
    early = lambda e, rung: mb.label(e, rung)["must_early"]                         # noqa: E731
    assert early(ep, "WASHOUT") and early(ep, "ATTEMPT") and early({**ep, "above_200": True}, "ATTEMPT")
    assert not mb.label(ep, "ATTEMPT")["must_buy"]
    for rung in ("PROVE IT", "CONFIRMED", "MATURE BULL", "NEUTRAL", None):
        assert not early(ep, rung)
    assert not early({**ep, "first_leader": 60.0}, "ATTEMPT") and not early({**ep, "first_grade": "X"}, "ATTEMPT")
    assert "must_early" not in mb.label({**SMALL, "board": "sme"}, "ATTEMPT")


def test_above_200_is_judged_by_the_same_rule_but_never_a_must_buy():
    ep = {"board": "main", "above_200": True, "first_grade": "A+", "first_leader": 70.0}
    got = mb.label(ep, "PROVE IT")
    assert (got["must_buy"], got["must_above"], got["must_miss"]) == (False, True, []) and "leader score 70" in got["must_why"]
    got = mb.label(ep, "ATTEMPT")
    assert not got["must_buy"] and not got["must_above"] and len(got["must_miss"]) == 1
    assert "must_above" not in mb.label({**ep, "above_200": False}, "PROVE IT")
    # new only if the stock had no signal at a price up to Rs 200 in the 60 sessions before
    cheap = np.zeros((100, 2), bool)
    cheap[39, 0] = cheap[30, 1] = True
    assert mb.fresh_above(cheap, 100, 0) and not mb.fresh_above(cheap, 99, 0) and mb.fresh_above(cheap, 91, 1)
    assert not mb.fresh_above(cheap, 90, 1) and mb.fresh_above(cheap, 0, 0)


def test_signals_above_200_get_their_own_file_and_never_queue(tmp_path, monkeypatch):
    from types import SimpleNamespace
    for name in ("MARKET", "SME_MARKET", "IPO_MARKET", "BEAR_MARKET", "USER", "LADDER"):
        monkeypatch.setattr(sl, name, tmp_path / f"{name}.json")
    dates = pd.bdate_range("2026-01-01", periods=100)
    days = [str(d.date()) for d in dates]
    # the market reached prove it on session 40 and fell back to attempt on session 90
    state = ["ATTEMPT"] * 40 + ["PROVE IT"] * 50 + ["ATTEMPT"] * 10
    sl.LADDER.write_text(json.dumps({"apply_to": [], "sizes": {}, "history": {"dates": days, "state": state}}))
    cols = pd.Index(["OLD", "NEW", "WASCHEAP", "WEAK", "MARKET", "EARLY"])
    fired = {"OLD": 50, "NEW": 85, "WASCHEAP": 85, "WEAK": 86, "MARKET": 95, "EARLY": 10}
    on = pd.DataFrame(False, index=dates, columns=cols)
    for k, t in fired.items():
        on.loc[dates[t], k] = True
    cheap = pd.DataFrame(False, index=dates, columns=cols)
    cheap.loc[dates[60], "WASCHEAP"] = True
    yes, px = pd.DataFrame(True, index=dates, columns=cols), np.full((100, 6), 300.0)
    px[99] = 330.0
    panel = SimpleNamespace(dates=dates, close=pd.DataFrame(px, index=dates, columns=cols), c=px, c_raw=px, mcap=px,
                            symbol=pd.Series(cols, index=cols), _rs126=pd.DataFrame(96.0, index=dates, columns=cols),
                            signal_matrix=lambda: cheap, signal_parts=lambda: {
                                "eligible": yes, "accel_ok": yes, "rs_ok": on, "price_ok": ~on})
    monkeypatch.setattr(sl, "_grade_episodes", lambda p, eps, first, i: [e.update(
        first_grade="A", grade="A", first_leader=60.0 if e["symbol"] == "WEAK" else 80.0, leader_score=99.0) for e in eps])
    sl.write_above(panel)
    out = json.loads(sl.ABOVE_MARKET.read_text())
    assert [e["symbol"] for e in out["episodes"]] == ["OLD", "NEW"]         # not EARLY, WEAK, MARKET or WASCHEAP
    assert [e["symbol"] for e in out["near"]] == ["WEAK", "MARKET"]

    sl.MARKET.write_text(json.dumps({"as_of": days[-1], "dates": days, "episodes": []}))
    v = sl.view()
    by = {r["symbol"]: r for r in v["rows"]}
    assert set(by) == {"OLD", "NEW"} and [(n["symbol"], n["must_early"]) for n in v["above_near"]] == [("WEAK", False), ("MARKET", True)]
    assert {n["symbol"]: n["must_miss"][0][:12] for n in v["above_near"]} == {"WEAK": "leader score", "MARKET": "the market w"}
    near = v["above_near"][1]                    # a full row: the buy window needs its status, price and age
    assert (near["status"], near["last_price"], near["first_signal_age_sessions"], near["in_queue"]) == ("NEW", 330, 4, False)
    assert near["ret_since_signal"] == pytest.approx(.1) and "close" not in near
    assert by["NEW"]["above_open"] and not by["OLD"]["above_open"] and v["counts"]["above"] == 1
    assert v["counts"]["queue"] == v["counts"]["must"] == 0 and not any(r["must_buy"] or r["in_queue"] or r["second_list"] for r in v["rows"])
    assert by["NEW"]["priority_label"] == "₹200+" and by["NEW"]["source_label"] == "Next Bull above ₹200"
    # a purchase can be recorded, and it survives when a corrected price removes the signal
    sl.set_entry(by["NEW"]["id"], {"status": "BOUGHT", "buy_price": 300})
    on.loc[dates[85], "NEW"] = False
    sl.write_above(panel)
    held = {r["symbol"]: r for r in sl.view()["rows"]}["NEW"]
    assert held["status"] == "BOUGHT" and held["above_200"] and not held["in_queue"]
    # an early leader above Rs 200 can be bought to track: it leaves the near list, once, and is held from then on
    v = sl.set_entry(near["id"], {"status": "BOUGHT", "size": sl.TRACK_SIZE})
    for drop in (False, True):
        if drop:                                 # and it stays when the scan no longer shows it
            on.loc[dates[95], "MARKET"] = False
        sl.write_above(panel)
        for v in (v, sl.view()):
            mine = [r for r in v["rows"] if r["symbol"] == "MARKET"]
            assert [n["symbol"] for n in v["above_near"]] == ["WEAK"] and len(mine) == 1
            assert (mine[0]["size_held"], mine[0]["buy_price"], mine[0]["position"]["ret"]) == (.05, 330, 0)
            assert mine[0]["must_early"] and not mine[0]["must_above"] and not mine[0]["in_queue"] and not mine[0]["in_topup"]
    assert v["counts"]["above"] == 0 and v["used_size"] == 1.05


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
    mb.add_size(row, f, "AAA", d[3])
    assert row == {"size_cr": 10.0}
    mb.add_size(row, f, "GONE", d[3])
    assert row == {"size_cr": None}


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
        ep("NEW", 3, **LEADER), ep("EDGE", 20, **LEADER), ep("LATE", 21, **LEADER), ep("HELD", 2, **LEADER),
        ep("SMALLA", 6, ipo_tier="A"), ep("SMALLNEW", 2, ipo_tier="A"), ep("SMALLOLD", 21, ipo_tier="A"),
        ep("SLIP", 2, board="sme", failed=True, vs_pivot=-.2, queue_current=False),
        ep("TURNEDX", 2, board="main", first_grade="A", first_leader=90, grade="X", leader_score=90)]}))
    sl.USER.write_text(json.dumps({"entries": {f"HELD:{dates[-3]}": {"status": "BOUGHT", "buy_price": 10, "buy_date": dates[-2]}}}))
    v = sl.view()
    by = {r["symbol"]: r for r in v["rows"]}
    queue = [r["symbol"] for r in v["rows"] if r["in_queue"]]
    assert set(queue[:2]) == {"NEW", "EDGE"} and queue[2:] == ["BIGA", "SMALLNEW"]        # must buys before a better-scored A
    assert {s for s, r in by.items() if r["must_open"]} == {"NEW", "EDGE"} and v["counts"]["must"] == 2
    assert by["NEW"]["priority_label"] == "Must" and not by["NEW"]["second_list"]
    # small SMEs queue like their scan: rule A for five sessions, a hot listing on the second list
    assert {s for s, r in by.items() if r["small_open"]} == {"HOT", "SMALLA", "SMALLNEW"} and v["counts"]["small"] == 3
    assert by["SMALLNEW"]["priority_label"] == "P1" and by["HOT"]["priority_label"] == "2nd" and by["HOT"]["second_list"]
    assert by["SMALLOLD"]["must_small"] and not any(by[s]["must_buy"] for s in ("HOT", "SMALLA", "SMALLOLD", "SLIP"))
    assert by["LATE"]["must_buy"] and not by["LATE"]["must_open"] and by["HELD"]["must_buy"]
    # the label records the signal day, but grade X is never a buy
    assert by["TURNEDX"]["must_buy"] and not by["TURNEDX"]["must_open"] and by["TURNEDX"]["priority_label"] == "P7"
    assert not by["BIGA"]["must_buy"] and by["BIGA"]["priority_label"] == "P1"
    assert by["NEW"]["best_since_signal"] == pytest.approx(.2) and v["rules"]["must"]["size_max_cr"] == mb.SIZE_MAX_CR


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
