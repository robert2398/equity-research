"""Unseen lab: the marks fixed beforehand, the same-day comparison, and prices that must not run across a rewritten share."""
import io
import zipfile

import numpy as np
import pandas as pd
import pytest

import unseen_data as ud
import unseen_lab as ul

DAYS = pd.bdate_range("2015-01-01", periods=700)


def _px(closes: dict, opens: dict | None = None):
    c = pd.DataFrame(closes, index=DAYS[:len(next(iter(closes.values())))], dtype=float)
    return ul.prices({"close": c, "open": pd.DataFrame(opens or closes, index=c.index, dtype=float)})


def test_the_buy_is_the_first_open_after_the_signal_and_hits_count_for_two_years():
    x = np.full(700, 10.0)
    x[1] = 99                                                    # the day after the signal, before the first open
    x[200], x[300], x[600] = 6.5, 31, 80                         # fell 35% in year one, tripled in year two, 8x too late
    o = x.copy()
    o[1] = np.nan
    assert ul.outcome(_px({"A": x}, {"A": o}), 0, 0) == pytest.approx((3.1, .65, 0.0))
    assert ul.outcome(_px({"A": x}, {"A": np.full(700, np.nan)}), 0, 0) is None


def test_ordinary_stocks_are_scored_on_the_same_days():
    up, flat, late = np.full(700, 10.0), np.full(700, 10.0), np.full(700, 10.0)
    up[50:] = 35
    late[650:] = 90
    px = _px({"A": up, "B": flat, "C": late, "D": up})
    E = pd.DataFrame({"i": [10, 100], "jj": [0, 1], "key": ["A", "B"], "date": DAYS[[10, 100]]})
    pool = np.zeros((700, 4), bool)
    pool[10, [0, 1, 2]] = pool[100, [2, 3]] = True               # a signal is never its own yardstick
    R = ul.judge(E, pool, DAYS, px, "S", list("ABCD"))["rows"]
    assert R["best"].tolist() == [3.5, 1.0] and R["o3"].tolist() == [0, 0] and R["n_mates"].tolist() == [2, 2]
    s = ul.score(R)
    assert (s["n"], s["x3"], s["o3"], s["lead3"], s["sure3"]) == (2, .5, 0, .5, None)       # two quarters say nothing


def test_sureness_redraws_quarters_not_signals():
    assert ul.sureness(np.array([1, 2, 3, 4]), np.array([.1, .2, .1, .3])) == 1
    one_good_quarter = ul.sureness(np.array([1] * 50 + [2, 3, 4, 5]), np.array([1.0] * 50 + [-1.0] * 4))
    assert .5 < one_good_quarter < .7                            # fifty signals of one quarter are one piece of luck


@pytest.mark.parametrize("both, parts, want", [
    ({"n": 29, "lead3": .5, "sure3": 1.0}, [], "too few"),
    ({"n": 60, "lead3": 0.0, "sure3": .4}, [], "failed"),
    ({"n": 60, "lead3": .1, "sure3": .94}, [], "leaning yes"),
    ({"n": 60, "lead3": .1, "sure3": .95}, [{"n": 30, "lead3": .2}, {"n": 29, "lead3": -.3}], "passed"),
    ({"n": 60, "lead3": .1, "sure3": .99}, [{"n": 30, "lead3": -.01}, {"n": 30, "lead3": .3}], "leaning yes")])
def test_the_verdict_follows_the_marks_written_down_beforehand(both, parts, want):
    assert ul.verdict(both, parts) == want


def _raw(close, days, **k):
    return pd.DataFrame({"key": "A", "date": days, "open": close, "high": close, "low": close, "close": close, "prevclose": 0.0,
                         "volume": 100.0, "turnover": 1000.0, **k})


def test_no_result_runs_across_a_share_that_came_back_changed():
    days = pd.DatetimeIndex(["2015-01-01", "2015-01-02", "2015-03-02", "2015-03-03"])
    assert ud._cut_restarts(_raw([10.0, 10, 95, 96], days))["key"].tolist() == ["A", "A", "A#1", "A#1"]
    assert ud._cut_restarts(_raw([10.0, 10, 13, 14], days))["key"].unique().tolist() == ["A"]        # only a long stop
    w = ud._wide(_raw([10.0, 10, 5, 5.5], DAYS[:4], group="M"), ("group", ud.BSE_SME), {"MT"})         # an overnight halving is a split
    assert w["close"]["A"].tolist() == [5, 5, 5, 5.5] and w["close_raw"]["A"].tolist() == [10, 10, 5, 5.5]
    assert w["is_sme"]["A"].all() and not w["is_t2t"]["A"].any()


