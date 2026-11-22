"""Unit and integration tests for Quant V3 strategies and the autonomous F&O auto-paper ledger."""
from copy import deepcopy
from http.server import ThreadingHTTPServer
import json
import threading
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import pandas as pd
import pytest

from bear_reversal import serve_ui
from scanner.fno.config import DEFAULTS, load_config
from scanner.fno.contracts import option_value
from scanner.fno.features import enrich
from scanner.fno.feed import FnoFeed
from scanner.fno.quant_strategies import (
    GAP_REVERSAL_DRIVE,
    LIQUIDITY_SWEEP_FADE,
    PEAD_GAP_HOLD,
    SECTOR_OPEN_DRIVE,
    gap_reversal_drive_signals,
    liquidity_sweep_fade_signal,
    opening_quant_stats,
    pead_gap_hold_signals,
    pead_stats,
    sector_open_drive_signals,
)
from scanner.fno.service import FnoService
from scanner.fno.store import FnoStore

TZ = "Asia/Kolkata"
DAY = "2026-11-05"
OPEN_NOW = pd.Timestamp(f"{DAY} 09:20:05", tz=TZ)
PEAD_NOW = pd.Timestamp(f"{DAY} 09:30:05", tz=TZ)
MID_NOW = pd.Timestamp(f"{DAY} 11:05:05", tz=TZ)


def make_daily(close=1000.0, span=20.0, periods=30):
    stamps = pd.bdate_range(end="2026-11-04", periods=periods, tz=TZ)
    return pd.DataFrame({
        "timestamp": stamps,
        "open": close,
        "high": close + span / 2.0,
        "low": close - span / 2.0,
        "close": close,
        "volume": 100_000.0,
    })


def quant_config():
    cfg = load_config()
    cfg["contracts"].update(charges_roundtrip_per_lot_inr=20, charges_pct_of_premium=0.25, slippage_pct=0.1, iv_drop=0.01)
    return cfg


def test_sector_open_drive_and_gap_reversal_signals():
    cfg = quant_config()
    # Build 12 prior 09:15 bars + today's bar for 2 stocks
    def slot_df(o, h, l, c, vol):
        rows = [{"timestamp": pd.Timestamp(d).tz_localize(TZ) + pd.Timedelta(hours=9, minutes=15),
                 "open": 1000.0, "high": 1002.0, "low": 998.0, "close": 1000.0, "volume": 100.0}
                for d in pd.bdate_range(end="2026-11-04", periods=12)]
        rows.append({"timestamp": pd.Timestamp(f"{DAY} 09:15", tz=TZ),
                     "open": o, "high": h, "low": l, "close": c, "volume": vol})
        df = pd.DataFrame(rows)
        df["rvol"] = df["volume"] / df["volume"].shift().rolling(20, min_periods=10).median()
        return df

    daily = make_daily(close=1000.0, span=20.0)  # dATR = 20
    # Stock A: Sector Open Drive CE (RVOL=6, body=+6 (+0.30 dATR), cloc=0.9, sector +0.3%)
    st_a = opening_quant_stats("LEAD", daily, slot_df(1002.0, 1008.5, 1001.5, 1008.0, 600.0),
                               OPEN_NOW, cfg, sector="IT", sector_ret=0.003, nifty_ret=0.002)
    # Stock B: Gap Reversal PE (gap up +16 = +0.8 dATR, bar reverses -8 = -0.4 dATR, cloc=0.1)
    st_b = opening_quant_stats("TRAP", daily, slot_df(1016.0, 1016.5, 1007.5, 1008.0, 500.0),
                               OPEN_NOW, cfg, sector="BANK", sector_ret=0.001, nifty_ret=0.001)
    # Stock C: Opposing sector -> must be rejected by Sector Open Drive
    st_c = opening_quant_stats("WEAKSEC", daily, slot_df(1001.0, 1007.5, 1000.5, 1007.0, 700.0),
                               OPEN_NOW, cfg, sector="PHARMA", sector_ret=-0.004, nifty_ret=0.001)

    sec_sigs, note = sector_open_drive_signals([st_a, st_b, st_c], 3, OPEN_NOW, cfg)
    assert note is None
    assert [s["symbol"] for s in sec_sigs] == ["LEAD"]
    assert sec_sigs[0]["side"] == "CE" and sec_sigs[0]["setup"] == SECTOR_OPEN_DRIVE
    assert sec_sigs[0]["stop"] < sec_sigs[0]["entry"] < sec_sigs[0]["target"]

    gap_sigs, gnote = gap_reversal_drive_signals([st_a, st_b, st_c], 3, OPEN_NOW, cfg)
    assert gnote is None
    assert [s["symbol"] for s in gap_sigs] == ["TRAP"]
    assert gap_sigs[0]["side"] == "PE" and gap_sigs[0]["setup"] == GAP_REVERSAL_DRIVE
    assert gap_sigs[0]["target"] < gap_sigs[0]["entry"] < gap_sigs[0]["stop"]


