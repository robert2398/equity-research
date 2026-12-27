"""Fundamentals tab and the daily Screener refresh. No test touches the network."""
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

HERE = Path(__file__).resolve().parent.parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import fund_lab                                                             # noqa: E402
import fundamentals as fu                                                   # noqa: E402
import screener_fund as sf                                                  # noqa: E402


def _tbl(head, rows):
    cells = lambda r, t: "".join(f"<{t}>{x}</{t}>" for x in r)               # noqa: E731
    return ("<table><tr>" + cells(["", *head], "th") + "</tr>"
            + "".join("<tr>" + cells(r, "td") + "</tr>" for r in rows) + "</table>")


def _page(last="Sep 2026", sales=(100, 110, 120, 130, 150), top="Sales +", op="Operating Profit"):
    ends = pd.date_range(end=pd.Timestamp(last) + pd.offsets.MonthEnd(0), periods=5, freq="QE-DEC")
    q = [f"{d:%b %Y}" for d in ends]
    return f"""<html><h1><span></span> <span>Abc &amp; Sons Ltd</span></h1>
<ul id="top-ratios"><li><span class="name"> Market Cap </span><span class="value">₹ <span class="number">1,000</span> Cr.</span></li>
<li><span class="name">Current Price</span><span class="value"><span class="number">50.0</span></span></li></ul>
<section id="quarters">{_tbl(q, [[top, *sales], [op, 10, 11, 12, 13, 15], ["Net Profit +", 5, 5, 6, 6, 8]])}</section>
<section id="profit-loss">{_tbl(["Mar 2025", "Mar 2026", "TTM"], [[top, 300, 400, 510], [op, 30, 40, 52], ["Net Profit +", 15, 20, 26], ["EPS in Rs", 1, 1, 1]])}</section>
<section id="balance-sheet">{_tbl(["Mar 2025", "Mar 2026"], [["Equity Capital", 20, 20], ["Reserves", 150, 180], ["Borrowings +", 60, 50]])}</section>
<section id="cash-flow">{_tbl(["Mar 2025", "Mar 2026"], [["Cash from Operating Activity +", 10, 25]])}</section>
<section id="ratios">{_tbl(["Mar 2025", "Mar 2026"], [["ROCE %", "12%", "14%"]])}</section>
<section id="shareholding"><div id="quarterly-shp">{_tbl(q, [["Promoters +", "60%", "60%", "61%", "61%", "62%"], ["FIIs +", "1%", "1%", "1%", "1%", "1%"], ["DIIs +", "0%", "0%", "0%", "0%", "0.5%"]])}</div>
<div id="yearly-shp">{_tbl(["Mar 2025", "Mar 2026"], [["Promoters +", "59%", "60%"]])}</div></section></html>"""


class Web:
    """A stand-in for httpx.Client: answers from a list, and remembers what was asked."""
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def get(self, url):
        self.asked.append(url)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return type("R", (), {"status_code": a if isinstance(a, int) else 200, "text": "" if isinstance(a, int) else a})()


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "STORE", tmp_path / "store")
    monkeypatch.setattr(sf, "CACHE", tmp_path / "pages")
    monkeypatch.setattr(sf.time, "sleep", lambda s: None)
    return tmp_path


def _age(sym, day):
    d = sf.load_json(sym)
    sf._write_doc(sym, {**d, "fetched": day})


def test_quarters_and_years_stay_apart():
    t = sf.parse(_page())
    q, a = sf.quarterly(t), sf.annual(t)
    assert list(a.index.year) == [2025, 2026] and a.loc["2026-03-31", "sales"] == 400 and a.loc["2026-03-31", "prom"] == 60
    assert len(q) == 5 and q.loc["2026-09-30", "sales"] == 150 and q.loc["2026-09-30", "prom"] == 62
    assert sf.headline(_page(), t) == {"name": "Abc & Sons Ltd", "mcap_cr": 1000.0, "price": 50.0, "lender": False}
    bank = _page(top="Revenue", op="Financing Profit")
    assert sf.headline(bank, sf.parse(bank))["lender"] is True


