"""Zero-dependency API + static server for the React frontend.

    python bear_reversal/serve_ui.py            # http://localhost:8123

Serves:
  /                      -> frontend/dist (built React app)
  /api/bundle            -> ui_data/bundle.json
  /api/breadth-history   -> eight-week breadth table and recovery confirmation
  /api/stock/<SYMBOL>[?tf=W&asof=] -> candles (daily or weekly, since 2014, any NSE stock) +
                             MAs + RS vs benchmarks (full-market panel; Kite store fallback; from the
                             shared parquet store, read-only)
  /api/fundamentals/<SYMBOL> -> the chart's Fundamentals tab: checks, quarters, owners (fundamentals.py)
  /api/sector/<NAME>     -> sector index close series
  /api/sector-stocks/<NAME> -> the sector's stocks with returns, excess, in-sector RS rank,
                             stage and setup (latest scanner snapshot)
  POST /api/ai-note/<SYM>[?deep=1] -> on-demand AI research note for a Next Bull name (ai_notes.py;
                             the only routes that spend LLM tokens, one call per click)
  POST /api/ai-brief      -> on-demand AI market/regime brief
  /api/dossier/<SYM>      -> research dossier for a Next Bull name: signal facts + research
                             checklist + Markdown (research_dossier.py; no LLM)
  /api/ipo-watch          -> IPO scanner: first-year IPOs, bases, buy signals (ipo_watch.py)
  /api/data-health        -> how fresh and complete each data source is (data_health.py)
  /api/leader-lab         -> the tests behind the rules (leader_lab.py)
  /api/must-buy-lab       -> the must-buy label's record (must_buy_lab.py)
  /api/scorecard          -> must buys, early leaders and above Rs 200 since 27 Dec 2026 (scorecard.py)
  /api/unseen-lab         -> the SME, IPO and Must Buy rules on companies they were not chosen on (unseen_lab.py)
  /api/base-lab           -> SME breakouts from the first base and from later ones, by the run before (base_lab.py)
  /api/winner-lab         -> 100x stocks since 2000, and the signal and famous traits on 2001-13 (winner_lab.py)
  /api/bull-start         -> breadth since 2015 and every past start signal (bull_start.py)
  /api/bull-start-old     -> the same rule on 2000-2014 (bull_start_old.py)
  /api/ledger             -> signal ledger: episodes + your decisions (signal_ledger.py)
  POST /api/ledger/<ID>   -> save your decision on one episode (JSON body: status, comment,
                             buy_date, buy_price, exit_date, exit_price)
  POST /api/ledger-settings -> {"slots": N}

Dev mode: `npm run dev` in frontend/ proxies /api to this server (vite.config.js).
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent)):           # bear_reversal/ and repo root (scanner)
    if _p not in sys.path:
        sys.path.insert(0, _p)

DIST = HERE.parent / "frontend" / "dist"
UI_DATA = HERE / "ui_data"

MIME = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
        ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json",
        ".ico": "image/x-icon", ".woff2": "font/woff2"}

_cache: dict = {}


def _fno_service():
    if "fno_service" not in _cache:
        from scanner.fno.service import FnoService
        _cache["fno_service"] = FnoService()
    return _cache["fno_service"]


def _dao():
    if "dao" not in _cache:
        from data_access import DataAccess
        _cache["dao"] = DataAccess()
    return _cache["dao"]


def _bench_series() -> dict[str, pd.Series]:
    if "bench" not in _cache:
        dao = _dao()
        out = {}
        for role, label in (("broad", "n500"), ("headline", "n50"),
                            ("midcap", "midcap"), ("smallcap", "smallcap")):
            try:
                s = dao.bench_close(role)
            except Exception:
                s = None
            if s is None:
                from scanner.data.instruments import resolve_index
                name = dao.cfg["run"]["benchmarks"].get(role)
                meta = resolve_index(dao.instruments, name) if name else None
                if meta:
                    df = dao.store.read_candles("index", meta["token"])
                    if df is not None and len(df):
                        s = df.set_index("date")["close"]
            if s is not None and len(s):
                out[label] = s
        _cache["bench"] = out
    return _cache["bench"]


def _panel_candles(symbol: str) -> pd.DataFrame | None:
    """Daily split/bonus-adjusted OHLC for any NSE stock since 2014 (incl. delisted), read
    column-wise from the bagger panel cache (bagger_data.py). volume = traded value / close."""
    from bagger_data import CACHE
    kp = CACHE / "keys.parquet"
    if not kp.exists():
        return None
    stamp = kp.stat().st_mtime
    if _cache.get("keys_stamp") != stamp:
        k = pd.read_parquet(kp)
        _cache["keys"] = dict(zip(k["symbol"].astype(str).str.upper(), k["key"]))
        _cache["keys_stamp"] = stamp
    key = _cache["keys"].get(symbol.upper())
    src = CACHE
    if key is None:                                   # SME board (sme_data.py, columns = symbols)
        from sme_data import CACHE as SME_CACHE
        sp = SME_CACHE / "close.parquet"
        if not sp.exists():
            return None
        if "sme_cols" not in _cache:
            import pyarrow.parquet as pq
            _cache["sme_cols"] = set(pq.read_schema(sp).names)
        if symbol.upper() not in _cache["sme_cols"]:
            return None
        key, src = symbol.upper(), SME_CACHE
    cols = {f: pd.read_parquet(src / f"{f}.parquet", columns=[key])[key]
            for f in ("open", "high", "low", "close", "turnover")}
    df = pd.DataFrame(cols).dropna(subset=["close"])
    for f in ("open", "high", "low"):
        df[f] = df[f].fillna(df["close"])
    df["volume"] = (df["turnover"] / df["close"]).fillna(0)
    df = df.rename_axis("date").reset_index()
    df.attrs["source"] = ("SME panel (split/bonus-adjusted)" if src != CACHE
                          else "full-market panel (split-adjusted)")
    return df


def _kite_candles(symbol: str) -> pd.DataFrame | None:
    dao = _dao()
    row = dao.universe[dao.universe["symbol"] == symbol.upper()] if dao.universe is not None else None
    if row is None or not len(row):
        return None
    return dao.store.read_candles("stock", int(row["token"].iloc[0]))


def _stock_metrics() -> tuple[pd.DataFrame | None, str | None]:
    """Per-stock metrics from the latest main-scanner snapshot (cached per snapshot)."""
    from scanner.data.store import latest_snapshot
    snap = latest_snapshot()
    if not snap or not (snap / "stock_metrics.parquet").exists():
        return None, None
    if _cache.get("sm_snap") != str(snap):
        _cache["sm"] = pd.read_parquet(snap / "stock_metrics.parquet")
        _cache["sm_snap"] = str(snap)
    return _cache["sm"], snap.name


def _industry_members(industry: str) -> list[str]:
    """Nifty 500 constituents tagged with an NSE industry (from the constituents CSV)."""
    from scanner.config import get_settings
    p = get_settings().raw_dir / "constituents" / "nifty_500.parquet"
    if not p.exists():
        return []
    d = pd.read_parquet(p, columns=["symbol", "industry"])
    return sorted(d.loc[d["industry"].str.lower() == industry.lower(), "symbol"])


def sector_stocks(name: str) -> dict | None:
    """Every stock of a sector with the rotation-table columns: returns, excess vs Nifty 500,
    rank inside the sector by 1M excess (1 = strongest, as for sectors) and its 5/21-session
    change, RS vs the sector, stage, setup, liquidity."""
    sm, as_of = _stock_metrics()
    if sm is None:
        return None
    dao = _dao()
    allm = dao.sector_members()
    members = allm.get(name) or []
    basis = "official index constituents"
    if not members and name == "NIFTY PRIVATE BANK":
        members = sorted(set(allm.get("NIFTY BANK", [])) - set(allm.get("NIFTY PSU BANK", [])))
        basis = "Nifty Bank minus Nifty PSU Bank members (NSE publishes no list for this index)"
    if not members and name == "NIFTY CHEMICALS":
        members, basis = _industry_members("Chemicals"),             "Nifty 500 stocks in NSE's 'Chemicals' industry (no list published for this index)"
    if not members:
        members = sm.loc[sm["sector"] == name, "symbol"].tolist()
        basis = "stocks whose primary sector is this one (no constituent list)"
    rows = sm[sm["symbol"].isin(members)].copy()
    if not len(rows):
        return {"sector": name, "basis": basis, "as_of": as_of, "stocks": [],
                "missing": sorted(members)}
    bench = _bench_series().get("n500")
    past = {5: {}, 21: {}}
    for sym, tok in zip(rows["symbol"], rows["token"]):
        df = dao.store.read_candles("stock", int(tok))
        if df is None or bench is None or len(df) < 50:
            continue
        a = pd.concat([df.set_index("date")["close"].rename("s"), bench.rename("b")],
                      axis=1, join="inner").dropna()
        for lag in (5, 21):
            if len(a) > lag + 22:
                x = a.iloc[: len(a) - lag]
                past[lag][sym] = (x["s"].iloc[-1] / x["s"].iloc[-22] - 1) -                     (x["b"].iloc[-1] / x["b"].iloc[-22] - 1)
    rows["rank"] = rows["excess_1m"].rank(ascending=False, method="min")
    for lag in (5, 21):
        prev = rows["symbol"].map(past[lag]).rank(ascending=False, method="min")
        rows[f"rank_change_{lag}s"] = prev - rows["rank"]          # positive = moved up
    rows = rows.sort_values("rank")
    keep = ["symbol", "last_close", "ret_1w", "ret_1m", "ret_3m", "excess_1m", "excess_3m",
            "rank", "rank_change_5s", "rank_change_21s", "rs_vs_sector_1m", "stage",
            "weeks_in_stage", "setup_type", "freshness", "avg_turnover_20d", "liquidity_ok",
            "sector"]
    out = rows[[c for c in keep if c in rows.columns]]
    recs = json.loads(out.to_json(orient="records"))
    return {"sector": name, "basis": basis, "as_of": as_of, "n": len(recs), "stocks": recs,
            "missing": sorted(set(members) - set(rows["symbol"]))}


WEEKLY = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
MA_WINDOWS = {"D": (20, 50, 200), "W": (10, 30, 40)}     # 40 weeks ~ 200 sessions


def stock_payload(symbol: str, asof: str | None = None, tf: str = "D") -> dict | None:
    """Candles + MAs (daily, or weekly bars ending Friday) for the whole history since 2014,
    plus RS vs benchmarks. The full-market panel first; the Kite store as a fallback."""
    tf = "W" if str(tf).upper().startswith("W") else "D"
    df = _panel_candles(symbol)
    source = df.attrs.get("source", "full-market panel (split-adjusted)") if df is not None else None
    if df is None or not len(df):
        df, source = _kite_candles(symbol), "kite store"
    if df is None or not len(df):
        return None
    df = df.assign(date=pd.to_datetime(df["date"]))
    if asof:
        df = df[df["date"] <= pd.Timestamp(asof)]
        if not len(df):
            return None
    df = df.reset_index(drop=True)
    c = df["close"]
    c.index = pd.DatetimeIndex(df["date"])          # date-indexed for benchmark joins

    bars = df.set_index("date")[list(WEEKLY)]
    if tf == "W":
        bars = bars.resample("W-FRI").agg(WEEKLY).dropna(subset=["close"])
        bars.index = [d.date() if d <= c.index[-1] else c.index[-1].date() for d in bars.index]
        bars.index = pd.DatetimeIndex(bars.index)   # last bar dated at the last session
    mas = {f"ma{i}": bars["close"].rolling(n).mean()
           for i, n in zip((20, 50, 200), MA_WINDOWS[tf])}

    rs = {}
    for label, bench in _bench_series().items():
        a = pd.concat([c.rename("s"), bench.rename("b")], axis=1, join="inner").dropna().tail(500)
        if len(a) > 30:
            rs[label] = {"dates": [d.strftime("%Y-%m-%d") for d in a.index],
                         "ratio": [round(float(v), 5) for v in (a["s"] / a["b"]).tolist()],
                         "name": str(bench.name or label)}
    rets = {}
    for lbl, n in (("1w", 5), ("1m", 21), ("3m", 63), ("1y", 252)):
        rets[lbl] = round(float(c.iloc[-1] / c.iloc[-1 - n] - 1.0), 4) if len(c) > n else None
    rnd = lambda col: [None if v != v else round(float(v), 2) for v in col]
    return {
        "symbol": symbol.upper(),
        "sector": _dao().sector_of().get(symbol.upper(), "UNMAPPED"),
        "tf": tf, "source": source,
        "first_date": df["date"].iloc[0].strftime("%Y-%m-%d"),
        "dates": [d.strftime("%Y-%m-%d") for d in bars.index],
        "ohlc": {k: rnd(bars[k]) for k in ("open", "high", "low", "close")},
        "volume": [float(v) for v in bars["volume"].fillna(0)],
        **{k: rnd(v) for k, v in mas.items()},
        "ma_labels": [f"MA{n}" if tf == "D" else f"{n}W" for n in MA_WINDOWS[tf]],
        "rs": rs,
        "returns": rets,
        "last_close": round(float(c.iloc[-1]), 2),
        "avg_turnover_20d": round(float((c * df["volume"].to_numpy()).tail(20).mean()), 0),
    }


def _replay_matrix() -> dict:
    """Sectors x weeks matrix (built once, cached) for the rotation timeline."""
    if "matrix" in _cache:
        return _cache["matrix"]
    import json as _json
    rdir = UI_DATA / "replay"
    weeks = []
    if (rdir / "index.json").exists():
        idx = _json.loads((rdir / "index.json").read_text(encoding="utf-8"))
        weeks = [w["date"] for w in idx.get("weeks", [])]
    sectors: list[str] = []
    grid: dict[str, dict[str, dict]] = {}
    for d in weeks:
        f = rdir / f"{d}.json"
        if not f.exists():
            continue
        w = _json.loads(f.read_text(encoding="utf-8"))
        for s in w.get("sectors", []):
            name = s["sector"]
            if name not in grid:
                sectors.append(name)
                grid[name] = {}
            grid[name][d] = {"excess_1m": s.get("excess_1m"), "ret_1m": s.get("ret_1m"),
                             "rs_rank": s.get("rs_rank"),
                             "rotation": s.get("rotation_status")}
    _cache["matrix"] = {"dates": weeks, "sectors": sectors, "grid": grid}
    return _cache["matrix"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        from ui_export import _clean
        try:
            body = json.dumps(_clean(obj), allow_nan=False, default=str).encode()
        except ValueError:
            body = json.dumps({"error": "serialization"}).encode()
            code = 500
        self._send(code, body, "application/json")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 <= n <= 64_000:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_POST(self):  # noqa: N802
        """Ledger decisions, and on-demand AI research (the only routes that spend LLM tokens,
        one call per click)."""
        import urllib.parse as _up
        parsed = _up.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path.startswith("/api/fno/"):
            try:
                body = self._body()
                origin = self.headers.get("Origin")
                if origin and urllib.parse.urlparse(origin).hostname not in ("localhost", "127.0.0.1", "::1"):
                    self._json({"error": "Local requests only"}, 403)
                    return
                if "application/json" not in (self.headers.get("Content-Type") or ""):
                    raise ValueError("Content-Type application/json is required")
                if not isinstance(body, dict):
                    raise ValueError("JSON object expected")
                service = _fno_service()
                close = re.fullmatch(r"/api/fno/trades/([a-fA-F0-9]{32})/close", path)
                auto_close = re.fullmatch(r"/api/fno/auto-ledger/([a-fA-F0-9]{32})/close", path)
                if path == "/api/fno/scan":
                    self._json(service.scan())
                elif path == "/api/fno/trades/open":
                    self._json(service.open_trade(body))
                elif path == "/api/fno/paper/open":
                    self._json(service.open_paper_trade(body))
                elif close:
                    self._json(service.close_trade(close.group(1), body))
                elif path == "/api/fno/auto-ledger/toggle":
                    if not isinstance(body.get("enabled"), bool):
                        raise ValueError("enabled must be true or false")
                    self._json(service.set_auto_paper_enabled(body["enabled"]))
                elif auto_close:
                    self._json(service.close_auto_trade(auto_close.group(1), body))
                else:
                    self._json({"error": "not found"}, 404)
            except KeyError as error:
                self._json({"error": str(error).strip("'\"")}, 404)
            except (ValueError, TypeError) as error:
                self._json({"error": str(error)}, 400)
            except Exception as error:
                self._json({"error": f"F&O service unavailable: {type(error).__name__}"}, 503)
            return
        ml = re.match(r"^/api/ledger/([A-Za-z0-9&\-_.]{1,30}:\d{4}-\d{2}-\d{2})$", path)
        if ml or path == "/api/ledger-settings":
            import signal_ledger
            try:
                body = self._body()
                if not isinstance(body, dict):
                    raise ValueError("JSON object expected")
                self._json(signal_ledger.set_entry(ml.group(1), body) if ml
                           else signal_ledger.set_settings(body))
            except (KeyError, FileNotFoundError) as e:
                self._json({"error": str(e).strip("'\"")}, 404)
            except (ValueError, TypeError) as e:
                self._json({"error": str(e)}, 400)
            return
        q = _up.parse_qs(parsed.query)
        refresh = q.get("refresh", ["0"])[0] == "1"
        deep = q.get("deep", ["0"])[0] == "1"
        m = re.match(r"^/api/ai-note/([A-Za-z0-9&\-_.]{1,20})$", path)
        if m or path == "/api/ai-brief":
            from ai_notes import AiNoteError, brief, research
            try:
                out = research(m.group(1), refresh=refresh, deep=deep) if m \
                    else brief(refresh=refresh)
                self._json(out)
            except AiNoteError as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {str(e)[:200]}"}, 502)
            return
        self._json({"error": "not found"}, 404)

    def do_GET(self):  # noqa: N802
        import urllib.parse as _up
        parsed = _up.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        qs = _up.parse_qs(parsed.query)
        if path.startswith("/api/fno/"):
            try:
                service = _fno_service()
                chart = re.fullmatch(r"/api/fno/chart/([A-Za-z0-9&_.+\-]{1,40})", path)
                contracts = re.fullmatch(r"/api/fno/contracts/([A-Za-z0-9&_.+\-]{1,40})", path)
                if path == "/api/fno/status":
                    self._json(service.status())
                elif path == "/api/fno/candidates":
                    self._json(service.candidates())
                elif path == "/api/fno/trades":
                    self._json(service.trades())
                elif path == "/api/fno/auto-ledger":
                    self._json(service.auto_ledger())
                elif chart:
                    self._json(service.chart(chart.group(1), qs.get("interval", ["5minute"])[0]))
                elif contracts:
                    self._json(service.paper_contracts(contracts.group(1), qs.get("side", ["CE"])[0]))
                else:
                    self._json({"error": "not found"}, 404)
            except KeyError as error:
                self._json({"error": str(error).strip("'\"")}, 404)
            except ValueError as error:
                self._json({"error": str(error)}, 400)
            except Exception as error:
                self._json({"error": f"F&O service unavailable: {type(error).__name__}"}, 503)
            return
        if path == "/api/bundle":
            p = UI_DATA / "bundle.json"
            if p.exists():
                self._send(200, p.read_bytes(), "application/json")
            else:
                self._json({"error": "bundle missing — run python bear_reversal/ui_export.py"}, 404)
            return
        if path == "/api/breadth-history":
            p = UI_DATA / "breadth_history.json"
            if p.exists():
                self._send(200, p.read_bytes(), "application/json")
            else:
                self._json({"error": "breadth history missing — run python bear_reversal/breadth_history.py"}, 404)
            return
        m = re.match(r"^/api/replay/?$", path)
        if m:
            p = UI_DATA / "replay" / "index.json"
            self._send(200, p.read_bytes(), "application/json") if p.exists() \
                else self._json({"error": "no replay — run python bear_reversal/replay.py"}, 404)
            return
        m = re.match(r"^/api/next-bull-watch$", path)
        if m:
            p = UI_DATA / "next_bull_watch.json"
            if p.exists():
                watch = json.loads(p.read_text(encoding="utf-8"))
                try:                                  # cached AI notes only — never a model call
                    from ai_notes import attach_cached
                    attach_cached(watch)
                except Exception:
                    pass
                self._json(watch)
            else:
                self._json({"error": "no watch — produced by run_daily.py"}, 404)
            return
        if path == "/api/ipo-watch":                  # IPO scanner (ipo_watch.py) — no LLM
            p = UI_DATA / "ipo_watch.json"
            self._send(200, p.read_bytes(), "application/json") if p.exists() \
                else self._json({"error": "no IPO watch — run python bear_reversal/ipo_watch.py"}, 404)
            return
        if path in ("/api/data-health", "/api/leader-lab", "/api/must-buy-lab", "/api/winner-lab", "/api/scorecard", "/api/unseen-lab", "/api/base-lab", "/api/bull-start", "/api/bull-start-old"):   # the .py of the same name
            p = UI_DATA / f"{path.rsplit('/', 1)[1].replace('-', '_')}.json"
            self._send(200, p.read_bytes(), "application/json") if p.exists() \
                else self._json({"error": f"{p.name} is missing: run python bear_reversal/{p.stem}.py"}, 404)
            return
        if path == "/api/ledger":                     # signal ledger — no LLM, no cost
            import signal_ledger
            try:
                self._json(signal_ledger.view())
            except FileNotFoundError as e:
                self._json({"error": str(e)}, 404)
            return
        m = re.match(r"^/api/dossier/([A-Za-z0-9&\-_.]{1,20})$", path)
        if m:                                         # research dossier — no LLM, no cost
            p = UI_DATA / "next_bull_watch.json"
            if not p.exists():
                self._json({"error": "no watch — produced by run_daily.py"}, 404)
                return
            from research_dossier import build
            try:
                self._json(build(json.loads(p.read_text(encoding="utf-8")), m.group(1)))
            except KeyError as e:
                self._json({"error": str(e).strip("'\"")}, 404)
            return
        m = re.match(r"^/api/mover-structure$", path)
        if m:
            p = UI_DATA / "mover_structure.json"
            if p.exists():
                self._send(200, p.read_bytes(), "application/json")
            else:
                self._json({"error": "no structure study — run mover_structure.py"}, 404)
            return
        m = re.match(r"^/api/movers-study$", path)
        if m:
            lane = qs.get("lane", ["A"])[0]
            fname = "movers_study_laneB.json" if lane.upper() == "B" else "movers_study.json"
            p = UI_DATA / fname
            if p.exists():
                self._send(200, p.read_bytes(), "application/json")
            else:
                self._json({"error": f"no lane-{lane} study — run big_movers.py" + (" --lane-b" if lane.upper() == "B" else "")}, 404)
            return
        m = re.match(r"^/api/replay/matrix$", path)
        if m:
            self._json(_replay_matrix())
            return
        m = re.match(r"^/api/replay/(\d{4}-\d{2}-\d{2})$", path)
        if m:
            p = UI_DATA / "replay" / f"{m.group(1)}.json"
            if p.exists():
                self._send(200, p.read_bytes(), "application/json")
            else:
                self._json({"error": "unknown replay week"}, 404)
            return
        m = re.match(r"^/api/stock/([A-Za-z0-9&\-.+]+)$", path)
        if m:
            asof = qs.get("asof", [None])[0]
            payload = stock_payload(m.group(1), asof=asof, tf=qs.get("tf", ["D"])[0])
            self._json(payload if payload else {"error": "unknown symbol"}, 200 if payload else 404)
            return
        m = re.match(r"^/api/fundamentals/([A-Za-z0-9&\-_.+]{1,30})$", path)
        if m:                                         # saved Screener page only, no network
            from fundamentals import view
            sym = m.group(1).upper()
            df = _panel_candles(sym)
            close = None if df is None or not len(df) else pd.Series(df["close"].to_numpy(), pd.to_datetime(df["date"]))
            payload = view(sym, close)
            self._json(payload or {"error": "not on file"})       # an ordinary answer, not a fault
            return
        m = re.match(r"^/api/sector-stocks/(.+)$", path)
        if m:
            payload = sector_stocks(m.group(1))
            self._json(payload if payload else {"error": "no scanner snapshot"},
                       200 if payload else 404)
            return
        m = re.match(r"^/api/sector/(.+)$", path)
        if m:
            closes = _dao().sector_index_closes()
            name = m.group(1)
            if name in closes:
                s = closes[name]
                self._json({"name": name,
                            "dates": [d.strftime("%Y-%m-%d") for d in s.index],
                            "close": [round(float(v), 2) for v in s.tolist()]})
            else:
                self._json({"error": "unknown sector"}, 404)
            return
        if path == "/api/health":
            self._json({"ok": True})
            return
        # static frontend
        if path == "/":
            path = "/index.html"
        f = (DIST / path.lstrip("/")).resolve()
        if str(f).startswith(str(DIST.resolve())) and f.exists() and f.is_file():
            self._send(200, f.read_bytes(), MIME.get(f.suffix, "application/octet-stream"))
        else:
            index = DIST / "index.html"
            if index.exists() and not path.startswith("/api"):
                self._send(200, index.read_bytes(), "text/html")
            else:
                self._send(404, b"not found", "text/plain")


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8123
    print(f"Bear-Reversal UI: http://localhost:{port}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