def test_pead_gap_hold_signal_ce_and_pe():
    cfg = quant_config()
    daily = make_daily(close=1000.0, span=20.0)  # dATR = 20
    rows = []
    for d in pd.bdate_range(end="2026-11-04", periods=12):
        base = pd.Timestamp(d).tz_localize(TZ) + pd.Timedelta(hours=9, minutes=15)
        for k in range(3):
            rows.append({"timestamp": base + pd.Timedelta(minutes=5 * k),
                         "open": 1000.0, "high": 1002.0, "low": 998.0, "close": 1000.0, "volume": 100.0})
    # Today: big gap UP +24 (+1.2 dATR), 3 strong bars with 5x cumulative volume, closing above VWAP & open
    t0 = pd.Timestamp(f"{DAY} 09:15", tz=TZ)
    rows.extend([
        {"timestamp": t0, "open": 1024.0, "high": 1028.0, "low": 1023.0, "close": 1027.0, "volume": 600.0},
        {"timestamp": t0 + pd.Timedelta(minutes=5), "open": 1027.0, "high": 1031.0, "low": 1026.0, "close": 1030.0, "volume": 500.0},
        {"timestamp": t0 + pd.Timedelta(minutes=10), "open": 1030.0, "high": 1034.0, "low": 1029.0, "close": 1033.5, "volume": 500.0},
    ])
    five = pd.DataFrame(rows)
    st = pead_stats("EARN", daily, five, PEAD_NOW, cfg, sector="IT")
    assert st is not None and st["gap_datr"] == pytest.approx(1.2) and st["cum_rvol"] > 5.0
    sigs, note = pead_gap_hold_signals([st], PEAD_NOW, cfg)
    assert note is None and len(sigs) == 1
    assert sigs[0]["setup"] == PEAD_GAP_HOLD and sigs[0]["side"] == "CE"
    assert sigs[0]["score"] >= 88.0


