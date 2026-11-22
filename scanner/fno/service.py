"""Persistent alert lifecycle and paper/manual ledger. Never places orders."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import math
import json
from pathlib import Path
import threading
import uuid

import pandas as pd

from .config import database_path, exit_policy, load_config
from .contracts import (chase_limit, estimated_charges, evaluate_contract, local_time, quote_age,
                        select_contract)
from .store import FnoStore

_THREAD_LOCK = threading.RLock()


def _finite(value, name: str, positive=True) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        number = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"{name} must be a number") from None
    if not math.isfinite(number) or (positive and number <= 0):
        raise ValueError(f"{name} must be finite and {'positive' if positive else 'numeric'}")
    return number


def _has_price(quote, field):
    try:
        _finite((quote or {}).get(field), field)
        return True
    except ValueError:
        return False


class FnoService:
    def __init__(self, config=None, store=None):
        self.config = config if config is not None else load_config()
        self.store = store if store is not None else FnoStore(database_path(self.config))
        self.lock_path = Path(self.store.path).with_suffix(".service.lock")
        self._memo = threading.local()

    @contextmanager
    def _one_universe_read(self):
        """Load the large universe record once per operation instead of once per signal.

        Eligibility is rechecked for every active signal about once a second, so
        repeated loads would otherwise delay entry and exit alerts.
        """
        nested = getattr(self._memo, "active", False)
        if not nested:
            self._memo.active, self._memo.universe = True, None
        try:
            yield
        finally:
            if not nested:
                self._memo.active, self._memo.universe = False, None

    def _universe(self) -> dict:
        if getattr(self._memo, "active", False):
            if self._memo.universe is None:
                self._memo.universe = self.store.universe()
            return self._memo.universe
        return self.store.universe()

    @contextmanager
    def _locked(self):
        # HTTP server and scanner worker are separate processes. Serialize their
        # read/modify/write lifecycles without blocking ordinary read-only views.
        with _THREAD_LOCK:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            with self.lock_path.open("a+b") as lock_file:
                lock_file.seek(0, 2)
                if lock_file.tell() == 0:
                    lock_file.write(b"0")
                    lock_file.flush()
                lock_file.seek(0)
                import os
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                    try:
                        yield
                    finally:
                        lock_file.seek(0)
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file, fcntl.LOCK_EX)
                    try:
                        yield
                    finally:
                        fcntl.flock(lock_file, fcntl.LOCK_UN)

    def _references(self, now) -> dict:
        reference = dict(self._universe().get("reference") or {})
        manual = self.store.get_state("references", {}) or {}
        if manual.get("as_of") == local_time(now).date().isoformat():
            reference.update(manual)
        return reference

    def _entry_start(self, signal: dict | None) -> str:
        """Strategy-specific entry window start."""
        setup = signal.get("setup") if signal else None
        if setup in ("OPENING_DRIVE", "SECTOR_OPEN_DRIVE", "GAP_REVERSAL_DRIVE"):
            return self.config["opening_drive"]["entry_start"]
        if setup == "PEAD_GAP_HOLD":
            return "09:30"
        if setup == "LIQUIDITY_SWEEP_FADE":
            return self.config.get("quant", {}).get("liquidity_sweep_fade", {}).get("entry_start", "09:40")
        return self.config["session"]["entry_start"]

    def _fast_cross_section(self, signal: dict | None) -> bool:
        return bool(signal and signal.get("setup") in (
            "OPENING_DRIVE", "SECTOR_OPEN_DRIVE", "GAP_REVERSAL_DRIVE", "PEAD_GAP_HOLD"))

    def _entry_reasons(self, symbol: str, now, quotes=None, entry_start=None,
                       snapshot_required=True) -> list[str]:
        now = local_time(now)
        cfg = self.config
        reasons = []
        clock = now.strftime("%H:%M")
        start = entry_start or cfg["session"]["entry_start"]
        if now.dayofweek >= 5 or not start <= clock <= cfg["session"]["last_entry"]:
            reasons.append("Outside configured entry session")
        universe = self._universe()
        today = now.date().isoformat()
        if universe.get("as_of") != today:
            reasons.append("Universe reference is not current")
        reference = self._references(now)
        ban_date = reference.get("ban_as_of", reference.get("as_of"))
        if not reference.get("ban_verified") or ban_date != today:
            reasons.append("Current F&O ban list is unverified")
        if symbol in reference.get("banned", []):
            reasons.append("Stock is in F&O ban")
        if cfg["eligibility"]["require_calendar"]:
            if not reference.get("calendar_verified"):
                reasons.append("Trading calendar is unverified")
            elif reference.get("market_open") is False:
                reasons.append("Exchange session is closed")
        if cfg["eligibility"]["require_event_review"] and not reference.get("events_verified"):
            reasons.append("Event reference is unverified")
        for event in reference.get("events", []):
            if isinstance(event, str) and event == symbol:
                reasons.append("Scheduled stock event")
            elif isinstance(event, dict) and event.get("symbol") == symbol and str(event.get("date", today))[:10] == today:
                reasons.append("Scheduled stock event")
        health = self.store.get_state("feed_health", {}) or {}
        snapshot = self.store.get_state("scan_snapshot", {}) or {}
        if snapshot_required and quote_age({"timestamp": snapshot.get("as_of")}, now) > 90:
            reasons.append("Scanner snapshot is stale")
        if health.get("status") != "LIVE" or quote_age({"timestamp": health.get("last_tick_at", health.get("updated_at"))}, now) > cfg["eligibility"]["feed_age_seconds"]:
            reasons.append("Live feed is not healthy")
        monitor = self.store.get_state("monitor_health", {}) or {}
        if monitor and (monitor.get("status") != "LIVE" or quote_age({"timestamp": monitor.get("updated_at")}, now) > 10):
            reasons.append("Exit monitor is impaired")
        quotes = quotes if quotes is not None else self.store.quotes()
        for key, label in ((symbol, "Underlying"), (cfg["data"]["benchmark"], "Benchmark")):
            if quote_age(quotes.get(key), now) > cfg["eligibility"]["underlying_quote_age_seconds"]:
                reasons.append(f"{label} quote is stale or missing")
            try:
                _finite((quotes.get(key) or {}).get("ltp"), f"{label} price")
            except ValueError:
                reasons.append(f"{label} price is invalid or missing")
        bars = self.store.read_bars(symbol, "5minute", limit=3)
        if bars.empty or (now - local_time(bars.iloc[-1]["timestamp"]) - pd.Timedelta(minutes=5)).total_seconds() > cfg["data"]["max_bar_age_seconds"]:
            reasons.append("Underlying candles are stale or missing")
        return list(dict.fromkeys(reasons))

    def _risk(self, now) -> dict:
        now = local_time(now)
        key = "risk_session:" + now.date().isoformat()
        session = self.store.get_state(key)
        if session is None:
            capital = float(self.config["risk"]["reference_capital"])
            session = {"capital": capital, "unit": capital * self.config["risk"]["per_trade_pct"] / 100}
            self.store.set_state(key, session)
        cfg = self.config["risk"]
        trades = self.store.trades()
        opened = [t for t in trades if t["status"] in ("OPEN", "EXIT_DUE")]
        realized = sum(float(t.get("realized_pnl", 0)) for t in trades
                       if t["status"] == "CLOSED" and str(t.get("closed_at", ""))[:10] == now.date().isoformat())
        loss_limit = min(session["capital"] * cfg["daily_loss_pct"] / 100, session["unit"] * cfg["daily_loss_r"])
        return {"reference_capital": session["capital"], "risk_unit": session["unit"],
                "realized_pnl": realized, "daily_loss_limit": loss_limit,
                "halted": realized <= -loss_limit, "positions": len(opened),
                "open_risk": sum(float(t["planned_risk"]) for t in opened),
                "premium_paid": sum(float(t["entry_premium"]) * int(t["quantity"]) for t in opened)}

    def _portfolio_reasons(self, signal, contract, now, quantity=None) -> list[str]:
        cfg = self.config["risk"]
        risk = self._risk(now)
        reasons = []
        opened = self.store.trades(statuses=["OPEN", "EXIT_DUE"])
        if risk["halted"]:
            reasons.append("Daily loss halt")
        if len(opened) >= cfg["max_positions"]:
            reasons.append("Maximum open positions reached")
        if any(t["symbol"] == signal["symbol"] for t in opened):
            reasons.append("Position already open in stock")
        sector = signal.get("sector", "UNMAPPED")
        if cfg["one_per_sector"] and sector != "UNMAPPED" and any(t.get("sector") == sector for t in opened):
            reasons.append("Position already open in this sector")
        for trade in self.store.trades(statuses=["CLOSED"]):
            if trade["symbol"] == signal["symbol"] and (local_time(now) - local_time(trade["closed_at"])).total_seconds() < cfg["cooldown_minutes"] * 60:
                reasons.append("Post-exit cooldown")
                break
        if contract and contract.get("loss_per_lot"):
            qty = int(quantity if quantity is not None else contract.get("quantity", 0))
            lots = qty / int(contract["lot_size"])
            planned = lots * contract["loss_per_lot"]
            if planned > risk["risk_unit"] + .01:
                reasons.append("Per-trade risk limit exceeded")
            if risk["open_risk"] + planned > risk["reference_capital"] * cfg["max_open_risk_pct"] / 100 + .01:
                reasons.append("Aggregate open-risk limit exceeded")
            if risk["premium_paid"] + qty * contract["ask"] > risk["reference_capital"] * cfg["max_total_premium_pct"] / 100 + .01:
                reasons.append("Aggregate premium limit exceeded")
        return list(dict.fromkeys(reasons))

    def _eligibility(self, signal, stock, quotes, now) -> dict:
        try:
            spot = _finite((quotes.get(signal["symbol"]) or {}).get("ltp"), "Underlying price")
        except ValueError:
            spot = float(signal["entry"])
        frozen = signal.get("contract") if signal.get("status") == "TRIGGERED" else None
        if frozen:
            active = next((c for c in stock.get("contracts", []) if c["symbol"] == frozen["symbol"]), None)
            contract = evaluate_contract(active, quotes.get(active["symbol"], {}), signal, spot, now, self.config) if active else None
            reasons = contract["reasons"][:] if contract else ["Triggered contract is no longer active"]
        else:
            contract, reasons = select_contract(stock.get("contracts", []), quotes, signal, spot, now, self.config)
        reasons += self._entry_reasons(signal["symbol"], now, quotes, self._entry_start(signal),
                                       not self._fast_cross_section(signal))
        reasons += self._portfolio_reasons(signal, contract, now)
        score = float(signal.get("score", 0)) + (float(contract.get("contract_score", 0)) if contract and contract.get("eligible") else 0)
        if score < self.config["eligibility"]["min_score"]:
            reasons.append("Quality score below alert threshold")
        if contract:
            signal["contract"] = contract
        signal["total_score"] = min(100, score)
        return {"ok": not reasons, "reasons": list(dict.fromkeys(reasons)),
                "quantity": int(contract.get("quantity", 0)) if contract else 0}

    def status(self, now=None) -> dict:
        now = local_time(now)
        universe = self.store.universe()
        snapshot = self.store.get_state("scan_snapshot", {}) or {}
        health = self.store.get_state("feed_health", {}) or {}
        warnings = []
        if not universe.get("stocks"):
            warnings.append("No F&O universe. Run python -m scanner fno sync.")
        if not snapshot:
            warnings.append("No scan yet. Run python -m scanner fno run.")
        elif quote_age({"timestamp": snapshot.get("as_of")}, now) > 90:
            warnings.append("Scanner snapshot is stale; new entries are suspended.")
        if health.get("status") != "LIVE" or quote_age({"timestamp": health.get("last_tick_at", health.get("updated_at"))}, now) > self.config["eligibility"]["feed_age_seconds"]:
            warnings.append("Live quote monitoring is unavailable or stale.")
        monitor = self.store.get_state("monitor_health", {}) or {}
        if monitor and (monitor.get("status") != "LIVE" or quote_age({"timestamp": monitor.get("updated_at")}, now) > 10):
            warnings.append("Exit monitor is impaired; new entries are suspended.")
        failures = snapshot.get("summary", {}).get("errors", [])
        if failures:
            warnings.append(f"{len(failures)} stocks could not be analyzed; inspect the watchlist reasons.")
        from .quant_strategies import QUANT_STRATEGY_INFO
        auto_summary = self._auto_status_summary(now)
        return {"status": "READY" if not warnings else "WAITING", "as_of": snapshot.get("as_of"),
                "now": now.isoformat(), "feed": health, "universe_count": len(universe.get("stocks", [])),
                "reference": self._references(now),
                "config": {"session": self.config["session"], "risk": self.config["risk"],
                           "setups": self.config["setup"]["enabled"],
                           "opening_drive": self.config["opening_drive"],
                           "quant": self.config.get("quant", {}),
                           "auto_paper": self.config.get("auto_paper", {}),
                           "exit": self.config["exit"]},
                "opening_drive": self._opening_summary(now),
                "pead_scan": self._pead_summary(now),
                "auto_paper": auto_summary,
                "quant_strategies": QUANT_STRATEGY_INFO,
                "warnings": warnings, "version": self.config["version"], "monitor": monitor}

    def _opening_setups_enabled(self) -> set[str]:
        enabled = set(self.config["setup"]["enabled"])
        active = enabled & {"SECTOR_OPEN_DRIVE", "GAP_REVERSAL_DRIVE"}
        if self.config["opening_drive"]["enabled"] and "OPENING_DRIVE" in enabled:
            active.add("OPENING_DRIVE")
        return active

    def opening_scan_pending(self, now=None) -> bool:
        """True while the 09:20 opening cross-section ranking is still owed."""
        from .opening import window as legacy_window
        from .quant_strategies import opening_window as quant_window
        now = local_time(now)
        active = self._opening_setups_enabled()
        if not active or now.dayofweek >= 5:
            return False
        win = quant_window(now, self.config) if (active - {"OPENING_DRIVE"}) else legacy_window(now, self.config)
        first, confirmed, expires = win
        if not confirmed <= now <= expires:
            return False
        state = self.store.get_state("opening_scan", {}) or {}
        ranked = (state.get("session") == first.date().isoformat() and state.get("window_open")
                  and not str(state.get("note") or "").startswith("Opening cross-section incomplete"))
        return not ranked

    def pead_scan_pending(self, now=None) -> bool:
        """True while the 09:30 PEAD gap-hold cross-section scan is still owed."""
        from .quant_strategies import PEAD_GAP_HOLD, pead_window
        now = local_time(now)
        if PEAD_GAP_HOLD not in self.config["setup"]["enabled"] or now.dayofweek >= 5:
            return False
        bar_ts, confirmed, expires = pead_window(now, self.config)
        if not confirmed <= now <= expires:
            return False
        state = self.store.get_state("pead_scan", {}) or {}
        ranked = (state.get("session") == bar_ts.date().isoformat() and state.get("window_open")
                  and not str(state.get("note") or "").startswith("PEAD cross-section incomplete"))
        return not ranked

    def _opening_summary(self, now) -> dict:
        from .opening import window as legacy_window
        from .quant_strategies import opening_window as quant_window
        active = self._opening_setups_enabled()
        first, confirmed, expires = (quant_window(now, self.config) if (active - {"OPENING_DRIVE"})
                                     else legacy_window(now, self.config))
        state = self.store.get_state("opening_scan", {}) or {}
        current = state.get("session") == first.date().isoformat()
        return {"window_open": bool(active and now.dayofweek < 5 and confirmed <= now <= expires),
                "armed": int(state.get("armed", 0)) if current else 0,
                "note": state.get("note") if current else None}

    def _pead_summary(self, now) -> dict:
        from .quant_strategies import PEAD_GAP_HOLD, pead_window
        bar_ts, confirmed, expires = pead_window(now, self.config)
        state = self.store.get_state("pead_scan", {}) or {}
        current = state.get("session") == bar_ts.date().isoformat()
        return {"window_open": bool(PEAD_GAP_HOLD in self.config["setup"]["enabled"]
                                    and now.dayofweek < 5 and confirmed <= now <= expires),
                "armed": int(state.get("armed", 0)) if current else 0,
                "note": state.get("note") if current else None}

    def _register(self, signal, stock, quotes, existing, now, subscriptions) -> None:
        """Persist a detected signal without disturbing a lifecycle it already has."""
        from .contracts import shortlist_contracts
        symbol = stock["symbol"]
        signal.setdefault("sector", stock.get("sector", "UNMAPPED"))
        if signal["id"] in existing:
            signal = existing[signal["id"]]
            if signal["status"] in ("INVALIDATED", "EXPIRED", "OPEN", "EXITED"):
                return
        else:
            signal["status"] = "ARMED"
            signal["created_at"] = now.isoformat()
            signal["version"] = self.config["version"]
        try:
            spot = _finite((quotes.get(symbol) or {}).get("ltp"), "Underlying price")
        except ValueError:
            spot = float(signal["entry"])
        options = shortlist_contracts(stock.get("contracts", []), signal["side"], spot, now, self.config)
        signal["shortlist_tokens"] = [int(c["token"]) for c in options]
        subscriptions.update(signal["shortlist_tokens"])
        signal["eligibility"] = self._eligibility(signal, stock, quotes, now)
        self.store.put_signal(signal)

    def scan_opening(self, now=None) -> dict:
        """Rank the 09:20 opening cross-section for legacy OPENING_DRIVE and Quant V3 opening setups."""
        from .opening import window as legacy_window
        from .quant_strategies import opening_window as quant_window
        now = local_time(now)
        active = self._opening_setups_enabled()
        first, confirmed, expires = (quant_window(now, self.config) if (active - {"OPENING_DRIVE"})
                                     else legacy_window(now, self.config))
        state = {"as_of": now.isoformat(), "session": first.date().isoformat(),
                 "window_open": False, "armed": 0, "note": None, "errors": []}
        if not active or now.dayofweek >= 5 or not confirmed <= now <= expires:
            return state
        state["window_open"] = True
        with self._one_universe_read():
            return self._scan_opening(now, state, active)

    def _scan_opening(self, now, state, active: set[str]) -> dict:
        from .opening import opening_drive_signals, opening_stats
        from .quant_strategies import (
            GAP_REVERSAL_DRIVE, SECTOR_OPEN_DRIVE, _bar_return,
            gap_reversal_drive_signals, opening_quant_stats, opening_window,
            sector_open_drive_signals,
        )
        universe = self._universe()
        stocks = universe.get("stocks", [])
        setup, opened = self.config["setup"], self.config["session"]["open"]
        sessions = int(setup["rvol_sessions"]) + 6
        since = now.normalize() - pd.Timedelta(days=2 * sessions + 10)
        final = now - pd.Timedelta(minutes=5, seconds=float(self.config["data"]["finalization_seconds"]))
        first, _, _ = opening_window(now, self.config)
        # Pre-load benchmark & sector opening bar returns for Sector Open Drive
        bench_name = self.config["data"]["benchmark"]
        nifty_bars = self.store.read_slot_bars(bench_name, "5minute", opened, 2, now.normalize())
        nifty_ret = _bar_return(nifty_bars, first)
        sector_rets = {}
        for item in universe.get("reference", {}).get("benchmarks", []):
            if item.get("sector"):
                sbars = self.store.read_slot_bars(item["symbol"], "5minute", opened, 2, now.normalize())
                sector_rets[item["sector"]] = _bar_return(sbars, first)

        legacy_rows, quant_rows = [], []
        need_legacy = "OPENING_DRIVE" in active
        need_quant = bool(active & {SECTOR_OPEN_DRIVE, GAP_REVERSAL_DRIVE})
        for stock in stocks:
            symbol = stock["symbol"]
            sector = stock.get("sector", "UNMAPPED")
            tick = float(stock.get("tick_size", .05))
            try:
                slot = self.store.read_slot_bars(symbol, "5minute", opened, sessions, since)
                slot = slot.loc[slot["timestamp"] <= final].reset_index(drop=True)
                baseline = slot["volume"].shift().rolling(
                    int(setup["rvol_sessions"]), min_periods=int(setup["min_rvol_sessions"])).median()
                slot["rvol"] = slot["volume"] / baseline.where(baseline > 0)
                daily = self.store.read_bars(symbol, "day", limit=350)
                daily = daily.loc[daily["timestamp"] < now.normalize()].reset_index(drop=True)
                if need_legacy:
                    legacy_rows.append(opening_stats(symbol, daily, slot, now, self.config, sector, tick))
                if need_quant:
                    sr = sector_rets.get(sector, nifty_ret)
                    quant_rows.append(opening_quant_stats(
                        symbol, daily, slot, now, self.config, sector, tick,
                        sector_ret=sr, nifty_ret=nifty_ret))
            except Exception as error:
                state["errors"].append({"symbol": symbol, "error": f"{type(error).__name__}: {error}"})

        signals, notes = [], []
        if need_legacy:
            s_leg, n_leg = opening_drive_signals(legacy_rows, len(stocks), now, self.config)
            signals.extend(s_leg)
            if n_leg:
                notes.append(n_leg)
        if SECTOR_OPEN_DRIVE in active:
            s_sec, n_sec = sector_open_drive_signals(quant_rows, len(stocks), now, self.config)
            signals.extend(s_sec)
            if n_sec:
                notes.append(n_sec)
        if GAP_REVERSAL_DRIVE in active:
            s_gap, n_gap = gap_reversal_drive_signals(quant_rows, len(stocks), now, self.config)
            signals.extend(s_gap)
            if n_gap:
                notes.append(n_gap)
        # Keep highest-score signal per symbol if both SECTOR_OPEN_DRIVE and GAP_REVERSAL_DRIVE fire
        dedup = {}
        for sig in sorted(signals, key=lambda x: (-float(x.get("score", 0)), x["symbol"])):
            dedup.setdefault(sig["symbol"], sig)
        signals = list(dedup.values())
        note = notes[0] if notes and not signals else None
        by_symbol = {stock["symbol"]: stock for stock in stocks}
        with self._locked():
            quotes = self.store.quotes()
            existing = {s["id"]: s for s in self.store.signals()}
            subscriptions = {int(item["token"] if isinstance(item, dict) else item)
                             for item in self.store.get_state("option_subscriptions", []) or []}
            for signal in signals:
                try:
                    self._register(signal, by_symbol[signal["symbol"]], quotes, existing, now, subscriptions)
                except Exception as error:
                    state["errors"].append({"symbol": signal["symbol"], "error": f"{type(error).__name__}: {error}"})
            self.store.set_state("option_subscriptions", sorted(subscriptions))
            state.update(armed=len(signals), note=note)
            self.store.set_state("opening_scan", state)
            self._advance(now, quotes, by_symbol)
        return state

    def scan_pead(self, now=None) -> dict:
        """Scan 09:30 PEAD catalyst gap-hold setups after the third 5-minute candle closes."""
        from .features import closed_bars
        from .quant_strategies import PEAD_GAP_HOLD, pead_gap_hold_signals, pead_stats, pead_window
        now = local_time(now)
        bar_ts, confirmed, expires = pead_window(now, self.config)
        state = {"as_of": now.isoformat(), "session": bar_ts.date().isoformat(),
                 "window_open": False, "armed": 0, "note": None, "errors": []}
        if (PEAD_GAP_HOLD not in self.config["setup"]["enabled"] or now.dayofweek >= 5
                or not confirmed <= now <= expires):
            return state
        state["window_open"] = True
        with self._one_universe_read():
            stocks = self._universe().get("stocks", [])
            rows = []
            for stock in stocks:
                symbol = stock["symbol"]
                try:
                    daily = self.store.read_bars(symbol, "day", limit=350)
                    daily = daily.loc[daily["timestamp"] < now.normalize()].reset_index(drop=True)
                    five = closed_bars(self.store.read_bars(symbol, "5minute", limit=2500), 5, now, self.config)
                    rows.append(pead_stats(symbol, daily, five, now, self.config,
                                           stock.get("sector", "UNMAPPED"), float(stock.get("tick_size", .05))))
                except Exception as error:
                    state["errors"].append({"symbol": symbol, "error": f"{type(error).__name__}: {error}"})
            valid_count = sum(1 for r in rows if r is not None)
            if valid_count < 0.80 * max(1, len(stocks)):
                note = f"PEAD cross-section incomplete: {valid_count} of {len(stocks)} 09:30 candles"
                signals = []
            else:
                signals, note = pead_gap_hold_signals(rows, now, self.config)
            by_symbol = {stock["symbol"]: stock for stock in stocks}
            with self._locked():
                quotes = self.store.quotes()
                existing = {s["id"]: s for s in self.store.signals()}
                subscriptions = {int(item["token"] if isinstance(item, dict) else item)
                                 for item in self.store.get_state("option_subscriptions", []) or []}
                for signal in signals:
                    try:
                        self._register(signal, by_symbol[signal["symbol"]], quotes, existing, now, subscriptions)
                    except Exception as error:
                        state["errors"].append({"symbol": signal["symbol"], "error": f"{type(error).__name__}: {error}"})
                self.store.set_state("option_subscriptions", sorted(subscriptions))
                state.update(armed=len(signals), note=note)
                self.store.set_state("pead_scan", state)
                self._advance(now, quotes, by_symbol)
            return state

    def candidates(self, now=None) -> dict:
        now = local_time(now)
        snapshot = deepcopy(self.store.get_state("scan_snapshot", {}) or {})
        snapshot.setdefault("as_of", None)
        snapshot.setdefault("watchlist", [])
        snapshot.setdefault("summary", {})
        signals = self.store.signals()
        quotes = self.store.quotes()
        snapshot["ce"], snapshot["pe"] = [], []
        stale = quote_age({"timestamp": snapshot["as_of"]}, now) > 90
        for signal in signals:
            if signal.get("status") not in ("ARMED", "TRIGGERED", "WATCH"):
                continue
            trend = not self._fast_cross_section(signal)
            reasons = self._entry_reasons(signal["symbol"], now, quotes, self._entry_start(signal), trend)
            if stale and trend:
                reasons.append("Scanner snapshot is stale")
            if now > local_time(signal["expires_at"]):
                reasons.append("Entry window expired")
            contract = signal.get("contract")
            if contract and quote_age(quotes.get(contract["symbol"]), now) > self.config["contracts"]["max_quote_age_seconds"]:
                reasons.append("Option quote is stale")
            if reasons:
                signal["eligibility"] = {**signal.get("eligibility", {}), "ok": False,
                                         "reasons": list(dict.fromkeys(signal.get("eligibility", {}).get("reasons", []) + reasons))}
            signal["score"] = signal.get("total_score", signal.get("score", 0))
            if signal.get("eligibility", {}).get("ok") and signal["status"] in ("ARMED", "TRIGGERED"):
                snapshot[signal["side"].lower()].append(signal)
        for side in ("ce", "pe"):
            snapshot[side] = sorted(snapshot[side], key=lambda s: (-s["score"], s["symbol"]))[:self.config["eligibility"]["top_n"]]
        snapshot["signals"] = sorted(signals, key=lambda s: s.get("signal_time", ""), reverse=True)[:100]
        snapshot["warnings"] = self.status(now)["warnings"]
        return snapshot

    def scan(self, now=None) -> dict:
        from .engine import analyze_symbol
        from .features import benchmark_direction, closed_bars
        now = local_time(now)
        universe = self.store.universe()
        stocks = universe.get("stocks", [])
        benchmark = self.store.read_bars(self.config["data"]["benchmark"], "5minute", limit=3000)
        benchmark.attrs["label"] = self.config["data"]["benchmark"] + " (broad index fallback)"
        broad_direction = benchmark_direction(closed_bars(benchmark, 5, now, self.config))["bias"]
        sector_frames = {}
        for item in universe.get("reference", {}).get("benchmarks", []):
            if item.get("sector"):
                frame = self.store.read_bars(item["symbol"], "5minute", limit=3000)
                if not frame.empty:
                    frame.attrs.update(label=item["sector"], broad_direction=broad_direction)
                    sector_frames[item["sector"]] = frame
        cache = self.store.get_state("analysis_cache", {}) or {}
        computed, errors = [], []
        # One-shot scans inside the opening / PEAD windows also rank those cross-sections.
        self.scan_opening(now)
        self.scan_pead(now)
        config_key = json.dumps(self.config, sort_keys=True, default=str)
        from .features import enrich
        from .quant_strategies import LIQUIDITY_SWEEP_FADE, liquidity_sweep_fade_signal
        sweep_enabled = LIQUIDITY_SWEEP_FADE in self.config["setup"]["enabled"]
        sector_closed = {sec: closed_bars(fr, 5, now, self.config) for sec, fr in sector_frames.items()}
        bench_closed = closed_bars(benchmark, 5, now, self.config)

        def fingerprint(frame):
            if frame.empty:
                return []
            return [len(frame), str(int(pd.util.hash_pandas_object(frame, index=False).sum()))]

        # Keep indicator work outside the lifecycle lock so scans cannot pause
        # independent live exit monitoring or manual close requests.
        sweep_signals = []
        for stock in stocks:
            symbol = stock["symbol"]
            try:
                daily = self.store.read_bars(symbol, "day", limit=350)
                hourly = self.store.read_bars(symbol, "60minute", limit=700)
                five = self.store.read_bars(symbol, "5minute", limit=4000)
                comparison = sector_frames.get(stock.get("sector"), benchmark)
                signature = [config_key, fingerprint(daily), fingerprint(hourly), fingerprint(five),
                             fingerprint(comparison), fingerprint(benchmark), now.date().isoformat(),
                             (now - pd.Timedelta(seconds=self.config["data"]["finalization_seconds"])).floor("5min").isoformat(),
                             stock.get("tick_size", .05), stock.get("sector", "UNMAPPED"),
                             self.config["session"]["entry_start"] <= now.strftime("%H:%M") <= self.config["session"]["last_entry"]]
                previous = cache.get(symbol, {})
                if previous.get("signature") == signature:
                    analysis = deepcopy(previous["analysis"])
                    sig = deepcopy(previous.get("sweep_signal")) if sweep_enabled else None
                else:
                    symbol_config = {**self.config, "tick_size": float(stock.get("tick_size", .05))}
                    analysis = analyze_symbol(symbol, daily, hourly, five, comparison, now,
                                              symbol_config, stock.get("sector", "UNMAPPED"))
                    sig = None
                    if sweep_enabled:
                        five_closed = closed_bars(five, 5, now, self.config)
                        daily_closed = closed_bars(daily, 1440, now, self.config)
                        if not five_closed.empty and five_closed.iloc[-1]["timestamp"].date() == now.date():
                            featured = enrich(five_closed, self.config)
                            sec_fr = sector_closed.get(stock.get("sector"), bench_closed)
                            sig = liquidity_sweep_fade_signal(
                                symbol, daily_closed, featured, sec_fr, now, self.config,
                                stock.get("sector", "UNMAPPED"), float(stock.get("tick_size", .05)))
                    cache[symbol] = {"signature": signature, "analysis": deepcopy(analysis),
                                     "sweep_signal": deepcopy(sig)}
                computed.append((stock, analysis))
                if sig:
                    sweep_signals.append((stock, sig))
            except Exception as error:
                errors.append({"symbol": symbol, "error": f"{type(error).__name__}: {error}"})
        with self._locked(), self._one_universe_read():
            committed = self.store.get_state("scan_snapshot", {}) or {}
            if committed.get("as_of") and local_time(committed["as_of"]) > now:
                return self.candidates(local_time(committed["as_of"]))
            quotes = self.store.quotes()
            existing = {s["id"]: s for s in self.store.signals()}
            watch = [{"symbol": error["symbol"], "bias": "NEUTRAL", "reasons": [error["error"]], "metrics": {}}
                     for error in errors]
            subscriptions = set()
            biases = {error["symbol"]: {"bias": "NEUTRAL", "metrics": {}} for error in errors}
            for stock, analysis in computed:
                symbol = stock["symbol"]
                try:
                    biases[symbol] = {"bias": analysis.get("bias"), "metrics": analysis.get("metrics", {})}
                    signal = analysis.pop("signal", None)
                    watch.append(analysis)
                    if signal:
                        self._register(signal, stock, quotes, existing, now, subscriptions)
                except Exception as error:
                    errors.append({"symbol": symbol, "error": f"{type(error).__name__}: {error}"})
            for stock, sig in sweep_signals:
                try:
                    self._register(sig, stock, quotes, existing, now, subscriptions)
                except Exception as error:
                    errors.append({"symbol": stock["symbol"], "error": f"{type(error).__name__}: {error}"})
            # Keep an active signal's contracts subscribed after its candle is no longer latest,
            # so the cheapest eligible contract can still be chosen while it may trigger.
            for signal in self.store.signals(statuses=["ARMED", "WATCH", "TRIGGERED"]):
                subscriptions.update(int(token) for token in signal.get("shortlist_tokens", []))
                if signal.get("contract", {}).get("token"):
                    subscriptions.add(int(signal["contract"]["token"]))
            for trade in self.store.trades(statuses=["OPEN", "EXIT_DUE"]):
                subscriptions.add(int(trade["contract"]["token"]))
            for trade in self.store.auto_trades(statuses=["OPEN", "EXIT_DUE"]):
                if trade.get("contract", {}).get("token") is not None:
                    subscriptions.add(int(trade["contract"]["token"]))
            self.store.set_state("option_subscriptions", sorted(subscriptions))
            self.store.set_state("biases", biases)
            self.store.set_state("analysis_cache", {s["symbol"]: cache[s["symbol"]] for s, _ in computed})
            snapshot = {"as_of": now.isoformat(), "watchlist": watch, "summary": {
                "universe": len(stocks), "ce_bias": sum(b["bias"] == "CE" for b in biases.values()),
                "pe_bias": sum(b["bias"] == "PE" for b in biases.values()), "errors": errors,
                "opening_drive": self._opening_summary(now),
                "pead_scan": self._pead_summary(now)}, "warnings": []}
            self.store.set_state("scan_snapshot", snapshot)
            self._advance(now, quotes, {s["symbol"]: s for s in stocks})
        return self.candidates(now)

    def _advance(self, now, quotes, stocks):
        # 1. Monitor & auto-exit existing auto-paper trades FIRST so freed slots are available immediately.
        for trade in self.store.auto_trades(statuses=["OPEN", "EXIT_DUE"]):
            try:
                self._monitor_auto_trade(trade, quotes, now)
            except (KeyError, ValueError, TypeError) as error:
                trade.update(monitoring_impaired=True, monitoring_error=f"{type(error).__name__}: {error}", updated_at=now.isoformat())
                self.store.put_auto_trade(trade)
        biases = self.store.get_state("biases", {}) or {}
        auto_enabled = self._auto_paper_enabled()
        auto_candidates = []
        active_signals = sorted(
            self.store.signals(statuses=["ARMED", "WATCH", "TRIGGERED"]),
            key=lambda s: (-float(s.get("total_score", s.get("score", 0))), s.get("symbol", "")),
        )
        for signal in active_signals:
            symbol = signal["symbol"]
            if now > local_time(signal["expires_at"]):
                signal.update(status="EXPIRED", terminal_reason="Entry window expired")
            elif now < local_time(signal.get("confirmed_at", signal["signal_time"])):
                continue
            elif (signal.get("requires_bias", True)
                  and biases.get(symbol, {}).get("bias", signal["side"]) != signal["side"]):
                signal.update(status="INVALIDATED", terminal_reason="Higher timeframe permission lost")
            else:
                quote = quotes.get(symbol, {})
                try:
                    price = _finite(quote.get("ltp"), "Underlying price")
                    fresh = quote_age(quote, now) <= self.config["eligibility"]["underlying_quote_age_seconds"]
                except ValueError:
                    fresh, price = False, signal["entry"]
                direction = 1 if signal["side"] == "CE" else -1
                guard = signal.get("evidence", {}).get("hourly_invalidation")
                if fresh and guard is not None and direction * (price - guard) <= 0:
                    signal.update(status="INVALIDATED", terminal_reason="Hourly structure failed on live price")
                elif fresh and direction * (price - signal["stop"]) <= 0:
                    signal.update(status="INVALIDATED", terminal_reason="Structural stop failed before entry")
                elif fresh and direction * (price - signal["entry"]) > chase_limit(signal, self.config):
                    signal.update(status="EXPIRED", terminal_reason="Price exceeded chase limit")
                else:
                    stock = stocks.get(symbol, {"contracts": []})
                    signal["eligibility"] = self._eligibility(signal, stock, quotes, now)
                    if signal["eligibility"]["ok"] and fresh and direction * (price - signal["entry"]) >= 0:
                        signal["status"] = "TRIGGERED"
                        signal.setdefault("triggered_at", now.isoformat())
                    elif signal["status"] == "TRIGGERED" and fresh and direction * (price - signal["entry"]) < 0:
                        signal.update(status="INVALIDATED", terminal_reason="Trigger lost before recorded fill")
                    elif signal["status"] != "TRIGGERED":
                        signal["status"] = "ARMED" if signal["eligibility"]["ok"] else "WATCH"
                    if auto_enabled and fresh and direction * (price - signal["entry"]) >= 0 and signal["status"] in ("TRIGGERED", "ARMED", "WATCH"):
                        auto_candidates.append((signal, stock, price))
            signal["updated_at"] = now.isoformat()
            self.store.put_signal(signal)
        # 2. Autonomous paper entry for qualifying quant signals (separate auto_trades ledger).
        if auto_enabled and auto_candidates:
            for signal, stock, live_price in auto_candidates:
                try:
                    self._try_auto_paper_enter(signal, stock, quotes, live_price, now)
                except Exception:
                    pass
        # 3. Monitor manual / discretionary trades (alert-only EXIT_DUE workflow).
        for trade in self.store.trades(statuses=["OPEN", "EXIT_DUE"]):
            try:
                self._monitor_trade(trade, quotes, now)
            except (KeyError, ValueError, TypeError) as error:
                trade.update(monitoring_impaired=True, monitoring_error=f"{type(error).__name__}: {error}", updated_at=now.isoformat())
                self.store.put_trade(trade)

    def monitor(self, now=None):
        now = local_time(now)
        with self._locked(), self._one_universe_read():
            stocks = {s["symbol"]: s for s in self._universe().get("stocks", [])}
            self._advance(now, self.store.quotes(), stocks)

    def _monitor_trade(self, trade, quotes, now):
        risk = self.config["risk"]
        price_quote, option_quote = quotes.get(trade["symbol"], {}), quotes.get(trade["contract"]["symbol"], {})
        try:
            price = _finite(price_quote.get("ltp"), "Underlying price")
        except ValueError:
            price = None
        try:
            bid = _finite(option_quote.get("bid"), "Option bid")
        except ValueError:
            bid = None
        price_fresh = price is not None and quote_age(price_quote, now) <= self.config["eligibility"]["underlying_quote_age_seconds"]
        option_fresh = bid is not None and quote_age(option_quote, now) <= self.config["contracts"]["max_quote_age_seconds"]
        trade["monitoring_impaired"] = not (price_fresh and option_fresh)
        age = (now - local_time(trade["opened_at"])).total_seconds() / 60
        direction = 1 if trade["side"] == "CE" else -1
        reason = None
        # Trades recorded before exit policies existed keep the earlier rules.
        policy = trade.get("exit_policy") or exit_policy(None, {"risk": risk})
        time_stop = policy.get("time_stop_minutes")
        if now.strftime("%H:%M") >= self.config["session"]["flat_at"] or now.date() > local_time(trade["opened_at"]).date():
            reason = "SESSION_CUTOFF"
        elif time_stop is not None and age >= time_stop:
            reason = "TIME_STOP"
        elif age >= risk["max_hold_minutes"]:
            reason = "MAX_HOLD"
        if price_fresh:
            trade["last_underlying"] = price
            favorable = direction * (price - trade["entry_underlying"])
            trade["mfe"] = max(float(trade.get("mfe", 0)), favorable)
            trade["mae"] = min(float(trade.get("mae", 0)), favorable)
            unit = float(trade["underlying_risk"])
            activate, distance = policy.get("trail_activate_r"), policy.get("trail_distance_r")
            if activate is not None and distance is not None and trade["mfe"] >= activate * unit:
                # Lock in progress from live prices: the stop follows the best price
                # seen at a fixed distance and can only tighten.
                ratchet = trade["entry_underlying"] + direction * (trade["mfe"] - distance * unit)
                if direction * (ratchet - trade["current_stop"]) > 0:
                    trade["current_stop"] = ratchet
                    trade["ratchet_active"] = True
            if direction * (price - trade["current_stop"]) <= 0:
                reason = reason or ("TRAILING_STOP" if trade.get("ratchet_active") else "STRUCTURAL_STOP")
            elif direction * (price - trade["target"]) >= 0:
                reason = reason or "TARGET"
            elif (policy["progress_minutes"] > 0 and age >= policy["progress_minutes"]
                  and trade["mfe"] < policy["min_progress_r"] * unit):
                reason = reason or "NO_FOLLOW_THROUGH"
            if trade["mfe"] >= trade["underlying_risk"]:
                trade["trailing_activated"] = True
                bars = self.store.read_bars(trade["symbol"], "5minute", limit=80)
                if not bars.empty:
                    bars = bars[(pd.to_datetime(bars["timestamp"], utc=True) + pd.Timedelta(minutes=5, seconds=self.config["data"]["finalization_seconds"]) <= now.tz_convert("UTC")) & (pd.to_datetime(bars["timestamp"], utc=True) >= local_time(trade["opened_at"]).tz_convert("UTC"))].reset_index(drop=True)
                    field = "low" if direction == 1 else "high"
                    for index in range(2, len(bars) - 2):
                        value = float(bars.iloc[index][field])
                        neighbors = list(bars.iloc[index-2:index][field]) + list(bars.iloc[index+1:index+3][field])
                        if all(direction * (value - float(n)) < 0 for n in neighbors):
                            new_stop = value - direction * trade["atr"] * self.config["setup"]["stop_buffer_atr"]
                            if direction * (new_stop - trade["current_stop"]) > 0:
                                trade["current_stop"] = new_stop
                if direction * (price - trade["current_stop"]) <= 0:
                    reason = reason or "TRAILING_STOP"
            elif not trade.get("trailing_activated"):
                from .features import closed_bars, enrich
                bars = closed_bars(self.store.read_bars(trade["symbol"], "5minute", limit=300), 5, now, self.config)
                if len(bars) >= 22:
                    features = enrich(bars, self.config)
                    last = features.tail(2)
                    after_entry = (last["timestamp"] + pd.Timedelta(minutes=5) > local_time(trade["opened_at"])).all()
                    failed = ((direction * (last["close"] - last["ema20"]) < 0)
                              & (direction * (last["close"] - last["vwap"]) < 0)).all()
                    if after_entry and failed:
                        reason = reason or "MOMENTUM_FAILURE"
        if option_fresh and float(option_quote.get("bid") or 0) > 0:
            trade["last_bid"] = bid
            trade["unrealized_pnl"] = (bid - trade["entry_premium"]) * trade["quantity"] - trade["estimated_charges"]
            if bid <= trade["premium_stop"]:
                reason = reason or "PREMIUM_STOP"
        if reason and trade["status"] != "EXIT_DUE":
            trade.update(status="EXIT_DUE", exit_reason=reason, exit_requested_at=now.isoformat())
        trade["updated_at"] = now.isoformat()
        self.store.put_trade(trade)

    def open_trade(self, body: dict, now=None) -> dict:
        now = local_time(now)
        with self._locked():
            signal = next((s for s in self.store.signals() if s["id"] == body.get("signal_id")), None)
            if signal is None:
                raise KeyError("Signal not found")
            if signal["status"] != "TRIGGERED" or now > local_time(signal["expires_at"]):
                raise ValueError("A fresh triggered signal is required")
            stock = next((s for s in self.store.universe().get("stocks", []) if s["symbol"] == signal["symbol"]), None)
            if stock is None:
                raise ValueError("Stock is no longer in the universe")
            quotes = self.store.quotes()
            eligibility = self._eligibility(signal, stock, quotes, now)
            if not eligibility["ok"]:
                raise ValueError("; ".join(eligibility["reasons"]))
            contract = signal["contract"]
            if body.get("contract_symbol") != contract["symbol"]:
                raise ValueError("Contract changed or was not specified; refresh the signal before recording")
            quantity_float = _finite(body.get("quantity"), "quantity")
            quantity = int(quantity_float)
            if quantity != quantity_float or quantity % int(contract["lot_size"]) or quantity > contract["quantity"]:
                raise ValueError("Quantity must be whole lots within the suggested maximum")
            premium = _finite(body.get("entry_premium"), "entry premium")
            underlying = _finite(body.get("entry_underlying"), "underlying entry")
            direction = 1 if signal["side"] == "CE" else -1
            live_price = _finite(quotes[signal["symbol"]].get("ltp"), "live price")
            chase = chase_limit(signal, self.config)
            if direction * (live_price - signal["entry"]) < 0 or direction * (live_price - signal["entry"]) > chase:
                raise ValueError("Live entry trigger is lost or extended")
            if direction * (underlying - signal["stop"]) <= 0 or abs(underlying - signal["entry"]) > chase:
                raise ValueError("Recorded fill is outside the allowed chart entry zone")
            actual_rr = direction * (signal["target"] - underlying) / (direction * (underlying - signal["stop"]))
            if actual_rr < self.config["setup"]["min_rr"]:
                raise ValueError("Actual fill leaves insufficient chart reward/risk")
            mode = body.get("mode", "PAPER")
            if mode not in ("PAPER", "MANUAL"):
                raise ValueError("Mode must be PAPER or MANUAL")
            lots = quantity / contract["lot_size"]
            adjusted = {**contract, "ask": premium,
                        "loss_per_lot": max(contract["loss_per_lot"] + max(0, premium - contract["ask"]) * contract["lot_size"],
                                            premium * self.config["risk"]["premium_stop_pct"] / 100 * contract["lot_size"] + contract["estimated_cost_per_lot"])}
            reasons = self._portfolio_reasons(signal, adjusted, now, quantity)
            if premium * quantity > self._risk(now)["reference_capital"] * self.config["risk"]["max_premium_pct"] / 100:
                reasons.append("Recorded fill exceeds premium cap")
            if reasons:
                raise ValueError("; ".join(reasons))
            trade = {"id": uuid.uuid4().hex, "signal_id": signal["id"], "symbol": signal["symbol"],
                     "sector": signal.get("sector", "UNMAPPED"), "side": signal["side"], "setup": signal["setup"],
                     "mode": mode, "status": "OPEN", "opened_at": now.isoformat(), "updated_at": now.isoformat(),
                     "entry_underlying": underlying, "entry_premium": premium, "quantity": quantity,
                     "contract": contract, "initial_stop": signal["stop"], "current_stop": signal["stop"],
                     "target": signal["target"], "atr": signal["atr"], "underlying_risk": abs(underlying - signal["stop"]),
                     "premium_stop": premium * (1 - self.config["risk"]["premium_stop_pct"] / 100),
                     "planned_risk": adjusted["loss_per_lot"] * lots,
                     "estimated_charges": estimated_charges(premium, quantity, contract["lot_size"], self.config),
                     "exit_policy": exit_policy(signal["setup"], self.config),
                     "mfe": 0, "mae": 0, "version": self.config["version"]}
            trade["entry_source"] = "STRATEGY_SIGNAL"
            self.store.put_trade(trade)
            signal.update(status="OPEN", trade_id=trade["id"])
            self.store.put_signal(signal)
            return trade

    def paper_contracts(self, symbol: str, side: str = "CE", now=None) -> dict:
        """Expose current reference contracts and queue their live quotes."""
        from .contracts import shortlist_contracts
        now = local_time(now)
        symbol, side = symbol.upper(), side.upper()
        if side not in ("CE", "PE"):
            raise ValueError("Option side must be CE or PE")
        stock = next((s for s in self.store.universe().get("stocks", []) if s["symbol"] == symbol), None)
        if stock is None:
            raise KeyError("Stock is not in the F&O universe")
        quotes = self.store.quotes()
        underlying = quotes.get(symbol, {})
        bars = self.store.read_bars(symbol, "5minute", limit=1)
        last_close = float(bars.iloc[-1]["close"]) if not bars.empty else None
        try:
            spot = _finite(underlying.get("ltp"), "Underlying price")
        except ValueError:
            spot = last_close
        all_contracts = stock.get("contracts", [])
        if spot is None:
            strikes = sorted(float(c["strike"]) for c in all_contracts if c.get("side") == side)
            spot = strikes[len(strikes) // 2] if strikes else 1.0
        selected = shortlist_contracts(all_contracts, side, spot, now, self.config, per_expiry=7)
        contracts = []
        for contract in selected:
            quote = quotes.get(contract["symbol"], {})
            age = quote_age(quote, now)
            contracts.append({**contract, **{key: quote.get(key) for key in ("bid", "ask", "ltp", "last_trade_time", "timestamp")},
                              "quote_age_seconds": age if math.isfinite(age) else None,
                              "quote_fresh": _has_price(quote, "bid") and age <= self.config["contracts"]["max_quote_age_seconds"]})
        with self._locked():
            pending = self.store.get_state("paper_contract_subscriptions", {}) or {}
            pending = {key: expiry for key, expiry in pending.items() if local_time(expiry) > now}
            for contract in selected:
                pending[str(contract["token"])] = (now + pd.Timedelta(minutes=15)).isoformat()
            self.store.set_state("paper_contract_subscriptions", pending)
        age = quote_age(underlying, now)
        fresh = _has_price(underlying, "ltp") and age <= self.config["eligibility"]["underlying_quote_age_seconds"]
        notes = ["Paper fills use the prices you enter; watchlist practice is separate from a confirmed strategy entry."]
        if not fresh:
            notes.append("No fresh underlying quote. Enter an explicit paper fill and keep the live worker running for marks.")
        if not any(c["quote_fresh"] for c in contracts):
            notes.append("Option quotes are being requested from the live worker.")
        return {"symbol": symbol, "side": side, "contracts": contracts, "as_of": now.isoformat(), "notes": notes,
                "underlying": {"ltp": underlying.get("ltp"), "timestamp": underlying.get("timestamp"),
                               "quote_fresh": fresh, "last_close": last_close},
                "paper_risk": self.config["risk"]}

    def open_paper_trade(self, body: dict, now=None) -> dict:
        """Record a discretionary paper buy; never manufacture a strategy signal."""
        from .features import closed_bars, enrich
        now = local_time(now)
        with self._locked():
            symbol = str(body.get("symbol", "")).strip().upper()
            stock = next((s for s in self.store.universe().get("stocks", []) if s["symbol"] == symbol), None)
            if stock is None:
                raise KeyError("Stock is not in the F&O universe")
            contract = next((c for c in stock.get("contracts", []) if c["symbol"] == body.get("contract_symbol")), None)
            if contract is None:
                raise ValueError("Select an active option contract for this stock")
            if local_time(str(contract["expiry"])[:10] + " 15:40") <= now:
                raise ValueError("The selected contract has expired")
            if contract.get("side") not in ("CE", "PE"):
                raise ValueError("Paper buys require a CE or PE option")
            raw_quantity = _finite(body.get("quantity"), "quantity")
            quantity, lot_size = int(raw_quantity), int(contract["lot_size"])
            if quantity != raw_quantity or lot_size < 1 or quantity % lot_size:
                raise ValueError("Quantity must be a positive whole number of lots")
            premium = _finite(body.get("entry_premium"), "entry premium")
            underlying = _finite(body.get("entry_underlying"), "underlying entry")
            stop = _finite(body.get("stop"), "stop")
            target = _finite(body.get("target"), "target")
            sign = 1 if contract["side"] == "CE" else -1
            if sign * (underlying - stop) <= 0 or sign * (target - underlying) <= 0:
                raise ValueError("CE needs stop < entry < target; PE needs target < entry < stop")
            lots = quantity // lot_size
            cost = estimated_charges(premium, lot_size, lot_size, self.config)
            risk_percent = float(self.config["risk"]["premium_stop_pct"])
            plan_contract = {**contract, "ask": premium,
                             "loss_per_lot": premium * lot_size * risk_percent / 100 + cost}
            proposal = {"symbol": symbol, "sector": stock.get("sector", "UNMAPPED")}
            reasons = self._portfolio_reasons(proposal, plan_contract, now, quantity)
            if premium * quantity > self._risk(now)["reference_capital"] * self.config["risk"]["max_premium_pct"] / 100:
                reasons.append("Per-trade premium cap exceeded")
            if reasons:
                raise ValueError("; ".join(reasons))
            frame = closed_bars(self.store.read_bars(symbol, "5minute", limit=300), 5, now, self.config)
            atr = abs(underlying - stop)
            if len(frame) >= 15:
                measured = float(enrich(frame, self.config).iloc[-1]["atr"])
                if math.isfinite(measured) and measured > 0:
                    atr = measured
            quotes = self.store.quotes()
            quote = quotes.get(contract["symbol"], {})
            marking = (_has_price(quote, "bid") and _has_price(quotes.get(symbol), "ltp")
                       and quote_age(quote, now) <= self.config["contracts"]["max_quote_age_seconds"]
                       and quote_age(quotes.get(symbol), now) <= self.config["eligibility"]["underlying_quote_age_seconds"])
            trade = {"id": uuid.uuid4().hex, "signal_id": None, "symbol": symbol,
                     "sector": stock.get("sector", "UNMAPPED"), "side": contract["side"],
                     "setup": "WATCHLIST_PAPER", "entry_source": "WATCHLIST_PAPER", "mode": "PAPER",
                     "status": "OPEN", "opened_at": now.isoformat(), "updated_at": now.isoformat(),
                     "entry_underlying": underlying, "entry_premium": premium, "quantity": quantity,
                     "contract": dict(contract), "initial_stop": stop, "current_stop": stop, "target": target,
                     "atr": atr, "underlying_risk": abs(underlying - stop), "premium_stop": premium * (1 - risk_percent / 100),
                     "planned_risk": plan_contract["loss_per_lot"] * lots,
                     "risk_model": "Configured premium-stop estimate; premium paid is separate maximum exposure",
                     "estimated_charges": lots * cost, "mfe": 0, "mae": 0,
                     "fill_source": "USER_ENTERED_PAPER", "monitoring_impaired": not marking,
                     "note": str(body.get("note", ""))[:1000], "version": self.config["version"]}
            self.store.put_trade(trade)
            subscriptions = self.store.get_state("paper_contract_subscriptions", {}) or {}
            subscriptions[str(contract["token"])] = (now + pd.Timedelta(minutes=15)).isoformat()
            self.store.set_state("paper_contract_subscriptions", subscriptions)
            return trade

    def close_trade(self, trade_id, body, now=None):
        now = local_time(now)
        with self._locked():
            trade = next((t for t in self.store.trades() if t["id"] == trade_id), None)
            if trade is None:
                raise KeyError("Trade not found")
            if trade["status"] == "CLOSED":
                raise ValueError("Trade is already closed")
            premium = _finite(body.get("exit_premium"), "exit premium", positive=False)
            if premium < 0:
                raise ValueError("Exit premium cannot be negative")
            charges = _finite(body.get("charges", trade["estimated_charges"]), "charges", positive=False)
            if charges < 0:
                raise ValueError("Charges cannot be negative")
            reason = str(body.get("reason") or trade.get("exit_reason") or "MANUAL_EXIT")[:200]
            trade.update(status="CLOSED", closed_at=now.isoformat(), exit_premium=premium,
                         close_reason=reason, charges=charges, charges_estimated="charges" not in body,
                         realized_pnl=(premium - trade["entry_premium"]) * trade["quantity"] - charges)
            self.store.put_trade(trade)
            for signal in self.store.signals():
                if signal["id"] == trade["signal_id"]:
                    signal.update(status="EXITED", closed_at=now.isoformat())
                    self.store.put_signal(signal)
                    break
            return trade

    def trades(self, now=None):
        return {"trades": self.store.trades(), "risk": self._risk(local_time(now))}

    def chart(self, symbol: str, interval="5minute", now=None):
        from .features import closed_bars, enrich
        if interval not in ("5minute", "60minute"):
            raise ValueError("Chart interval must be 5minute or 60minute")
        now = local_time(now)
        frame = closed_bars(self.store.read_bars(symbol.upper(), interval, limit=350),
                            5 if interval == "5minute" else 60, now, self.config)
        candles = [{"time": int(local_time(row["timestamp"]).timestamp()),
                    **{k: float(row[k]) for k in ("open", "high", "low", "close", "volume")}}
                   for row in frame.to_dict("records") if local_time(row["timestamp"]) <= now]
        levels = []
        for signal in self.store.signals(statuses=["ARMED", "WATCH", "TRIGGERED", "OPEN"]):
            if signal["symbol"] == symbol.upper():
                levels = [{"name": key.capitalize(), "price": signal[key]} for key in ("entry", "stop", "target")]
                break
        for trade in self.store.trades(statuses=["OPEN", "EXIT_DUE"]) + self.store.auto_trades(statuses=["OPEN", "EXIT_DUE"]):
            if trade["symbol"] == symbol.upper():
                levels = [{"name": "Entry", "price": trade["entry_underlying"]},
                          {"name": "Stop", "price": trade["current_stop"]}, {"name": "Target", "price": trade["target"]}]
        indicators = {}
        if not frame.empty:
            values = enrich(frame, self.config)
            values["ema50"] = values["close"].ewm(span=50, adjust=False).mean()
            for name in ("ema20", "ema50", "vwap"):
                if interval == "60minute" and name == "vwap":
                    continue
                indicators[name] = [{"time": int(local_time(row["timestamp"]).timestamp()), "value": float(row[name])}
                                    for row in values.to_dict("records") if math.isfinite(float(row[name]))]
        return {"symbol": symbol.upper(), "interval": interval, "candles": candles, "levels": levels,
                "indicators": indicators, "as_of": now.isoformat()}

    # ------------------------------------------------------------------
    # Autonomous Paper Trading Engine & Separate F&O Auto-Paper Ledger
    # ------------------------------------------------------------------

    def _auto_cfg(self) -> dict:
        return self.config.get("auto_paper", {})

    def _auto_paper_enabled(self) -> bool:
        override = self.store.get_state("auto_paper_enabled")
        if isinstance(override, dict) and isinstance(override.get("enabled"), bool):
            return bool(override["enabled"])
        return bool(self._auto_cfg().get("enabled", False))

    def set_auto_paper_enabled(self, enabled: bool, now=None) -> dict:
        now = local_time(now)
        with self._locked():
            self.store.set_state("auto_paper_enabled", {"enabled": bool(enabled), "updated_at": now.isoformat()})
        return self.auto_ledger(now)

    def _auto_risk(self, now) -> dict:
        now = local_time(now)
        cfg = self._auto_cfg()
        base_cap = float(cfg.get("reference_capital", 1_000_000.0))
        trades = self.store.auto_trades()
        opened = [t for t in trades if t["status"] in ("OPEN", "EXIT_DUE")]
        closed = [t for t in trades if t["status"] == "CLOSED"]
        total_realized = sum(float(t.get("realized_pnl", 0)) for t in closed)
        day_str = now.date().isoformat()
        session_realized = sum(float(t.get("realized_pnl", 0)) for t in closed
                               if str(t.get("closed_at", ""))[:10] == day_str)
        prior_realized = total_realized - session_realized
        day_capital = max(10_000.0, base_cap + prior_realized)
        risk_unit = day_capital * float(cfg.get("per_trade_pct", 0.5)) / 100.0
        loss_limit = min(day_capital * float(cfg.get("daily_loss_pct", 1.5)) / 100.0,
                         risk_unit * float(cfg.get("daily_loss_r", 3.0)))
        open_unrealized = [float(t["unrealized_pnl"]) for t in opened
                           if t.get("unrealized_pnl") is not None and math.isfinite(float(t["unrealized_pnl"]))]
        unrealized = sum(open_unrealized) if len(open_unrealized) == len(opened) else None
        return {
            "starting_capital": base_cap,
            "reference_capital": day_capital,
            "equity": base_cap + total_realized + (unrealized or 0.0),
            "risk_unit": risk_unit,
            "session_realized_pnl": session_realized,
            "total_realized_pnl": total_realized,
            "unrealized_pnl": unrealized,
            "daily_loss_limit": loss_limit,
            "halted": session_realized <= -loss_limit,
            "positions": len(opened),
            "max_positions": int(cfg.get("max_positions", 3)),
            "open_risk": sum(float(t.get("planned_risk", 0)) for t in opened),
            "premium_paid": sum(float(t.get("entry_premium", 0)) * int(t.get("quantity", 0)) for t in opened),
        }

    def _auto_portfolio_reasons(self, signal: dict, contract: dict | None, now, quantity: int | None = None) -> list[str]:
        cfg = self._auto_cfg()
        risk = self._auto_risk(now)
        reasons = []
        opened = self.store.auto_trades(statuses=["OPEN", "EXIT_DUE"])
        if risk["halted"]:
            reasons.append("Auto-paper daily loss halt")
        if len(opened) >= int(cfg.get("max_positions", 3)):
            reasons.append("Auto-paper maximum open positions reached")
        if any(t["symbol"] == signal["symbol"] for t in opened):
            reasons.append("Auto-paper position already open in stock")
        sector = signal.get("sector", "UNMAPPED")
        if cfg.get("one_per_sector", True) and sector != "UNMAPPED" and any(t.get("sector") == sector for t in opened):
            reasons.append("Auto-paper position already open in this sector")
        # Prevent duplicate entry on the same signal
        if any(t.get("signal_id") == signal.get("id") for t in self.store.auto_trades()):
            reasons.append("Auto-paper trade already recorded for this signal")
        cooldown_s = float(cfg.get("cooldown_minutes", 15)) * 60.0
        for trade in self.store.auto_trades(statuses=["CLOSED"]):
            if trade["symbol"] == signal["symbol"] and (local_time(now) - local_time(trade["closed_at"])).total_seconds() < cooldown_s:
                reasons.append("Auto-paper post-exit cooldown")
                break
        if contract and contract.get("loss_per_lot"):
            qty = int(quantity if quantity is not None else contract.get("quantity", 0))
            if qty < int(contract["lot_size"]):
                reasons.append("Insufficient auto-paper quantity for one lot")
            else:
                lots = qty / int(contract["lot_size"])
                planned = lots * float(contract["loss_per_lot"])
                if planned > risk["risk_unit"] + 0.01:
                    reasons.append("Auto-paper per-trade risk limit exceeded")
                if risk["open_risk"] + planned > risk["reference_capital"] * float(cfg.get("max_open_risk_pct", 1.5)) / 100.0 + 0.01:
                    reasons.append("Auto-paper aggregate open-risk limit exceeded")
                if risk["premium_paid"] + qty * float(contract["ask"]) > risk["reference_capital"] * float(cfg.get("max_total_premium_pct", 9.0)) / 100.0 + 0.01:
                    reasons.append("Auto-paper aggregate premium limit exceeded")
        return list(dict.fromkeys(reasons))

    def _try_auto_paper_enter(self, signal: dict, stock: dict, quotes: dict, live_price: float, now) -> dict | None:
        """Automatically open a paper trade with stop-loss & target in the separate auto_trades ledger."""
        cfg = self._auto_cfg()
        allowed_setups = set(cfg.get("strategies", []))
        if signal.get("setup") not in allowed_setups:
            return None
        if signal.get("status") not in ("TRIGGERED", "ARMED", "WATCH"):
            return None
        # Validate entry session, ban/calendar/events, feed health & fresh underlying/benchmark quotes
        entry_reasons = self._entry_reasons(
            signal["symbol"], now, quotes, self._entry_start(signal),
            not self._fast_cross_section(signal))
        if entry_reasons:
            return None
        # Evaluate option contract using auto_paper's own capital & risk budgets
        auto_risk = self._auto_risk(now)
        auto_eval_cfg = {
            **self.config,
            "risk": {
                **self.config["risk"],
                "reference_capital": auto_risk["reference_capital"],
                "per_trade_pct": float(cfg.get("per_trade_pct", 0.5)),
                "max_open_risk_pct": float(cfg.get("max_open_risk_pct", 1.5)),
                "max_premium_pct": float(cfg.get("max_premium_pct", 3.0)),
                "max_total_premium_pct": float(cfg.get("max_total_premium_pct", 9.0)),
                "premium_stop_pct": float(cfg.get("premium_stop_pct", 25.0)),
            },
        }
        contract, contract_reasons = select_contract(
            stock.get("contracts", []), quotes, signal, live_price, now, auto_eval_cfg)
        if not contract or contract_reasons or not contract.get("eligible"):
            return None
        total_score = min(100.0, float(signal.get("score", 0)) + float(contract.get("contract_score", 0)))
        if total_score < float(cfg.get("min_score", 80)):
            return None
        direction = 1 if signal["side"] == "CE" else -1
        chase = chase_limit(signal, self.config)
        if direction * (live_price - signal["entry"]) < 0 or direction * (live_price - signal["entry"]) > chase:
            return None
        if direction * (live_price - signal["stop"]) <= 0:
            return None
        slip_pct = float(self.config["contracts"].get("slippage_pct", 0.1))
        entry_premium = round(float(contract["ask"]) * (1.0 + slip_pct / 100.0), 2)
        lot_size = int(contract["lot_size"])
        quantity = int(contract.get("quantity", 0))
        if quantity < lot_size or quantity % lot_size != 0:
            return None
        # Ensure per-trade premium cap after slippage
        max_prem_inr = auto_risk["reference_capital"] * float(cfg.get("max_premium_pct", 3.0)) / 100.0
        while quantity > lot_size and entry_premium * quantity > max_prem_inr:
            quantity -= lot_size
        if entry_premium * quantity > max_prem_inr:
            return None
        lots = quantity / lot_size
        prem_stop_pct = float(cfg.get("premium_stop_pct", 25.0))
        adjusted = {
            **contract,
            "ask": entry_premium,
            "loss_per_lot": max(
                float(contract["loss_per_lot"]) + max(0.0, entry_premium - float(contract["ask"])) * lot_size,
                entry_premium * prem_stop_pct / 100.0 * lot_size + float(contract["estimated_cost_per_lot"]),
            ),
        }
        port_reasons = self._auto_portfolio_reasons(signal, adjusted, now, quantity)
        if port_reasons:
            return None

        charges = estimated_charges(entry_premium, quantity, lot_size, self.config)
        policy = exit_policy(signal["setup"], self.config)
        trade = {
            "id": uuid.uuid4().hex,
            "ledger": "AUTO_PAPER",
            "mode": "AUTO_PAPER",
            "entry_source": "QUANT_AUTO_PAPER",
            "fill_source": "LIVE_QUOTE_ASK",
            "signal_id": signal["id"],
            "symbol": signal["symbol"],
            "sector": signal.get("sector", "UNMAPPED"),
            "side": signal["side"],
            "setup": signal["setup"],
            "score": round(total_score, 2),
            "status": "OPEN",
            "opened_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "entry_underlying": float(live_price),
            "last_underlying": float(live_price),
            "entry_premium": float(entry_premium),
            "last_bid": float(contract["bid"]),
            "quantity": quantity,
            "lot_size": lot_size,
            "lots": int(lots),
            "contract": contract,
            "initial_stop": float(signal["stop"]),
            "current_stop": float(signal["stop"]),
            "target": float(signal["target"]),
            "atr": float(signal["atr"]),
            "underlying_risk": abs(float(live_price) - float(signal["stop"])),
            "premium_stop": round(entry_premium * (1.0 - prem_stop_pct / 100.0), 2),
            "planned_risk": round(float(adjusted["loss_per_lot"]) * lots, 2),
            "estimated_charges": round(charges, 2),
            "unrealized_pnl": round((float(contract["bid"]) - entry_premium) * quantity - charges, 2),
            "exit_policy": policy,
            "ratchet_active": False,
            "mfe": 0.0,
            "mae": 0.0,
            "evidence": signal.get("evidence", {}),
            "monitoring_impaired": False,
            "version": self.config["version"],
        }
        self.store.put_auto_trade(trade)
        signal.update(status="OPEN", auto_trade_id=trade["id"], updated_at=now.isoformat())
        self.store.put_signal(signal)
        # Pin option token immediately so live bid ticks keep streaming
        subs = {int(item["token"] if isinstance(item, dict) else item)
                for item in self.store.get_state("option_subscriptions", []) or []}
        if contract.get("token") is not None:
            subs.add(int(contract["token"]))
            self.store.set_state("option_subscriptions", sorted(subs))
        return trade

    def _estimate_bs_exit(self, trade: dict, spot: float, now) -> float:
        """Conservative Black-Scholes fallback mark used ONLY for mandatory SESSION_CUTOFF if bid is stale."""
        from .contracts import option_value
        c = trade["contract"]
        expiry = local_time(str(c["expiry"])[:10] + " 15:40")
        years = max(0.0, (expiry - now).total_seconds() / (365.0 * 86400.0))
        iv = max(0.10, float(c.get("iv") or 0.30) - 0.005)
        rate = float(self.config["contracts"].get("risk_free_rate", 0.06))
        val = option_value(float(spot), float(c["strike"]), years, rate, iv, trade["side"])[0]
        return max(0.05, round(val * 0.995, 2))

    def _finalize_auto_close(self, trade: dict, exit_premium: float, exit_underlying: float | None,
                             reason: str, now, fill_source: str = "LIVE_QUOTE_BID") -> dict:
        charges = float(trade.get("estimated_charges") or estimated_charges(
            trade["entry_premium"], trade["quantity"], trade["contract"]["lot_size"], self.config))
        pnl = (float(exit_premium) - float(trade["entry_premium"])) * int(trade["quantity"]) - charges
        cost_basis = max(1e-6, float(trade["entry_premium"]) * int(trade["quantity"]))
        roi_pct = 100.0 * pnl / cost_basis
        trade.update(
            status="CLOSED",
            closed_at=now.isoformat(),
            updated_at=now.isoformat(),
            exit_premium=round(float(exit_premium), 2),
            exit_underlying=float(exit_underlying) if exit_underlying is not None else trade.get("last_underlying"),
            close_reason=str(reason)[:200],
            exit_reason=str(reason)[:200],
            exit_fill_source=fill_source,
            charges=round(charges, 2),
            charges_estimated=True,
            realized_pnl=round(pnl, 2),
            roi_pct=round(roi_pct, 2),
            unrealized_pnl=0.0,
        )
        self.store.put_auto_trade(trade)
        if trade.get("signal_id"):
            for signal in self.store.signals():
                if signal["id"] == trade["signal_id"]:
                    signal.update(status="EXITED", closed_at=now.isoformat(), updated_at=now.isoformat())
                    self.store.put_signal(signal)
                    break
        return trade

    def _monitor_auto_trade(self, trade: dict, quotes: dict, now) -> None:
        """Monitor open auto-paper trade: trail stop live and auto-exit on any exit criterion."""
        risk = self.config["risk"]
        price_quote = quotes.get(trade["symbol"], {})
        option_quote = quotes.get(trade["contract"]["symbol"], {})
        try:
            price = _finite(price_quote.get("ltp"), "Underlying price")
        except ValueError:
            price = None
        try:
            bid = _finite(option_quote.get("bid"), "Option bid")
        except ValueError:
            bid = None
        price_fresh = price is not None and quote_age(price_quote, now) <= self.config["eligibility"]["underlying_quote_age_seconds"]
        option_fresh = bid is not None and quote_age(option_quote, now) <= self.config["contracts"]["max_quote_age_seconds"]
        trade["monitoring_impaired"] = not (price_fresh and option_fresh)
        age = (now - local_time(trade["opened_at"])).total_seconds() / 60.0
        direction = 1 if trade["side"] == "CE" else -1
        policy = trade.get("exit_policy") or exit_policy(trade.get("setup"), self.config)
        time_stop = policy.get("time_stop_minutes")
        reason = None

        if now.strftime("%H:%M") >= self.config["session"]["flat_at"] or now.date() > local_time(trade["opened_at"]).date():
            reason = "SESSION_CUTOFF"
        elif time_stop is not None and age >= float(time_stop):
            reason = "TIME_STOP"
        elif age >= float(risk["max_hold_minutes"]):
            reason = "MAX_HOLD"

        if price_fresh:
            trade["last_underlying"] = float(price)
            favorable = direction * (float(price) - float(trade["entry_underlying"]))
            trade["mfe"] = max(float(trade.get("mfe", 0.0)), favorable)
            trade["mae"] = min(float(trade.get("mae", 0.0)), favorable)
            unit = max(1e-6, float(trade["underlying_risk"]))
            activate, distance = policy.get("trail_activate_r"), policy.get("trail_distance_r")
            if activate is not None and distance is not None and trade["mfe"] >= float(activate) * unit:
                ratchet = float(trade["entry_underlying"]) + direction * (trade["mfe"] - float(distance) * unit)
                if direction * (ratchet - float(trade["current_stop"])) > 0:
                    trade["current_stop"] = round(ratchet, 2)
                    trade["ratchet_active"] = True
            if direction * (float(price) - float(trade["current_stop"])) <= 0:
                reason = reason or ("TRAILING_STOP" if trade.get("ratchet_active") else "STRUCTURAL_STOP")
            elif direction * (float(price) - float(trade["target"])) >= 0:
                reason = reason or "TARGET"
            elif (float(policy.get("progress_minutes", 0)) > 0 and age >= float(policy["progress_minutes"])
                  and trade["mfe"] < float(policy.get("min_progress_r", 0.5)) * unit):
                reason = reason or "NO_FOLLOW_THROUGH"

        if option_fresh and float(bid) > 0:
            trade["last_bid"] = float(bid)
            trade["unrealized_pnl"] = round(
                (float(bid) - float(trade["entry_premium"])) * int(trade["quantity"]) - float(trade["estimated_charges"]), 2)
            if float(bid) <= float(trade["premium_stop"]):
                reason = reason or "PREMIUM_STOP"

        if reason:
            slip_pct = float(self.config["contracts"].get("slippage_pct", 0.1))
            if option_fresh and bid is not None and bid > 0:
                exit_prem = max(0.05, float(bid) * (1.0 - slip_pct / 100.0))
                self._finalize_auto_close(trade, exit_prem, price, reason, now, fill_source="LIVE_QUOTE_BID")
                return
            if reason == "SESSION_CUTOFF":
                ref_spot = price if price is not None else float(trade.get("last_underlying") or trade["entry_underlying"])
                fallback_prem = self._estimate_bs_exit(trade, ref_spot, now)
                self._finalize_auto_close(trade, fallback_prem, ref_spot, reason, now, fill_source="BS_MODEL_FALLBACK")
                return
            # Waiting for a fresh option bid tick to execute the automatic exit
            if trade["status"] != "EXIT_DUE":
                trade.update(status="EXIT_DUE", exit_reason=reason, exit_requested_at=now.isoformat())

        trade["updated_at"] = now.isoformat()
        self.store.put_auto_trade(trade)

    def close_auto_trade(self, trade_id: str, body: dict | None = None, now=None) -> dict:
        """Emergency/manual close of an open auto-paper trade."""
        now = local_time(now)
        body = body or {}
        with self._locked():
            trade = next((t for t in self.store.auto_trades() if t["id"] == trade_id), None)
            if trade is None:
                raise KeyError("Auto-paper trade not found")
            if trade["status"] == "CLOSED":
                raise ValueError("Auto-paper trade is already closed")
            quotes = self.store.quotes()
            opt_q = quotes.get(trade["contract"]["symbol"], {})
            und_q = quotes.get(trade["symbol"], {})
            if "exit_premium" in body and body["exit_premium"] is not None:
                exit_prem = _finite(body["exit_premium"], "exit premium", positive=False)
                source = "MANUAL_OVERRIDE"
            elif _has_price(opt_q, "bid"):
                slip_pct = float(self.config["contracts"].get("slippage_pct", 0.1))
                exit_prem = max(0.05, float(opt_q["bid"]) * (1.0 - slip_pct / 100.0))
                source = "LIVE_QUOTE_BID"
            elif trade.get("last_bid") is not None and float(trade["last_bid"]) > 0:
                exit_prem = float(trade["last_bid"])
                source = "LAST_KNOWN_BID"
            else:
                spot = float(und_q.get("ltp") or trade.get("last_underlying") or trade["entry_underlying"])
                exit_prem = self._estimate_bs_exit(trade, spot, now)
                source = "BS_MODEL_FALLBACK"
            und_px = float(und_q["ltp"]) if _has_price(und_q, "ltp") else trade.get("last_underlying")
            reason = str(body.get("reason") or trade.get("exit_reason") or "MANUAL_FLATTEN")
            return self._finalize_auto_close(trade, exit_prem, und_px, reason, now, fill_source=source)

    def _auto_status_summary(self, now) -> dict:
        trades = self.store.auto_trades()
        opened = [t for t in trades if t["status"] in ("OPEN", "EXIT_DUE")]
        closed = [t for t in trades if t["status"] == "CLOSED"]
        risk = self._auto_risk(now)
        return {
            "enabled": self._auto_paper_enabled(),
            "open_count": len(opened),
            "closed_count": len(closed),
            "session_realized_pnl": risk["session_realized_pnl"],
            "total_realized_pnl": risk["total_realized_pnl"],
            "unrealized_pnl": risk["unrealized_pnl"],
            "strategies": list(self._auto_cfg().get("strategies", [])),
        }

    def auto_ledger(self, now=None) -> dict:
        """Full separate F&O Auto-Paper Ledger payload with per-strategy stats & equity curve."""
        from .quant_strategies import QUANT_STRATEGY_INFO
        now = local_time(now)
        trades = self.store.auto_trades()
        risk = self._auto_risk(now)
        opened = [t for t in trades if t["status"] in ("OPEN", "EXIT_DUE")]
        closed = [t for t in trades if t["status"] == "CLOSED"]
        wins = [t for t in closed if float(t.get("realized_pnl", 0)) > 0]
        losses = [t for t in closed if float(t.get("realized_pnl", 0)) <= 0]
        gross_win = sum(float(t.get("realized_pnl", 0)) for t in wins)
        gross_loss = -sum(float(t.get("realized_pnl", 0)) for t in losses)
        pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else (9.99 if gross_win > 0 else None)
        wr = round(100.0 * len(wins) / len(closed), 1) if closed else None
        avg_roi = round(sum(float(t.get("roi_pct", 0)) for t in closed) / len(closed), 2) if closed else None
        by_strategy = {}
        for name in self._auto_cfg().get("strategies", []):
            st_open = [t for t in opened if t.get("setup") == name]
            st_closed = [t for t in closed if t.get("setup") == name]
            st_wins = [t for t in st_closed if float(t.get("realized_pnl", 0)) > 0]
            by_strategy[name] = {
                "setup": name,
                "label": QUANT_STRATEGY_INFO.get(name, {}).get("name", name),
                "window": QUANT_STRATEGY_INFO.get(name, {}).get("window", "Intraday"),
                "style": QUANT_STRATEGY_INFO.get(name, {}).get("style", ""),
                "backtest_summary": QUANT_STRATEGY_INFO.get(name, {}).get("backtest_summary", ""),
                "open": len(st_open),
                "closed": len(st_closed),
                "win_rate": round(100.0 * len(st_wins) / len(st_closed), 1) if st_closed else None,
                "realized_pnl": round(sum(float(t.get("realized_pnl", 0)) for t in st_closed), 2),
                "avg_roi_pct": round(sum(float(t.get("roi_pct", 0)) for t in st_closed) / len(st_closed), 2) if st_closed else None,
            }
        # Equity curve ordered by close timestamp
        curve = []
        running = risk["starting_capital"]
        for t in sorted(closed, key=lambda x: str(x.get("closed_at", ""))):
            running += float(t.get("realized_pnl", 0))
            curve.append({"closed_at": t.get("closed_at"), "symbol": t.get("symbol"),
                          "setup": t.get("setup"), "pnl": round(float(t.get("realized_pnl", 0)), 2),
                          "equity": round(running, 2)})
        return {
            "enabled": self._auto_paper_enabled(),
            "as_of": now.isoformat(),
            "risk": risk,
            "summary": {
                "open_count": len(opened),
                "closed_count": len(closed),
                "win_rate": wr,
                "profit_factor": pf,
                "avg_roi_pct": avg_roi,
                "total_return_pct": round(100.0 * (risk["equity"] / risk["starting_capital"] - 1.0), 2),
            },
            "by_strategy": list(by_strategy.values()),
            "trades": trades,
            "equity_curve": curve,
        }