def test_a_page_is_due_only_when_something_newer_should_be_out():
    doc = lambda *ends, got="2026-11-03": {"fetched": got, "quarterly": [{"period_end": e, "sales": 1.0} for e in ends]}   # noqa: E731
    day = date(2026, 12, 26)
    assert sf.due(None, day)
    assert not sf.due(doc("2026-06-30", "2026-09-30"), day)                        # has the latest quarter
    assert sf.due(doc("2026-03-31", "2026-06-30"), day)                            # September is out by now
    assert not sf.due(doc("2026-03-31", "2026-06-30", got="2026-12-20"), day)      # tried six days ago
    assert not sf.due(doc("2026-06-30", "2026-09-30"), date(2027, 1, 5))           # December just ended
    assert sf.due(doc("2026-06-30", "2026-09-30"), date(2027, 1, 20))
    assert not sf.due(doc("2026-03-31", "2026-09-30"), date(2027, 1, 20))          # reports each half-year
    assert sf.due(doc("2026-06-30", "2026-09-30"), date(2027, 3, 20))              # 120 days old


def test_refresh_fetches_what_is_due_and_nothing_else(store):
    web = Web(_page())
    assert sf.refresh(["ABC", "ABC", "XYZ"], web) == ["ABC", "XYZ"] and len(web.asked) == 2
    assert sf.load_json("ABC")["quarterly"][-1]["sales"] == 150 and sf.load_json("ABC")["basis"] == "C"
    assert sf.refresh(["ABC", "XYZ"], web) == [] and len(web.asked) == 2


def test_a_failed_download_keeps_the_old_page_and_data(store):
    sf.refresh(["ABC"], Web(_page("Jun 2026")))
    _age("ABC", "2026-01-01")
    for bad in (ConnectionError("down"), 503, 404, "<html>please log in</html>"):
        assert sf.refresh(["ABC"], Web(bad)) == []
        d = sf.load_json("ABC")
        assert d["fetched"] == "2026-01-01" and len(d["annual"]) == 2 and d["quarterly"][-1]["sales"] == 150
    assert sf.refresh(["ABC"], Web(_page(sales=(1, 2, 3, 4, 999)))) == ["ABC"]
    assert sf.load_json("ABC")["quarterly"][-1]["sales"] == 999


def test_refresh_stops_when_the_site_is_down_or_asks_to_slow_down(store):
    names = [f"S{i}" for i in range(10)]
    web = Web(503)
    assert sf.refresh(names, web) == [] and len(web.asked) == 3                    # three failures, then stop
    web = Web(429)
    assert sf.refresh(names, web) == [] and len(web.asked) == 2                    # one retry, then stop
    assert not list((store / "store").glob("*.json")) if (store / "store").exists() else True


def test_a_standalone_company_asks_for_one_page_the_next_time(store):
    sf.refresh(["ABC"], Web("<html></html>", _page("Jun 2026")))
    assert sf.load_json("ABC")["basis"] == "S"
    _age("ABC", "2026-01-01")
    web = Web(_page())
    assert sf.refresh(["ABC"], web) == ["ABC"] and web.asked == [sf.URL.format(sym="ABC", basis="")]


def test_a_company_without_full_years_still_shows_its_quarters(store, monkeypatch):
    monkeypatch.setattr(fu, "UI", store)
    cut = lambda h: h.replace(_tbl(["Mar 2025", "Mar 2026", "TTM"], [["Sales +", 300, 400, 510], ["Operating Profit", 30, 40, 52],   # noqa: E731
                                   ["Net Profit +", 15, 20, 26], ["EPS in Rs", 1, 1, 1]]),
                              _tbl(["Mar 2026"], [["Sales +", 400], ["Operating Profit", 40], ["Net Profit +", 20]]))
    young = cut(_page())
    assert young != _page()
    web = Web(young, young)
    assert sf.refresh(["NEW"], web) == ["NEW"] and len(web.asked) == 2                    # looked at both pages
    v = fu.view("NEW")
    assert v["basis"] == "C" and v["facts"]["sales"] == 510 and len(v["quarters"]) == 5 and "empty" not in v
    assert sf.refresh(["OLD"], Web(young, _page())) == ["OLD"] and sf.load_json("OLD")["basis"] == "S"   # full years win