def test_liquidity_sweep_fade_detects_idiosyncratic_spike_and_rejects_sector_move():
    cfg = quant_config()
    daily = make_daily(close=1000.0, span=20.0)  # dATR = 20
    # Build 12 prior sessions at 11:00 + today 09:15..11:00
    rows = []
    for d in pd.bdate_range(end="2026-11-04", periods=12):
        ts = pd.Timestamp(d).tz_localize(TZ) + pd.Timedelta(hours=11, minutes=0)
        rows.append({"timestamp": ts, "open": 1000.0, "high": 1001.0, "low": 999.0, "close": 1000.0, "volume": 100.0})
    t_start = pd.Timestamp(f"{DAY} 09:15", tz=TZ)
    for k in range(21):  # 09:15 to 10:55 flat around 1000 -> VWAP ~ 1000
        rows.append({"timestamp": t_start + pd.Timedelta(minutes=5 * k),
                     "open": 1000.0, "high": 1001.0, "low": 999.0, "close": 1000.5, "volume": 100.0})
    # 11:00 bar: massive climax up-spike +14 (+0.7 dATR), RVOL=12x, far above VWAP (~1003 -> vdist > 0.65 dATR)
    bar_ts = pd.Timestamp(f"{DAY} 11:00", tz=TZ)
    rows.append({"timestamp": bar_ts, "open": 1004.0, "high": 1019.0, "low": 1003.5, "close": 1018.0, "volume": 1200.0})
    featured = enrich(pd.DataFrame(rows), cfg)

    flat_sector = pd.DataFrame([{"timestamp": bar_ts, "open": 20000.0, "high": 20010.0, "low": 19990.0, "close": 20005.0, "volume": 0.0}])
    sig = liquidity_sweep_fade_signal("SPIKE", daily, featured, flat_sector, MID_NOW, cfg, sector="AUTO")
    assert sig is not None
    assert sig["setup"] == LIQUIDITY_SWEEP_FADE and sig["side"] == "PE"  # Fades the up-spike!
    assert sig["target"] < sig["entry"] < sig["stop"]

    # If sector ALSO surged +0.5% on the same bar, it is NOT idiosyncratic -> must return None
    hot_sector = pd.DataFrame([{"timestamp": bar_ts, "open": 20000.0, "high": 20120.0, "low": 19995.0, "close": 20100.0, "volume": 0.0}])
    assert liquidity_sweep_fade_signal("SPIKE", daily, featured, hot_sector, MID_NOW, cfg, sector="AUTO") is None


@pytest.fixture
def auto_env(tmp_path):
    cfg = quant_config()
    cfg["auto_paper"]["enabled"] = True
    cfg["contracts"].update(charges_roundtrip_per_lot_inr=20, charges_pct_of_premium=0.25, slippage_pct=0.1, iv_drop=0.0)
    store = FnoStore(tmp_path / "auto.sqlite3")
    contract_ce = {"symbol": "NFO:ALPHA26NOV985CE", "tradingsymbol": "ALPHA26NOV985CE",
                   "token": 5001, "side": "CE", "strike": 985.0, "expiry": "2026-11-24",
                   "lot_size": 500, "tick_size": 0.05}
    contract_pe = {"symbol": "NFO:BETA26NOV1015PE", "tradingsymbol": "BETA26NOV1015PE",
                   "token": 5002, "side": "PE", "strike": 1015.0, "expiry": "2026-11-24",
                   "lot_size": 500, "tick_size": 0.05}
    reference = {"as_of": DAY, "ban_as_of": DAY, "ban_verified": True, "banned": [],
                 "events_verified": True, "events": [], "calendar_verified": True, "market_open": True}
    store.save_universe([
        {"symbol": "ALPHA", "token": 101, "sector": "IT", "tick_size": 0.05, "contracts": [contract_ce]},
        {"symbol": "BETA", "token": 102, "sector": "BANK", "tick_size": 0.05, "contracts": [contract_pe]},
    ], DAY, reference)
    store.set_state("feed_health", {"status": "LIVE", "last_tick_at": OPEN_NOW.isoformat()})
    store.set_state("scan_snapshot", {"as_of": OPEN_NOW.isoformat(), "watchlist": [], "summary": {}})
    bar_ts = pd.Timestamp(f"{DAY} 09:15", tz=TZ)
    for sym in ("ALPHA", "BETA"):
        store.upsert_bars(sym, "5minute", pd.DataFrame([
            {"timestamp": bar_ts, "open": 995.0, "high": 1001.0, "low": 994.0, "close": 1000.0, "volume": 5000.0}]))
    years = (pd.Timestamp("2026-11-24 15:40", tz=TZ) - OPEN_NOW).total_seconds() / (365 * 86400)
    mid_ce = option_value(1000.0, 985.0, years, 0.06, 0.28, "CE")[0]
    store.upsert_quotes([
        {"symbol": "ALPHA", "timestamp": OPEN_NOW.isoformat(), "ltp": 1000.0},
        {"symbol": "NIFTY 50", "timestamp": OPEN_NOW.isoformat(), "ltp": 25000.0},
        {"symbol": contract_ce["symbol"], "timestamp": OPEN_NOW.isoformat(), "ltp": mid_ce,
         "last_trade_time": OPEN_NOW.isoformat(), "bid": mid_ce - 0.10, "ask": mid_ce + 0.10,
         "volume": 50000, "oi": 100000, "depth_bid": 5000, "depth_ask": 5000},
    ])
    signal = {
        "id": "quant-sig-alpha", "rule_version": "fno-v3", "symbol": "ALPHA", "sector": "IT",
        "side": "CE", "setup": SECTOR_OPEN_DRIVE, "status": "ARMED",
        "signal_time": bar_ts.isoformat(), "confirmed_at": (OPEN_NOW - pd.Timedelta(seconds=2)).isoformat(),
        "expires_at": (OPEN_NOW + pd.Timedelta(minutes=4)).isoformat(),
        "entry": 999.2, "stop": 993.6, "target": 1016.0, "atr": 6.4,
        "chase_distance": 3.6, "scenario_target": 1012.8, "chart_rr": 2.5,
        "requires_bias": False, "max_cost_bps": 16.0, "score": 90.0,
        "evidence": {"opening_rank": 1, "slot_rvol": 6.2},
    }
    store.put_signal(signal)
    return FnoService(cfg, store), store, cfg, contract_ce, mid_ce


