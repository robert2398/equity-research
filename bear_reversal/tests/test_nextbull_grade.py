"""Screener parsing, the JSON fundamentals store, point-in-time fundamentals and the Next Bull
grade — on synthetic data (no network)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent))

import nextbull_lab as lab                      # noqa: E402
import screener_fund as sf                      # noqa: E402

PAGE = """<html><body>
<section id="profit-loss"><table class="data-table">
<thead><tr><th></th><th data-date-key="2023-03-31">Mar 2023</th><th data-date-key="2024-03-31">Mar 2024</th><th>TTM</th></tr></thead>
<tbody>
<tr><td><button>Sales&nbsp;+</button></td><td>100</td><td>1,250</td><td>1,300</td></tr>
<tr><td>Operating Profit</td><td>10</td><td>200</td><td>210</td></tr>
<tr><td>Net Profit&nbsp;+</td><td>-5</td><td>120</td><td>130</td></tr>
<tr><td>EPS in Rs</td><td>-0.5</td><td>12</td><td>13</td></tr>
</tbody></table></section>
<section id="shareholding"><div id="quarterly-shp"><table><tr><th></th><th>Sep 2024</th></tr>
<tr><td>Promoters +</td><td>99%</td></tr></table></div>
<div id="yearly-shp"><table><tr><th></th><th>Mar 2023</th><th>Mar 2024</th></tr>
<tr><td>Promoters&nbsp;+</td><td>60.00%</td><td>55.50%</td></tr>
<tr><td>FIIs +</td><td>1.00%</td><td>2.50%</td></tr></table></div></section>
</body></html>"""


def test_parse_annual_and_yearly_shareholding():
    a = sf.annual(sf.parse(PAGE))
    assert list(a.index.year) == [2023, 2024]                      # TTM dropped
    assert a.loc["2024-03-31", "sales"] == 1250 and a.loc["2023-03-31", "np"] == -5
    assert a.loc["2024-03-31", "prom"] == 55.5                     # yearly tab, not quarterly
    assert a.loc["2024-03-31", "fii"] == 2.5


def test_json_store_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "STORE", tmp_path)
    a = sf.annual(sf.parse(PAGE)).assign(symbol="ABC", basis="C")
    sf.save_json("ABC", a, "C", "2026-11-03")
    doc = sf.load_json("ABC")
    assert doc["basis"] == "C" and doc["fetched"] == "2026-11-03" and len(doc["annual"]) == 2
    back = sf.load_store(["ABC"])
    assert set(back["symbol"]) == {"ABC"} and back["sales"].max() == 1250
    sf.save_json("NOPE", pd.DataFrame(), None, "2026-11-03")        # no page: stored, not refetched
    assert sf.load_json("NOPE")["annual"] == [] and len(sf.load_store(["NOPE"])) == 0


def test_fundamentals_are_point_in_time(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "STORE", tmp_path)
    sf.save_json("ABC", sf.annual(sf.parse(PAGE)).assign(symbol="ABC", basis="C"), "C", "2026-11-03")
    X = pd.DataFrame({"symbol": ["ABC", "ABC"], "close": [100.0, 100.0],
                      "date": pd.to_datetime(["2024-05-01", "2024-07-01"])})
    F = lab.fund_features(X)
    assert not F.loc[0, "has_fund"]                                  # FY24 not public on 1 May
    assert F.loc[1, "has_fund"] and F.loc[1, "turnaround"] and F.loc[1, "sales_g"] == 11.5
    assert F.loc[1, "mcap_pit"] == 100.0 * 10                         # shares = np / eps = 10 cr
    assert F.loc[1, "prom_chg"] == -4.5


def _owners(rows):
    return pd.DataFrame([{"prom": v, "fii": 1.0, "dii": 2.0} for v in rows.values()],
                        index=pd.DatetimeIndex(pd.to_datetime(list(rows)), name="period_end"))


def test_promoter_change_is_measured_over_exactly_one_year(tmp_path, monkeypatch):
    """SBC, Dec 2026: 57.8% in Mar 2025, 50.7% in Sep 2025, 51.0% in Sep 2026. The yearly table has no Sep 2025,
    so the check used to compare Sep 2026 with Mar 2025: 18 months, and a cut that had long ended."""
    monkeypatch.setattr(sf, "STORE", tmp_path)
    fin = pd.DataFrame({"sales": [100.0, 120.0], "np": [5.0, 6.0]}, index=pd.to_datetime(["2025-03-31", "2026-03-31"]))
    q = _owners({"2025-03-31": 57.77, "2025-06-30": 52.83, "2025-09-30": 50.67, "2025-12-31": 50.35,
                 "2026-03-31": 50.35, "2026-06-30": 50.28, "2026-09-30": 50.96})
    y = fin.join(_owners({"2025-03-31": 57.77, "2026-03-31": 50.35, "2026-09-30": 50.96}), how="outer")
    y.index.name = "period_end"
    sf.save_json("SBC", y, "C", "2026-11-03", q=q)
    X = pd.DataFrame({"symbol": "SBC", "close": 79.0, "date": pd.to_datetime(["2026-07-01", "2026-12-24"])})
    F = lab.fund_features(X)
    assert F["prom_chg"].round(2).tolist() == [-7.42, 0.29]             # Mar on Mar, then Sep on Sep
    assert lab.HARD_VETOES["promoters cut stake > 2pp in a year"](F).tolist() == [True, False]
    assert F["prom"].tolist() == [50.35, 50.96]
    # January: the page now ends in Dec 2026 (not public yet) and its yearly table has dropped Sep 2026
    sf.save_json("SBC", y.rename(index={pd.Timestamp("2026-09-30"): pd.Timestamp("2026-12-31")}), "C", "2027-01-20",
                 q=pd.concat([q, _owners({"2026-12-31": 51.0})]))
    jan = lab.fund_features(X.iloc[[1]].assign(date=pd.Timestamp("2027-01-25"))).loc[0]
    assert round(jan["prom_chg"], 2) == .29 and jan["prom"] == 50.96     # not March's 50.35


def test_big_funds_come_from_the_newest_public_quarter(tmp_path, monkeypatch):
    """CONFIPET: 2.8% in Mar 2025, 0.7% in Dec 2025, 0.5% in Mar 2026, 3.2% in Sep 2026. The yearly table alone said
    2.8% in Apr 2026, and would fall back to 0.5% once the page of Jan 2027 drops Sep 2026 from it."""
    monkeypatch.setattr(sf, "STORE", tmp_path)
    fin = pd.DataFrame({"sales": [100.0, 120.0], "np": [5.0, 6.0]}, index=pd.to_datetime(["2025-03-31", "2026-03-31"]))
    funds = lambda **k: pd.DataFrame({"prom": 56.0, "fii": list(k.values()), "dii": 0.0},                               # noqa: E731
                                     index=pd.DatetimeIndex([x[1:].replace("_", "-") for x in k], name="period_end"))
    q = funds(d2025_03_31=2.81, d2025_12_31=.70, d2026_03_31=.49, d2026_06_30=1.0, d2026_09_30=3.16)
    y = fin.join(q.iloc[[0, 2, 4]], how="outer")
    y.index.name = "period_end"
    sf.save_json("CONFIPET", y, "C", "2026-11-03", q=q)
    at = lambda d: lab.fund_features(pd.DataFrame({"symbol": ["CONFIPET"], "close": 50.0, "date": pd.to_datetime([d])}))   # noqa: E731
    fires = lambda d: bool(lab.HARD_VETOES["institutions < 2%"](at(d))[0])                                                # noqa: E731
    assert at("2026-04-21").loc[0, "inst"] == .70 and fires("2026-04-21")
    assert at("2026-12-13").loc[0, "inst"] == 1.0                        # Sep 2026 is public 75 days on, not before
    assert at("2026-12-24").loc[0, "inst"] == 3.16 and not fires("2026-12-24")
    sf.save_json("CONFIPET", y.rename(index={pd.Timestamp("2026-09-30"): pd.Timestamp("2026-12-31")}), "C",
                 "2027-01-20", q=pd.concat([q, funds(d2026_12_31=3.3)]))
    assert at("2027-01-25").loc[0, "inst"] == 3.16 and not fires("2027-01-25")


def test_blank_funds_are_nil_only_when_the_row_has_a_figure_somewhere(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "STORE", tmp_path)
    ix = pd.DatetimeIndex(["2026-06-30", "2026-09-30"], name="period_end")
    y = pd.DataFrame({"sales": [1.0, 2.0], "prom": 60.0, "fii": [.5, np.nan], "dii": [np.nan, .2]}, index=ix)
    sf.save_json("AAA", y, "C", "2026-11-03")
    sf.save_json("BBB", y.assign(dii=np.nan), "C", "2026-11-03")
    o = sf.load_owners(["AAA", "BBB", "NONE"])
    assert o["AAA"]["funds"].tolist() == [.5, .2] and o["BBB"]["funds"].isna().all() and "NONE" not in o


def test_one_year_pairs_readings_a_year_apart():
    s = lambda **k: pd.Series(list(k.values()), index=pd.to_datetime([x[1:].replace("_", "-") for x in k]), dtype=float)   # noqa: E731
    assert sf.one_year(s(d2025_09_30=50, d2025_12_31=49, d2026_09_30=51)) == (51, 50)
    assert sf.one_year(s(d2025_09_30=50, d2026_10_26=51)) == (51, 50)    # an extra filing between quarters
    # the quarterly table starts in Dec 2023: Sep 2024 has no Sep 2023, so March on March is used
    assert sf.one_year(s(d2023_03_31=60, d2024_03_31=58, d2024_09_30=40)) == (58, 60)
    assert np.isnan(sf.one_year(s(d2025_03_31=58, d2026_09_30=51))).all()   # 18 months is not a year
    assert np.isnan(sf.one_year(s(d2020_03_31=60, d2021_03_31=50, d2026_09_30=51))).all()   # too old to matter
    assert np.isnan(sf.one_year(s(d2026_09_30=51))).all() and np.isnan(sf.one_year(s())).all()


def test_grade():
    d = pd.DataFrame({"turnover_cr": [3, 30, 3, 3, 3], "prom_chg": [0, 0, -3, 0, 0],
                      "inst": [5, 5, 5, 1, 5], "has_fund": [True] * 5, "np": [10, 10, 10, 10, -1],
                      "cfo3_neg": [False] * 5, "tight10": [0.05, 0.05, 0.05, 0.05, 0.05],
                      "sales_g": [0.3, 0.3, 0.3, 0.3, 0.3]})
    g = lab.grade(d, "EARLY BULL")
    assert list(g["grade"]) == ["A+", "X", "X", "X", "A"]            # loss-maker: soft veto -> A
    assert "institutions < 2%" in g.loc[3, "vetoes"]
    assert list(lab.grade(d.iloc[[0]], "NEUTRAL")["grade"]) == ["B"]
    # no fundamentals at all: hard vetoes on missing fields simply don't fire
    g2 = lab.grade(pd.DataFrame({"turnover_cr": [3.0], "tight10": [0.2], "has_fund": [False]}), "WASHOUT")
    assert g2.loc[0, "grade"] == "A" and g2.loc[0, "vetoes"] == []
