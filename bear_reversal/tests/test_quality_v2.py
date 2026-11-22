"""Tests for V2 Quality Scores (quality_score.py), bagger_mcap ffill fix, and ledger quality gating."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent))

import bagger_mcap as bm                        # noqa: E402
import quality_score as qs                      # noqa: E402
import signal_ledger as sl                      # noqa: E402
import sme_watch as sw                          # noqa: E402


def test_bagger_mcap_ffills_shares_for_newer_panel_dates(tmp_path, monkeypatch):
    dates = pd.bdate_range("2026-11-02", periods=6)
    # shares_adj only covers the first 2 dates (simulating a stale mcap cache)
    sh = pd.DataFrame({"K1": [1e7, 1e7]}, index=dates[:2])
    panel_p = tmp_path / "shares_adj.parquet"
    sh.to_parquet(panel_p)
    monkeypatch.setattr(bm, "PANEL", panel_p)
    monkeypatch.setattr(bm, "RAW", tmp_path / "empty_raw")
    w = {"close": pd.DataFrame({"K1": [100.0] * 6}, index=dates)}
    m = bm.load(w)
    assert m["K1"].notna().all()
    assert np.allclose(m["K1"].to_numpy(), 100.0)


def test_nextbull_quality_score_rewards_smooth_tight_over_chasing():
    df = pd.DataFrame([
        # Smooth, tight base, reasonable valuation, sweet-spot cap
        {"vol63": 0.38, "r2_63": 0.78, "pos_days_63": 0.59, "tight10": 0.05, "ext20": 0.04,
         "ret1m": 0.08, "ps": 1.2, "pb": 1.8, "sales_g": 0.25, "roce": 18.0, "prom": 60.0,
         "mcap_cr": 1500.0, "inst": 6.0, "has_fund": True, "np": 50.0, "cfo3_neg": False,
         "prom_chg": 0.5, "tv_pct": 40.0},
        # Parabolic chasing spike, volatile, loose base, loss-making
        {"vol63": 0.95, "r2_63": 0.12, "pos_days_63": 0.42, "tight10": 0.28, "ext20": 0.30,
         "ret1m": 0.55, "ps": 8.0, "pb": 9.0, "sales_g": -0.10, "roce": 1.0, "prom": 20.0,
         "mcap_cr": 150000.0, "inst": 0.2, "has_fund": True, "np": -20.0, "cfo3_neg": True,
         "prom_chg": -5.0, "tv_pct": 95.0},
    ])
    scores = qs.score_nextbull(df)
    assert scores.iloc[0] >= 80.0 and scores.iloc[1] <= 15.0
    assert (scores >= 0).all() and (scores <= 100).all()


def test_ipo_and_sme_quality_scores_order_clean_setups_higher():
    ipo_df = pd.DataFrame([
        {"board": "SME", "mcap_list_cr": 100, "t": 70, "ext20": 0.03, "rel_list": 0.05,
         "med20_tv_cr": 0.3, "de": 0.2, "roce": 22, "opm": 0.18},
        {"board": "SME", "mcap_list_cr": 500, "t": 16, "ext20": 0.30, "rel_list": 0.80,
         "med20_tv_cr": 5.0, "de": 2.5, "roce": 3, "opm": 0.01},
    ])
    isc = qs.score_ipo(ipo_df)
    assert isc.iloc[0] > 85.0 and isc.iloc[1] < 20.0

    sme_df = pd.DataFrame([
        {"base_w": 0.35, "ret1m": 0.08, "ext50": 0.10, "vratio": 4.5, "vol63": 0.45,
         "prom": 70.0, "de": 0.3, "has_fund": True, "np": 10.0},
        {"base_w": 1.50, "ret1m": 0.55, "ext50": 0.45, "vratio": 1.5, "vol63": 1.20,
         "prom": 30.0, "de": 2.5, "has_fund": True, "np": -5.0},
    ])
    ssc = qs.score_sme(sme_df)
    assert ssc.iloc[0] > 90.0 and ssc.iloc[1] < 15.0


def test_ledger_quality_gating_and_score_ordering(tmp_path, monkeypatch):
    for name, fn in (("MARKET", "m.json"), ("SME_MARKET", "sme.json"), ("IPO_MARKET", "ipo.json"),
                     ("BEAR_MARKET", "bear.json"), ("USER", "u.json"), ("LADDER", "ladder.json")):
        monkeypatch.setattr(sl, name, tmp_path / fn)
    dates = ["2026-11-02", "2026-11-03", "2026-11-04"]

    def ep(sym, grade, qscore, first="2026-11-03", **extra):
        start = dates.index(first)
        return {"id": f"{sym}:{first}", "symbol": sym, "key": sym, "first_date": first,
                "first_price": 10.0, "first_tier_a": False, "first_small": False, "tier_a_now": False,
                "small_now": False, "grade": grade, "quality_score": qscore, "on_list_today": True,
                "last_on": dates[-1], "live": True, "start": start,
                "close": [10] * (len(dates) - start), "raw": [10] * (len(dates) - start), **extra}

    sl.MARKET.write_text(json.dumps({
        "as_of": dates[-1], "dates": dates, "episodes": [
            ep("LOWQ", "A+", 42.0),                     # A+ but Q<50 -> demoted to P6
            ep("UCLOCK", "A+", 80.0, uc_signal=True),   # UC locked -> demoted to P6
            ep("GOOD_LO", "A+", 55.0, first="2026-11-02"),
            ep("GOOD_HI", "A+", 82.0, first="2026-11-03"),
            ep("X_LO", "X", 55.0, n_hard_vetoes=1),     # 1-veto X with Q<62 -> stays P7
            ep("X_HI", "X", 70.0, n_hard_vetoes=1),     # 1-veto X with Q>=62 -> waived to P5
        ]}))
    sl.LADDER.write_text(json.dumps({
        "as_of": dates[-1], "state": "CONFIRMED", "apply_to": ["main", "sme"], "carry_sessions": 126,
        "sizes": {"CONFIRMED": 1.0}, "stages": {"CONFIRMED": "FULL"},
        "veto_sizes": {"CONFIRMED": 0.5}, "veto": {"rungs": ["PROVE IT", "CONFIRMED"], "factor": 0.5, "max_vetoes": 1},
        "history": {"dates": dates, "state": ["CONFIRMED"] * len(dates)},
    }))
    v = sl.view()
    by = {r["symbol"]: r for r in v["rows"]}
    assert by["LOWQ"]["priority"] == 6 and not by["LOWQ"]["in_queue"]
    assert by["UCLOCK"]["priority"] == 6 and not by["UCLOCK"]["in_queue"]
    assert by["X_LO"]["priority"] == 7 and not by["X_LO"]["in_queue"]
    assert by["X_HI"]["priority"] == 5 and by["X_HI"]["in_queue"] and by["X_HI"]["veto_waived"]
    # Within P2 (A+), higher quality_score ranks BEFORE older first_date
    queued_syms = [r["symbol"] for r in v["rows"] if r["in_queue"]]
    assert queued_syms == ["GOOD_HI", "GOOD_LO", "X_HI"]


def test_sme_promoter_filter_demotes_low_promoter_breakout(monkeypatch):
    from test_sme_buy import BO, _panel
    w = _panel()
    dates = w["close"].index
    # Patch nextbull_lab.fund_features to return promoter = 35% (< 50% threshold)
    import nextbull_lab
    monkeypatch.setattr(nextbull_lab, "fund_features",
                        lambda X: X.assign(has_fund=True, np=10.0, de=0.5, prom=35.0))
    out = sw.buys(w, BO + 2, "WASHOUT", pd.Series("WASHOUT", index=dates))
    r = out["signals"][0]
    assert r["status"] == "BREAKOUT" and "promoter" in (r["why_not"] or "")
    assert r["score"] is not None