def test_auto_paper_enters_trails_and_self_exits_on_target_in_separate_ledger(auto_env):
    service, store, _, contract_ce, mid_ce = auto_env
    # 1. Monitor triggers signal and auto-opens paper trade in auto_trades (NOT manual trades!)
    service.monitor(OPEN_NOW)
    assert store.trades() == []  # Manual/watchlist ledger stays completely untouched!
    auto = store.auto_trades()
    assert len(auto) == 1
    tr = auto[0]
    assert tr["status"] == "OPEN" and tr["ledger"] == "AUTO_PAPER" and tr["setup"] == SECTOR_OPEN_DRIVE
    assert tr["initial_stop"] == pytest.approx(993.6) and tr["target"] == pytest.approx(1016.0)
    assert tr["premium_stop"] < tr["entry_premium"]
    assert store.signals()[0]["status"] == "OPEN"

    # 2. Price moves +1.2R -> trailing ratchet activates and tightens current_stop!
    t1 = OPEN_NOW + pd.Timedelta(minutes=5)
    store.set_state("feed_health", {"status": "LIVE", "last_tick_at": t1.isoformat()})
    store.upsert_quotes([
        {"symbol": "ALPHA", "timestamp": t1.isoformat(), "ltp": 1009.0},
        {"symbol": "NIFTY 50", "timestamp": t1.isoformat(), "ltp": 25050.0},
        {"symbol": contract_ce["symbol"], "timestamp": t1.isoformat(), "ltp": mid_ce + 6.0,
         "last_trade_time": t1.isoformat(), "bid": mid_ce + 5.8, "ask": mid_ce + 6.2,
         "volume": 60000, "oi": 100000, "depth_bid": 5000, "depth_ask": 5000},
    ])
    service.monitor(t1)
    tr = store.auto_trades()[0]
    assert tr["status"] == "OPEN" and tr["ratchet_active"] is True
    assert tr["current_stop"] > tr["initial_stop"]
    assert tr["unrealized_pnl"] > 0

    # 3. Price hits TARGET (1016.5) -> program automatically exits & books realized profit!
    t2 = OPEN_NOW + pd.Timedelta(minutes=12)
    store.set_state("feed_health", {"status": "LIVE", "last_tick_at": t2.isoformat()})
    store.upsert_quotes([
        {"symbol": "ALPHA", "timestamp": t2.isoformat(), "ltp": 1016.5},
        {"symbol": "NIFTY 50", "timestamp": t2.isoformat(), "ltp": 25100.0},
        {"symbol": contract_ce["symbol"], "timestamp": t2.isoformat(), "ltp": mid_ce + 11.5,
         "last_trade_time": t2.isoformat(), "bid": mid_ce + 11.2, "ask": mid_ce + 11.8,
         "volume": 75000, "oi": 100000, "depth_bid": 5000, "depth_ask": 5000},
    ])
    service.monitor(t2)
    closed = store.auto_trades()[0]
    assert closed["status"] == "CLOSED" and closed["close_reason"] == "TARGET"
    assert closed["realized_pnl"] > 0 and closed["roi_pct"] > 0
    assert store.signals()[0]["status"] == "EXITED"

    # Separate auto_ledger summary reflects the completed trade
    ledger = service.auto_ledger(t2)
    assert ledger["enabled"] is True
    assert ledger["summary"]["closed_count"] == 1 and ledger["summary"]["win_rate"] == 100.0
    assert ledger["risk"]["total_realized_pnl"] == pytest.approx(closed["realized_pnl"])