def test_an_old_record_gets_its_quarters_from_the_saved_page(store):
    sf.refresh(["ABC"], Web(_page()))
    d = sf.load_json("ABC")
    sf._write_doc("ABC", {k: v for k, v in d.items() if k not in ("quarterly", "headline")})
    assert sf.load_full("ABC") == d


GOOD = {"ps": .8, "pe": 12, "pb": 2, "mcap_cr": 400, "funds": 1.5, "prom_chg": 0, "np": 10, "cfo": 5, "de": .4, "roce": 14}


def _ok(f, k):
    return {x["key"]: x["ok"] for x in fu.checks(f)[k]}


def test_the_two_lists():
    assert _ok(GOOD, "room") == {"sales": True, "profit": True, "small": True, "early": True}
    assert _ok(GOOD, "safety") == {"earning": True, "cash": True, "debt": True, "return": True}
    loss = {**GOOD, "np": -3, "pe": np.nan, "pb": 4, "funds": 9, "prom_chg": np.nan}
    assert _ok(loss, "room")["profit"] is False and _ok(loss, "safety")["earning"] is False
    assert _ok(loss, "room")["early"] is None                                       # promoters unknown: no verdict
    bank = _ok({**GOOD, "lender": True}, "room") | _ok({**GOOD, "lender": True}, "safety")
    assert bank["sales"] is None and bank["cash"] is None and bank["debt"] is None and bank["return"] is True
    assert set(_ok({}, "room").values()) | set(_ok({}, "safety").values()) == {None}
    assert _ok({**GOOD, "de": -2}, "safety")["debt"] is False                        # negative net worth
    dear = {**GOOD, "pe": 60, "pb": 9, "mcap_cr": 100}
    assert _ok({**dear, "cfo": 8}, "room")["profit"] is True                          # a year of cash is 8% of the price
    assert _ok({**dear, "cfo": 7.9}, "room")["profit"] is False and _ok({**dear, "cfo": -20}, "room")["profit"] is False
    assert _ok({**dear, "cfo": np.nan}, "room")["profit"] is None
    assert _ok({**dear, "cfo": 50, "lender": True}, "room")["profit"] is False        # a bank's cash flow means nothing here
    say = lambda f: fu.verdict(fu.checks(f))                                         # noqa: E731
    assert say(GOOD) == "Good room to grow, on a sound base"
    assert say({**GOOD, "cfo": -1, "roce": 2}).endswith("on a weak base")
    assert say({**GOOD, "ps": 9, "pe": 80, "mcap_cr": 9000, "funds": 20}).startswith("A sound company")


def test_last_12_months_for_quarters_half_years_and_gaps():
    f = lambda ends, v: pd.DataFrame({"sales": v}, index=pd.to_datetime(ends))        # noqa: E731
    year = f(["2025-03-31", "2026-03-31"], [300.0, 400.0])
    q = f(["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"], [1.0, 2, 3, 4])
    assert fu.last_12_months(q, year, "sales") == (10.0, "year to Sep 2026")
    assert fu.last_12_months(q.iloc[1:], year, "sales") == (400.0, "year to Mar 2026")          # three quarters only
    assert fu.last_12_months(f(["2025-09-30", "2026-03-31", "2026-09-30"], [5.0, 6, 7]), year, "sales") == (13.0, "year to Sep 2026")


def test_the_tab_uses_the_last_close_not_the_price_on_the_page(store, monkeypatch):
    monkeypatch.setattr(fu, "UI", store)
    sf.refresh(["ABC"], Web(_page()))
    _age("ABC", "2026-11-03")
    close = pd.Series([50.0, 100.0], index=pd.to_datetime(["2026-11-03", "2026-12-24"]))
    v = fu.view("ABC", close)
    f = v["facts"]
    assert f["mcap_cr"] == 2000 and f["sales"] == 510 and f["ps"] == 3.92 and v["price_date"] == "2026-12-24"
    assert f["de"] == .25 and f["prom_chg"] == 2 and f["funds"] == 1.5 and v["safety_n"] == 4
    assert v["quarters"][-1]["sales_yoy"] == .5 and v["quarters"][-1]["np_ago"] == 5 and v["quarters"][0]["sales_yoy"] is None
    assert v["record"] is None and fu.view("NOPE") is None


