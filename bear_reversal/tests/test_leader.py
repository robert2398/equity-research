"""Leader score, the Next Bull BUY decision, later IPO bases, stocks without an ISIN file, and the
corporate-action cache - on synthetic data (no network)."""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent))

import bagger_data as bd                        # noqa: E402
import ipo_lab                                  # noqa: E402
import ipo_watch                                # noqa: E402
import leader_score as ls                       # noqa: E402
import next_bull_watch as nb                    # noqa: E402


# ---------------------------------------------------------------- leader score
def test_leader_score_rewards_cheap_growing_stocks_in_strong_groups():
    d = pd.DataFrame([{"ps": 0.8, "group_rs": 70, "sales_cagr3": 0.30},
                      {"ps": 9.0, "group_rs": 20, "sales_cagr3": -0.10},
                      {"ps": np.nan, "group_rs": np.nan, "sales_cagr3": np.nan},
                      {"ps": 0.8, "group_rs": np.nan, "sales_cagr3": np.nan}])
    assert ls.score_leader(d).tolist() == [100.0, 0.0, 50.0, 70.0]     # missing = half its points
    assert ls.score_leader(d[["ps"]]).tolist() == [70.0, 30.0, 50.0, 70.0]
    assert ls.score_leader(d.iloc[:0]).empty


def test_group_strength_leaves_the_stock_itself_out():
    lab = pd.DataFrame({"sector": ["S"] * 5 + ["T"], "broad_industry": ["B"] * 5 + ["U"],
                        "industry": "x"}, index=list("ABCDEF"))
    d = pd.DataFrame({"symbol": list("ABCDEFG"), "rs126": [100.0, 10, 20, 30, 40, 90, 50]})
    g = ls.group_strength(d, lab)
    assert g["group_rs"].iat[0] == pytest.approx(25.0)               # its own 100 does not count
    assert g["group_rs"].iat[1] == pytest.approx(47.5)
    assert np.isnan(g["group_rs"].iat[5]) and np.isnan(g["group_rs"].iat[6])   # too few peers, no label
    assert g["broad_industry"].iat[0] == "B"


def test_labels_are_read_from_saved_pages_and_only_once(tmp_path, monkeypatch):
    import screener_fund
    page = "".join(f'<a title="{t}"> {v} </a>' for t, v in (
        ("Broad Sector", "Commodities"), ("Sector", "Metals &amp; Mining"),
        ("Broad Industry", "Ferrous Metals"), ("Industry", "Sponge Iron")))
    monkeypatch.setattr(screener_fund, "CACHE", tmp_path)
    monkeypatch.setattr(ls, "LABELS", tmp_path / "industry.json")
    monkeypatch.setattr(ls, "_cache", None)
    assert ls.labels().empty
    (tmp_path / "AAA_c.html").write_text(page, encoding="utf-8")
    (tmp_path / "AAA_s.html").write_text(page.replace("Sponge Iron", "Other"), encoding="utf-8")
    (tmp_path / "BBB_c.html").write_text("<html>no labels</html>", encoding="utf-8")
    assert ls.refresh_labels() == 1 and ls.refresh_labels() == 0
    assert ls.labels().loc["AAA"].tolist() == ["Metals & Mining", "Ferrous Metals", "Sponge Iron"]
    # since December 2026 the pages name the two industry levels only: the sector is that of the same broad industry
    short = "".join(f'<a title="{t}">{v}</a>' for t, v in (("Broad Industry", "Ferrous Metals"), ("Industry", "Pig Iron")))
    (tmp_path / "CCC_c.html").write_text(short, encoding="utf-8")
    (tmp_path / "DDD_c.html").write_text(short.replace("Ferrous Metals", "Unheard Of"), encoding="utf-8")
    assert ls.refresh_labels() == 2
    monkeypatch.setattr(ls, "_cache", None)
    assert ls.labels().loc["CCC"].tolist() == ["Metals & Mining", "Ferrous Metals", "Pig Iron"]
    assert pd.isna(ls.labels().loc["DDD", "sector"]) and ls.labels().loc["DDD", "broad_industry"] == "Unheard Of"


# ---------------------------------------------------------------- the BUY decision
def _decide(**row):
    r = {"vetoes": [], **row}
    nb._decide(r, {"stage": "PILOT", "size": 0.25})
    return r["action"], r.get("size")


def test_decision_needs_a_good_grade_and_leader_score():
    assert _decide(grade="A+", leader_score=50.0) == ("BUY", 0.25)
    assert _decide(grade="A", leader_score=None) == ("BUY", 0.25)       # not scored: not blocked
    assert _decide(grade="A", leader_score=49.0) == ("SKIP", None)
    assert _decide(grade="A+", leader_score=90.0, uc_signal=True) == ("WAIT", None)
    assert _decide(grade="B", leader_score=90.0) == ("WAIT", None)
    assert _decide(grade="X", vetoes=["a"], leader_score=90.0, quality_score=90.0) == ("SKIP", None)   # any hard veto


# ---------------------------------------------------------------- later IPO bases
def _run(jumps, n=140):
    c = np.full(n, 100.0)
    tv = np.full(n, 1e6)
    for k, t in enumerate(jumps):
        c[t:] = 120.0 + 20 * k
        tv[t] = 5e6
    return c, c * 1.0, tv