class _Site:
    def __init__(self, files):
        self.files, self.asked = files, []

    def get(self, url):
        self.asked.append(url.split("/")[-1])
        body = self.files.get(self.asked[-1])
        return type("R", (), {"status_code": 200, "content": body or b"<!DOCTYPE html><html>", "raise_for_status": lambda s: None})()


def _zip(csv: str) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", csv)
    return b.getvalue()


def test_bse_files_of_every_layout_read_alike():
    head = "SC_CODE,SC_NAME,SC_GROUP,SC_TYPE,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,NO_TRADES,NO_OF_SHRS,NET_TURNOV,TDCLOINDI"
    row = "531456,MINOLTA ,M ,Q,10,12,9,11,11,10,5,100,1100,"
    new = ("FinInstrmId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal\n"
           "531456,INE514C01018,MINOLTA,M,10,12,9,11,10,100,1100\n800001,IN001,GSEC,G,1,1,1,1,1,1,1")
    site = _Site({"EQ040613_CSV.ZIP": _zip(f"{head}\n{row}"), "EQ050116_CSV.ZIP": _zip(f"{head}\n{row}"),
                  "EQ_ISINCODE_040618.zip": _zip(f"{head},ISIN_CODE\n{row},INE514C01018"),
                  "BhavCopy_BSE_CM_0_0_0_20260604_F_0000.CSV": new.encode()})
    got = [ud._bse_day(site, pd.Timestamp(d)) for d in ("2013-06-04", "2016-01-05", "2018-06-04", "2026-06-04")]
    for x in got:
        assert len(x) == 1 and x[["code", "group", "close", "turnover"]].iloc[0].tolist() == [531456, "M", 11, 1100]
    assert [x["isin"].iloc[0] for x in got] == ["", "", "INE514C01018", "INE514C01018"]
    assert ud._bse_day(site, pd.Timestamp("2018-06-05")) is None and site.asked[-2:] == ["EQ_ISINCODE_050618.zip", "EQ050618_CSV.ZIP"]


def test_a_bse_listing_without_an_issue_price_counts_only_where_both_first_breakout_rules_do():
    from ipo_lab import RULE_CLOCK
    from ipo_watch import lane
    c = pd.DataFrame({"A": [10.0, 11], "B#1": [5.0, 5], "C": [np.nan, 7]}, index=DAYS[:2])
    S = {**{k: c for k in ("close", "high", "turnover")}, "is_sme": c.notna(),
         "facts": pd.DataFrame({"issue": [0.0, 5.0], "first_close": [10.0, 7.0]}, index=["A", "C"])}
    t = ul.sme_ipos(S)["table"].set_index("id")
    assert list(t.index) == ["A", "C"] and np.isnan(t.at["A", "listing_gain"]) and t.at["C", "listing_gain"] == pytest.approx(.4)
    assert lane("SME", np.nan, t.at["A", "listing_gain"], 0) == "H" and set(RULE_CLOCK["H"]) <= set(RULE_CLOCK["A"])


def test_the_live_accounts_are_back_in_place_afterwards(tmp_path, monkeypatch):
    import leader_score as ls
    import screener_fund as sf
    monkeypatch.setattr(ul, "PAGES", tmp_path / "p")
    monkeypatch.setattr(ul, "STORE", tmp_path / "s")
    monkeypatch.setattr(sf, "STORE", tmp_path / "live")
    (tmp_path / "live").mkdir()
    (tmp_path / "live" / "OLD.json").write_text('{"symbol": "OLD", "basis": "C", "annual": [], "quarterly": []}', encoding="utf-8")
    before = (sf.CACHE, sf.STORE, sf._store_path, ls.labels)
    with pytest.raises(RuntimeError):
        with ul.own_accounts():
            assert sf.STORE == tmp_path / "s" and len(ls.labels()) >= 0
            assert sf.load_full("OLD")["symbol"] == "OLD"                    # read from the live store
            sf.save_json("NEW", None, None, "2026-12-27")                     # written to the store of the test only
            assert (tmp_path / "s" / "NEW.json").exists() and [p.name for p in (tmp_path / "live").iterdir()] == ["OLD.json"]
            raise RuntimeError
    assert (sf.CACHE, sf.STORE, sf._store_path, ls.labels) == before


def test_must_buys_are_compared_with_other_signals_of_the_same_quarter_only():
    d = lambda q, best: pd.DataFrame({"q": q, "best": best})                         # noqa: E731
    must = d([1, 1, 2, 3, 9], [3.0, 1, 3, 3, 9])                                     # nothing to compare quarter 9 with
    other = d([1, 1, 2, 3, 3], [1.0, 1, 1, 3, 3])
    got = ul.against_others(must, other)
    assert got["quarters"] == 3 and got["gap"] == pytest.approx((2 * .5 + 1 * 1 + 1 * 0) / 4)
    assert got["sure"] > .9 and ul.against_others(must, other[:0]) is None and ul.against_others(must[:3], other) is None
