"""Is the data behind the scans complete? sync() downloads what identifies a stock (ISIN) and its
splits; write() records how fresh every source is, for the dashboard.

Why this exists: until 2026-12-26 the daily run refreshed prices but not these two sources, and
nothing said so. The ISIN files stopped on 2026-10-16, so 34 main-board IPOs never reached the IPO
scan; the split record stopped on 2026-10-19, so a later split looked like a 90% crash.

    python bear_reversal/data_health.py          # write ui_data/data_health.json and print it
    python bear_reversal/data_health.py --sync   # download the missing files first (NSE archives)
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

OUT = HERE / "ui_data" / "data_health.json"
LOOKBACK_DAYS = 400          # sessions this far back are checked for a missing ISIN file
SPLIT_MOVE = -0.45           # a one-day fall this large in the ADJUSTED prices is suspicious


def _paths() -> tuple[Path, Path, Path]:
    from scanner.config import get_settings
    s = get_settings()
    return (s.raw_dir / "bhavcopy", s.processed_dir / "bhavcopy_panel.parquet",
            s.raw_dir / "corporate_actions")


def missing_isin_sessions() -> list[date]:
    """Recent sessions in the price panel that have no ISIN file yet."""
    root, panel, _ = _paths()
    if not panel.exists():
        return []
    d = pd.to_datetime(pd.read_parquet(panel, columns=["date"])["date"].unique())
    have = {f.stem for f in root.glob("*/*.parquet")}
    first = d.max() - pd.Timedelta(days=LOOKBACK_DAYS)
    return sorted(x.date() for x in d if x > first and f"{x:%Y%m%d}" not in have)


def missing_sessions() -> list[pd.Timestamp]:
    """Recent sessions that follow a trading day we have no prices for."""
    from scanner.data.pit import missing_session_days
    _, panel, _ = _paths()
    p = pd.read_parquet(panel, columns=["date", "symbol", "series", "prev_close", "close"])
    p = p[(p["date"] > p["date"].max() - pd.Timedelta(days=LOOKBACK_DAYS))
          & p["series"].isin({"EQ", "BE", "BZ", "BT", "SM", "ST"})]
    return list(missing_session_days(pd.DataFrame({
        "key": p["symbol"] + "/" + p["series"], "date": p["date"],
        "prevclose": p["prev_close"], "close": p["close"]})))


def sync() -> dict:
    """Download missing ISIN files (one small file a session) and recent corporate actions."""
    from scanner.data.bhavcopy import sync_bhavcopies
    from scanner.data.corporate_actions import sync_corporate_actions
    todo = missing_isin_sessions()
    res = sync_bhavcopies(todo) if todo else {"counts": {}, "failures": []}
    # past months are cached once complete, so this fetches the current month and any gap
    acts = sync_corporate_actions(start=(date.today() - timedelta(days=LOOKBACK_DAYS)).isoformat())
    return {"sessions": res["counts"], "failed": len(res["failures"]), "corporate_actions": acts}


def kite_last() -> pd.Timestamp | None:
    """Last session of the Kite candles behind the market pages and the bear-reversal scan."""
    from data_access import DataAccess
    c = DataAccess().bench_close("broad")
    return None if c is None or not len(c) else pd.Timestamp(c.index[-1])


def _check(name: str, ok: bool, detail: str, fix: str | None = None) -> dict:
    return {"name": name, "status": "ok" if ok else "attention", "detail": detail,
            "fix": None if ok else fix}


def report() -> dict:
    from bagger_data import CACHE, NEW_PREFIX
    root, panel, acts = _paths()
    checks = []
    close = pd.read_parquet(CACHE / "close.parquet")
    names = pd.read_parquet(CACHE / "keys.parquet").set_index("key")["symbol"]
    last = close.index[-1]
    age = (pd.Timestamp.today().normalize() - last).days
    checks.append(_check("Prices", age <= 5, f"last session {last:%d %b %Y}, {close.iloc[-1].notna().sum():,} stocks traded",
                         "run python daily.py"))
    hole = missing_sessions()
    checks.append(_check(
        "Missing sessions", not hole,
        "every trading day of the last year is on file" if not hole else
        "a trading day is missing just before " + ", ".join(f"{d:%d %b %Y}" for d in hole)
        + "; that day's price moves are lost, so breadth and breakouts can be slightly off",
        "run python daily.py"))
    try:
        kite = kite_last()
    except Exception:
        kite = None
    checks.append(_check(
        "Kite prices", kite is not None and (last - kite).days <= 5,
        "no Nifty 500 candles on file" if kite is None else
        f"last session {kite:%d %b %Y}; used by Bear reversal, Overview, Sectors and Top movers",
        "run python daily.py and complete the Kite login"))
    gap = missing_isin_sessions()
    temp = [names[k] for k in close.columns if k.startswith(NEW_PREFIX)]
    checks.append(_check(
        "New listings and renames", not gap,
        "every session has its ISIN file" if not gap else
        f"{len(gap)} sessions have no ISIN file (since {gap[0]:%d %b %Y}); {len(temp)} new listings are "
        "identified from NSE's IPO list and the SME board instead", "run python daily.py"))
    files = [f for f in acts.glob("*.json")]
    newest = max((f.stat().st_mtime for f in files), default=0)
    days = (datetime.now().timestamp() - newest) / 86400 if newest else 999
    checks.append(_check("Splits and bonuses", days <= 7,
                         f"record last updated {int(days)} days ago" if newest else "no record on file",
                         "run python daily.py"))
    r = close.iloc[-60:].pct_change(fill_method=None)
    bad = r.stack()
    bad = bad[bad <= SPLIT_MOVE]
    odd = [{"symbol": str(names.get(k, k)), "date": str(d.date()), "move": round(float(v), 3)}
           for (d, k), v in bad.items()]
    checks.append(_check("Falls that may be a missed split", not odd,
                         "none in the last 60 sessions" if not odd else
                         ", ".join(f"{o['symbol']} {o['move']:+.0%} on {o['date']}" for o in odd[:6]),
                         "no scan can pick these until the split record is updated"
                         if days > 7 else "check the company announcement"))
    from leader_score import labels
    n = len(labels())
    checks.append(_check("Industry labels", n >= 1000, f"{n:,} companies", "run python bear_reversal/leader_score.py"))
    return {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "as_of": str(last.date()), "kite_as_of": None if kite is None else str(kite.date()), "ok": all(c["status"] == "ok" for c in checks),
            "checks": checks, "possible_splits": odd, "new_listings": temp}


def write() -> dict:
    out = report()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


if __name__ == "__main__":
    if "--sync" in sys.argv:
        print(sync())
    for c in write()["checks"]:
        print(f"{c['status']:9s} {c['name']}: {c['detail']}")