def test_a_later_base_needs_forty_quiet_sessions():
    c, h, tv = _run([20, 45, 100])
    assert [t for t, _ in ipo_lab.breakouts(c, h, tv, min_base=15)] == [20, 100]    # 45 is too soon
    assert ipo_lab.breakout_days(c, h, tv, min_base=15) == [20, 45, 100]
    assert ipo_lab.breakouts(c, h, tv, min_base=15)[0] == ipo_lab.breakout(c, h, tv, min_base=15)


def test_ipo_lanes():
    f = ipo_watch.lane
    assert [f("SME", 80, 0.05, 0), f("SME", 80, 0.6, 0), f("SME", 80, 0.6, 1)] == ["A", "H", "R"]
    assert [f("MAIN", 2000, 0.05, 0), f("MAIN", 2000, 0.6, 0), f("MAIN", 9000, 0.05, 0),
            f("MAIN", 2000, 0.05, 1), f("MAIN", np.nan, 0.05, 0)] == ["B", None, None, None, None]


# ---------------------------------------------------------------- sessions without an ISIN file
def test_new_symbols_are_identified_without_an_isin_file():
    d = pd.bdate_range("2026-10-15", periods=4)
    rows = [("OLDNAME", "EQ", d[0], 99.0, 100.0), ("OLDNAME", "EQ", d[1], 100.0, 105.0),
            ("NEWNAME", "EQ", d[2], 105.0, 107.0),                          # renamed
            ("FRESH", "EQ", d[2], 200.0, 210.0),                            # on the IPO list
            ("MOVER", "SM", d[1], 50.0, 51.0), ("MOVER", "EQ", d[2], 51.0, 52.0),   # left the SME board
            ("SOMEETF", "EQ", d[2], 33.0, 33.1),                            # unknown: stays out
            ("STILLSME", "SM", d[3], 10.0, 11.0)]
    pn = pd.DataFrame(rows, columns=["symbol", "series", "date", "prev_close", "close"])
    got = bd.identify_new(pn, pd.Series({"OLDNAME": "INE000A01011"}), {"FRESH"})
    assert got == {"NEWNAME": "INE000A01011", "FRESH": "NEW:FRESH", "MOVER": "NEW:MOVER"}


def test_a_rename_needs_one_exact_match():
    d = pd.bdate_range("2026-10-15", periods=3)
    pn = pd.DataFrame([("AAA", "EQ", d[1], 1.0, 105.0), ("BBB", "EQ", d[1], 1.0, 105.0),
                       ("CCC", "EQ", d[2], 105.0, 107.0)],
                      columns=["symbol", "series", "date", "prev_close", "close"])
    assert bd.identify_new(pn, pd.Series({"AAA": "INE1", "BBB": "INE2"}), set()) == {}


def test_corporate_actions_month_fetched_mid_month_is_refreshed(tmp_path, monkeypatch):
    from scanner.data import corporate_actions as ca
    asked = []

    class Reply:
        status_code = 200
        text = "[]"

        def raise_for_status(self):
            pass

        def json(self):
            return []

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **kw):
            asked.append(str(kw.get("params") or url))
            return Reply()

    monkeypatch.setattr(ca, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(ca.httpx, "Client", lambda *a, **k: Client())
    now = pd.Timestamp.today().to_period("M")
    partial, full = now - 1, now - 2
    for m, written in ((partial, partial.start_time + pd.Timedelta(days=10)),
                       (full, full.end_time + pd.Timedelta(days=2))):
        (tmp_path / f"{m}.json").write_text("[]")
        os.utime(tmp_path / f"{m}.json", (written.timestamp(),) * 2)
    ca.sync_corporate_actions(start=str(full.start_time.date()))
    text = " ".join(asked)
    assert f"{partial.start_time:%d-%m-%Y}" in text and f"{full.start_time:%d-%m-%Y}" not in text


@pytest.mark.parametrize("asked", [None, "2026-06-30"])
def test_sme_scan_is_not_held_back_by_old_kite_candles(monkeypatch, asked):
    """The bear-reversal scan is dated by Kite candles; the SME scan runs on the exchange files. When the
    Kite login lapsed on 17 Nov 2026 the SME list and ledger froze there until 26 Dec."""
    import scan
    import signal_ledger
    import sme_watch

    class Dao:
        cfg = {}
        bench_close = staticmethod(lambda _: pd.Series([1.0], index=[pd.Timestamp("2026-11-17")]))
        benchmark = staticmethod(lambda _: (None, None))
        sector_of = staticmethod(dict)
        stock_candles = staticmethod(dict)

    seen = []

    def stop(as_of=None):
        seen.append(as_of)
        raise SystemExit                       # the rest of the scan is not under test

    monkeypatch.setattr(scan, "_sector_support", lambda *a: ({}, {}, {}))
    monkeypatch.setattr(scan, "SetupEngine", lambda *a: None)
    monkeypatch.setattr(scan, "_sme_cohort", lambda *a: {})
    monkeypatch.setattr(sme_watch, "run", lambda as_of=None: seen.append(as_of) or {})
    monkeypatch.setattr(signal_ledger, "write_sme_market", stop)
    with pytest.raises(SystemExit):
        scan.run_scan(Dao(), {"as_of": "2026-11-17"}, sme_as_of=asked)
    assert seen == [asked, asked]              # None = the latest exchange session
