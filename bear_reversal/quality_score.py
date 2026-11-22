"""V2 Quality Scores (0-100) for Next Bull Watch, IPO Watch, and SME Bull Watch.

Built from the 2026-11-19 return-focused audit across 2016-2026 (next-open fills,
realistic costs, Market Ladder top-ups). Each score uses fixed economic bounds (zero
look-ahead) and bell-curve volatility sweet spots so low-quality chasing is rejected
without penalizing genuine multibagger growth volatility.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Next Bull quality gates (proven: +4.5%/yr CAGR & -3.1% lower MaxDD standalone 2016-26)
NB_MIN_QUALITY = 50.0          # minimum V2 score for Grade A+ / A buy eligibility
NB_VETO_MIN_QUALITY = 62.0     # minimum V2 score for 1-veto Grade X in PROVE IT / CONFIRMED

# IPO Watch lock-in maturity (proven: +12.5%/yr CAGR on 10-slot book when dropping Main B t<25)
IPO_MIN_BASE_SME = 15          # SME Rule A stays at 15 sessions (dropping t<25 hurt SME returns)
IPO_MIN_BASE_MAIN = 25         # Main board Rule B waits past 30-day anchor lock-in unlock

# SME Bull light quality gates (proven: +1.8%/yr CAGR & higher Sharpe on 20-slot book)
SME_MIN_VOL = 2.0              # breakout volume >= 2.0x 50-day median
SME_MIN_PROM = 50.0            # promoter holding >= 50% (when shareholding data is on file)
SME_MIN_QUALITY = 45.0         # soft reference floor for top-quality SME breakouts


def lin_score(val, good: float, bad: float, max_pts: float, default_frac: float = 0.5) -> pd.Series:
    """Linear score in [0, max_pts]. If good < bad, lower values score higher.
    NaNs receive default_frac * max_pts so missing fundamentals stay neutral."""
    s = pd.Series(val, dtype="float64")
    frac = (bad - s) / (bad - good) if good < bad else (s - bad) / (good - bad)
    return frac.clip(0.0, 1.0).fillna(default_frac) * max_pts


def bell_score(val, lo_ok: float, hi_ok: float, lo_bad: float, hi_bad: float,
               max_pts: float, default_frac: float = 0.5) -> pd.Series:
    """Sweet-spot score: max_pts inside [lo_ok, hi_ok], tapering linearly to 0 outside [lo_bad, hi_bad]."""
    s = pd.Series(val, dtype="float64")
    left = ((s - lo_bad) / max(lo_ok - lo_bad, 1e-9)).clip(0.0, 1.0)
    right = ((hi_bad - s) / max(hi_bad - hi_ok, 1e-9)).clip(0.0, 1.0)
    frac = np.where(s.isna(), np.nan, np.where(s < lo_ok, left, np.where(s > hi_ok, right, 1.0)))
    return pd.Series(frac, index=s.index, dtype="float64").fillna(default_frac) * max_pts


def _col(df: pd.DataFrame, name: str, default=np.nan) -> pd.Series:
    if name in df.columns:
        return pd.Series(df[name], index=df.index)
    return pd.Series(default, index=df.index)


def score_nextbull(df: pd.DataFrame) -> pd.Series:
    """Next Bull V2 Quality Score (0-100):
      30 pts  Smooth trend: vol63 sweet-spot 28-55% (10), r2_63 smoothness (12), pos_days_63 (8)
      35 pts  Tight non-extended entry: tight10 (15), ext20 (10), ret1m (10)
      25 pts  Valuation & quality: P/S (8), P/B (4), sales_g (5), ROCE (4), promoter (4)
      10 pts  Size & ownership: mcap Rs 300-5,000cr (6), institutions (4)
      Penalties: loss-making (-6), 3y neg CFO (-6), promoters cut >2pp (-6), top-15% crowded tv (-4)
    """
    if df.empty:
        return pd.Series(dtype="float64", index=df.index)

    # 1. Trend Quality & Smoothness (30 pts)
    p_vol = bell_score(_col(df, "vol63"), 0.28, 0.55, 0.12, 0.90, 10.0)
    p_r2 = lin_score(_col(df, "r2_63"), good=0.70, bad=0.10, max_pts=12.0)
    p_pos = lin_score(_col(df, "pos_days_63"), good=0.58, bad=0.44, max_pts=8.0)

    # 2. Entry Tightness & Non-Chasing (35 pts)
    p_t10 = lin_score(_col(df, "tight10"), good=0.06, bad=0.22, max_pts=15.0)
    ext20 = pd.to_numeric(_col(df, "ext20"), errors="coerce")
    ext20_pen = pd.Series(np.where(ext20.isna(), np.nan,
                                   np.where(ext20 < -0.05, 0.25, np.maximum(0.0, ext20 - 0.03))),
                          index=df.index, dtype="float64")
    p_e20 = lin_score(ext20_pen, good=0.02, bad=0.22, max_pts=10.0)
    ret1m = pd.to_numeric(_col(df, "ret1m"), errors="coerce")
    ret1m_pen = pd.Series(np.where(ret1m.isna(), np.nan,
                                   np.where(ret1m < -0.08, 0.35, np.maximum(0.0, ret1m - 0.06))),
                          index=df.index, dtype="float64")
    p_r1m = lin_score(ret1m_pen, good=0.06, bad=0.35, max_pts=10.0)

    # 3. Valuation & Fundamental Quality (25 pts)
    p_ps = lin_score(_col(df, "ps"), good=1.0, bad=4.5, max_pts=8.0)
    p_pb = lin_score(_col(df, "pb"), good=1.5, bad=5.5, max_pts=4.0)
    p_sg = lin_score(_col(df, "sales_g"), good=0.25, bad=-0.05, max_pts=5.0)
    p_roce = lin_score(_col(df, "roce"), good=15.0, bad=3.0, max_pts=4.0)
    p_prom = lin_score(_col(df, "prom"), good=55.0, bad=25.0, max_pts=4.0)

    # 4. Size & Institutional Hygiene (10 pts)
    p_size = bell_score(_col(df, "mcap_cr"), 300.0, 5000.0, 50.0, 20000.0, 6.0)
    p_inst = lin_score(_col(df, "inst"), good=5.0, bad=0.5, max_pts=4.0)

    # Soft penalties
    has_fund = _col(df, "has_fund", False).fillna(False).astype(bool)
    np_val = pd.to_numeric(_col(df, "np"), errors="coerce")
    cfo3_neg = _col(df, "cfo3_neg", False).fillna(False).astype(bool)
    prom_chg = pd.to_numeric(_col(df, "prom_chg"), errors="coerce")
    tv_pct = pd.to_numeric(_col(df, "tv_pct"), errors="coerce")
    pen = (np.where(has_fund & (np_val <= 0), 6.0, 0.0)
           + np.where(cfo3_neg, 6.0, 0.0)
           + np.where(prom_chg < -2.0, 6.0, 0.0)
           + np.where(tv_pct >= 85.0, 4.0, 0.0))

    raw = p_vol + p_r2 + p_pos + p_t10 + p_e20 + p_r1m + p_ps + p_pb + p_sg + p_roce + p_prom + p_size + p_inst - pen
    return raw.clip(0.0, 100.0).round(1)


def score_ipo(df: pd.DataFrame) -> pd.Series:
    """IPO Watch V2 Quality Score (0-100):
      25 pts  Small listing market cap (SME Rs 100-450cr / Main Rs 700-4,500cr)
      20 pts  Lock-in maturity (t >= 65 post-90d unlock: 20, t 25-64: 12, t < 25: 2)
      25 pts  Unextended base (ext20: 15, rel_list vs Nifty 500: 10)
      10 pts  Uncrowded turnover (med20_tv_cr)
      20 pts  Balance sheet & profitability (D/E: 8, ROCE: 6, OPM: 6)
    """
    if df.empty:
        return pd.Series(dtype="float64", index=df.index)

    is_sme = _col(df, "board", "MAIN").astype(str).str.upper() == "SME"
    mcap = _col(df, "mcap_list_cr")
    p_mcap = pd.Series(np.where(is_sme,
                                lin_score(mcap, good=100.0, bad=450.0, max_pts=25.0),
                                lin_score(mcap, good=700.0, bad=4500.0, max_pts=25.0)),
                       index=df.index, dtype="float64")
    t_val = pd.to_numeric(_col(df, "t"), errors="coerce")
    p_t = pd.Series(np.where(t_val.isna(), 10.0,
                             np.where(t_val >= 65, 20.0, np.where(t_val >= 25, 12.0, 2.0))),
                    index=df.index, dtype="float64")
    p_ext = lin_score(_col(df, "ext20"), good=0.04, bad=0.25, max_pts=15.0)
    p_rel = lin_score(_col(df, "rel_list"), good=0.05, bad=0.65, max_pts=10.0)
    tv = _col(df, "med20_tv_cr")
    p_crwd = pd.Series(np.where(is_sme,
                                lin_score(tv, good=0.25, bad=3.5, max_pts=10.0),
                                lin_score(tv, good=2.0, bad=35.0, max_pts=10.0)),
                       index=df.index, dtype="float64")
    p_de = lin_score(_col(df, "de"), good=0.4, bad=2.0, max_pts=8.0)
    p_roce = lin_score(_col(df, "roce"), good=18.0, bad=5.0, max_pts=6.0)
    p_opm = lin_score(_col(df, "opm"), good=0.15, bad=0.03, max_pts=6.0)
    return (p_mcap + p_t + p_ext + p_rel + p_crwd + p_de + p_roce + p_opm).clip(0.0, 100.0).round(1)


def score_sme(df: pd.DataFrame) -> pd.Series:
    """SME Bull V2 Quality Score (0-100):
      46 pts  Tight non-extended base: 120d base width (22), ret1m (14), ext50 (10)
      24 pts  Breakout conviction & smoothness: vratio (14), vol63 sweet-spot 35-65% (10)
      30 pts  Ownership & health: promoter holding (16), D/E (8), profitable last FY (6)
    """
    if df.empty:
        return pd.Series(dtype="float64", index=df.index)

    p_bw = lin_score(_col(df, "base_w"), good=0.35, bad=1.10, max_pts=22.0)
    p_r1m = lin_score(_col(df, "ret1m"), good=0.08, bad=0.35, max_pts=14.0)
    p_e50 = lin_score(_col(df, "ext50"), good=0.10, bad=0.35, max_pts=10.0)
    p_vrat = lin_score(_col(df, "vratio"), good=4.0, bad=1.5, max_pts=14.0)
    p_vol = bell_score(_col(df, "vol63"), 0.35, 0.65, 0.15, 1.15, 10.0)
    p_prom = lin_score(_col(df, "prom"), good=68.0, bad=38.0, max_pts=16.0)
    p_de = lin_score(_col(df, "de"), good=0.4, bad=2.0, max_pts=8.0)
    has_fund = _col(df, "has_fund", False).fillna(False).astype(bool)
    np_val = pd.to_numeric(_col(df, "np"), errors="coerce")
    p_prof = pd.Series(np.where(has_fund & np_val.notna(), np.where(np_val > 0, 6.0, 0.0), 3.0),
                       index=df.index, dtype="float64")
    return (p_bw + p_r1m + p_e50 + p_vrat + p_vol + p_prom + p_de + p_prof).clip(0.0, 100.0).round(1)