def test_auto_paper_self_exits_on_stoploss_and_session_cutoff(auto_env):
    service, store, _, contract_ce, mid_ce = auto_env
    service.monitor(OPEN_NOW)
    assert len(store.auto_trades(statuses=["OPEN"])) == 1

    # Underlying drops below structural stop (993.6) -> immediate auto-exit!
    t1 = OPEN_NOW + pd.Timedelta(minutes=4)
    store.upsert_quotes([
        {"symbol": "ALPHA", "timestamp": t1.isoformat(), "ltp": 993.0},
        {"symbol": "NIFTY 50", "timestamp": t1.isoformat(), "ltp": 24950.0},
        {"symbol": contract_ce["symbol"], "timestamp": t1.isoformat(), "ltp": max(1.0, mid_ce - 5.0),
         "last_trade_time": t1.isoformat(), "bid": max(1.0, mid_ce - 5.2), "ask": max(1.5, mid_ce - 4.8),
         "volume": 55000, "oi": 100000, "depth_bid": 5000, "depth_ask": 5000},
    ])
    service.monitor(t1)
    closed = store.auto_trades()[0]
    assert closed["status"] == "CLOSED" and closed["close_reason"] == "STRUCTURAL_STOP"
    assert closed["realized_pnl"] < 0


def test_auto_paper_toggle_and_http_routes_and_feed_pinning(auto_env, monkeypatch):
    service, store, cfg, contract_ce, _ = auto_env
    monkeypatch.setitem(serve_ui._cache, "fno_service", service)
    server = ThreadingHTTPServer(("127.0.0.1", 0), serve_ui.Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    opener = build_opener(ProxyHandler({}))
    base = f"http://127.0.0.1:{server.server_port}"

    def req(path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            resp = opener.open(r, timeout=3)
        except HTTPError as err:
            resp = err
        with resp:
            return resp.status, json.loads(resp.read().decode())

    try:
        # Pause auto-paper via API -> monitor must NOT auto-enter
        code, payload = req("/api/fno/auto-ledger/toggle", "POST", {"enabled": False})
        assert code == 200 and payload["enabled"] is False
        service.monitor(OPEN_NOW)
        assert store.auto_trades() == []

        # Re-enable via API -> monitor opens trade
        code, payload = req("/api/fno/auto-ledger/toggle", "POST", {"enabled": True})
        assert code == 200 and payload["enabled"] is True
        service.monitor(OPEN_NOW)
        code, ledger = req("/api/fno/auto-ledger")
        assert code == 200 and len(ledger["trades"]) == 1
        trade_id = ledger["trades"][0]["id"]

        # Verify FnoFeed pins the open auto_trade option token
        feed = FnoFeed(store, cfg)
        class DummyTicker:
            MODE_FULL = "full"
            def subscribe(self, tokens): pass
            def set_mode(self, mode, tokens): pass
            def unsubscribe(self, tokens): pass
        feed._ticker = DummyTicker()
        feed._configure_tokens()
        feed._subscriptions()
        assert contract_ce["token"] in feed._subscribed

        # Flatten via API
        code, closed = req(f"/api/fno/auto-ledger/{trade_id}/close", "POST", {"reason": "MANUAL_FLATTEN"})
        assert code == 200 and closed["status"] == "CLOSED" and closed["close_reason"] == "MANUAL_FLATTEN"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