def test_a_next_bull_skip_is_passed_on_to_the_tab(monkeypatch):
    rows = {"signals": [{"symbol": "BAD", "grade": "X", "vetoes": ["institutions < 2%"]}, {"symbol": "FINE", "grade": "A", "vetoes": []}],
            "warming": [{"symbol": "BARE", "grade": "X"}]}
    monkeypatch.setattr(fu, "_read", lambda n: rows)
    assert fu.next_bull_skip("BAD") == ["institutions < 2%"] and fu.next_bull_skip("BARE") == ["hard veto"]
    assert fu.next_bull_skip("FINE") is None and fu.next_bull_skip("OTHER") is None


def test_names_come_from_every_scan_with_yours_first(monkeypatch):
    import signal_ledger
    row = lambda s, **k: {"symbol": s, "status": "NEW", "live": True, "must_buy": False, "sessions_since_last": 1, **k}     # noqa: E731
    monkeypatch.setattr(signal_ledger, "view", lambda: {"rows": [
        row("OLD", live=False), row("LIVE"), row("MUST", must_buy=True), row("MINE", live=False, status="BOUGHT")]})
    files = {"next_bull_watch.json": {"signals": [{"symbol": "NB"}], "warming": [{"symbol": "LIVE"}]},
             "candidates.json": {"actionable": [{"symbol": "BEAR"}], "sme_momentum": {"buy": {"signals": [{"symbol": "SME"}]}, "names": []}},
             "ipo_watch.json": {"rows": [{"symbol": "IPO1", "signal_date": "2026-12-01"}, {"symbol": "IPO2", "signal_date": "2026-12-20"},
                                         {"symbol": "WAITING", "signal_date": None}]}}
    monkeypatch.setattr(fu, "_read", lambda n: files.get(n, {}))
    assert fu.scanned() == ["MINE", "MUST", "LIVE", "NB", "BEAR", "SME", "IPO2", "IPO1"]


def test_the_sme_list_is_built_again_once_its_pages_arrive(monkeypatch):
    import scan
    import signal_ledger
    import sme_watch

    class Dao:
        cfg = {}
        bench_close = staticmethod(lambda _: pd.Series([1.0], index=[pd.Timestamp("2026-11-17")]))
        benchmark = staticmethod(lambda _: (None, None))
        sector_of = staticmethod(dict)
        stock_candles = staticmethod(dict)

    seen, asked = [], []

    def stop(as_of=None):
        raise SystemExit                       # the rest of the scan is not under test

    monkeypatch.setattr(scan, "_sector_support", lambda *a: ({}, {}, {}))
    monkeypatch.setattr(scan, "SetupEngine", lambda *a: None)
    monkeypatch.setattr(scan, "_sme_cohort", lambda *a: {})
    monkeypatch.setattr(sme_watch, "run", lambda as_of=None: seen.append(1) or {"buy": {"signals": [{"symbol": "SME"}]}})
    monkeypatch.setattr(signal_ledger, "write_sme_market", stop)
    for got, builds in (([], 1), (["SME"], 2)):
        seen.clear()
        with pytest.raises(SystemExit):
            scan.run_scan(Dao(), {"as_of": "2026-11-17"}, fundamentals=lambda names, label: asked.append(names) or got)
        assert len(seen) == builds and asked[-1] == ["SME"]


def test_lab_compares_stocks_of_the_same_year():
    d = pd.DataFrame({"y": [2020] * 100 + [2021] * 100})
    flag = np.r_[np.ones(80), np.zeros(20), np.ones(20), np.zeros(80)].astype(bool)
    good_year = (d["y"] == 2020).to_numpy()
    gap, p = fund_lab.same_year(d, flag, good_year)                                  # the year did it, not the flag
    assert not np.isfinite(gap) or abs(gap) < 1e-9
    gap, p = fund_lab.same_year(d, flag, flag)
    assert gap == 1 and p < 1e-6
