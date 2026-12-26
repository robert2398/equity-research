"""Full-market NSE bhavcopy ingestion (Lane B universe, incl. delisted names).

Source: official daily `sec_bhavdata_full_DDMMYYYY.csv` on archives.nseindia.com
(available from 2020-01-02 onward). ~2,000 rows/day = EVERY listed security in
EVERY series (EQ/BE/BZ mainboard, SM/ST SME board), including names that have
since been delisted — the survivorship-free cohort the big-movers plan needs.

Commands:
    python bear_reversal/bhavcopy.py download           # incremental, resumable
    python bear_reversal/bhavcopy.py panel              # build unified parquet
    python bear_reversal/bhavcopy.py gaps               # coverage report

Raw CSVs: data/raw/bhavcopy/YYYY-MM-DD.csv (gitignored)
Panel:    data/processed/bhavcopy_panel.parquet
"""
from __future__ import annotations

import io
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

from data_access import DataAccess  # noqa: E402

RAW_DIR = None  # set in main
URL = "https://archives.nseindia.com/products/content/sec_bhavdata_full_{ddmmyyyy}.csv"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36",
           "Accept": "text/csv,*/*", "Referer": "https://www.nseindia.com/"}
MIN_DELAY_S = 0.7
WEEKEND_DAYS = 10            # weekend days this recent are asked for: NSE trades on some of them
ARCHIVE_START = date(2020, 1, 2)

COLS = {"SYMBOL": "symbol", " SERIES": "series", "DATE1": "date", "DATE": "date",
        "PREV_CLOSE": "prev_close",
        " OPEN_PRICE": "open", " HIGH_PRICE": "high", " LOW_PRICE": "low", " CLOSE_PRICE": "close",
        " AVG_PRICE": "avg_price", " TTL_TRD_QNTY": "quantity", " TURNOVER_LACS": "turnover_lacs",
        " NO_OF_TRADES": "trades", " DELIV_QTY": "deliv_qty", " DELIV_PER": "deliv_per"}


def _ddmmyyyy(d: date) -> str:
    return d.strftime("%d%m%Y")


def file_day(text: str) -> date | None:
    """The session a file is really for: on a day without trading NSE can serve the previous one."""
    try:
        head, row = text.splitlines()[:2]
        k = [c.strip() for c in head.split(",")].index("DATE1")
        return datetime.strptime(row.split(",")[k].strip(), "%d-%b-%Y").date()
    except (ValueError, IndexError):
        return None


def suspected_sessions(panel: pd.DataFrame | None = None) -> list[date]:
    """Calendar days on which the market may have traded although we have no file: the days just
    before a session whose previous closes do not match (scanner.data.pit.missing_session_days)."""
    from scanner.data.pit import missing_session_days
    if panel is None:
        path = DataAccess().store.settings.processed_dir / "bhavcopy_panel.parquet"
        if not path.exists():
            return []
        panel = pd.read_parquet(path, columns=["date", "symbol", "series", "prev_close", "close"])
    p = panel[panel["series"].isin({"EQ", "BE", "BZ", "BT", "SM", "ST"})]
    raw = pd.DataFrame({"key": p["symbol"] + "/" + p["series"], "date": p["date"],
                        "prevclose": p["prev_close"], "close": p["close"]})
    days = pd.DatetimeIndex(sorted(raw["date"].unique()))
    out = []
    for d in missing_session_days(raw):
        i = days.get_loc(d)
        out += [x.date() for x in pd.date_range(days[i - 1], d, inclusive="neither")] if i else []
    return out


def days_to_ask(start: date, end: date, suspected=()) -> list[date]:
    """Every weekday, the weekend days of the last WEEKEND_DAYS, and any suspected session."""
    recent, suspected = date.today() - timedelta(days=WEEKEND_DAYS), set(suspected)
    days = (start + timedelta(days=k) for k in range((end - start).days + 1))
    return [d for d in days if d.weekday() < 5 or d >= recent or d in suspected]


def download(start: date | None = None, end: date | None = None) -> dict:
    dao = DataAccess()
    raw = dao.store.settings.raw_dir / "bhavcopy"
    raw.mkdir(parents=True, exist_ok=True)
    end = end or date.today()
    start = start or ARCHIVE_START
    manifest_path = raw / "manifest.json"
    manifest = {"downloaded": 0, "skipped_existing": 0, "non_trading": 0, "errors": []}
    todo = days_to_ask(start, end, suspected_sessions())

    def keep(r, d: date, out: Path) -> bool:
        if not r.text.startswith("SYMBOL"):
            return False
        if d.weekday() >= 5 and file_day(r.text) != d:
            manifest["non_trading"] += 1        # an ordinary weekend: NSE sent another day's file
            return True
        out.write_text(r.text, encoding="utf-8")
        manifest["downloaded"] += 1
        return True

    with httpx.Client(timeout=30, follow_redirects=True, headers=HEADERS) as c:
        # warm the session once
        try:
            c.get("https://www.nseindia.com/", headers=HEADERS)
        except Exception:
            pass
        for i, d in enumerate(todo):
            out = raw / f"{d.isoformat()}.csv"
            if out.exists():
                manifest["skipped_existing"] += 1
                continue
            url = URL.format(ddmmyyyy=_ddmmyyyy(d))
            try:
                r = c.get(url)
                if r.status_code == 200 and keep(r, d, out):
                    pass
                elif r.status_code == 404:
                    manifest["non_trading"] += 1        # holiday
                elif r.status_code in (503, 999, 429):
                    time.sleep(8)
                    r = c.get(url)
                    if not (r.status_code == 200 and keep(r, d, out)):
                        manifest["errors"].append(f"{d}: HTTP {r.status_code}")
                else:
                    manifest["errors"].append(f"{d}: HTTP {r.status_code}")
            except Exception as e:
                manifest["errors"].append(f"{d}: {type(e).__name__}")
            time.sleep(MIN_DELAY_S)
            if (i + 1) % 100 == 0:
                print(f"  {i+1}/{len(todo)} days | +{manifest['downloaded']} new", flush=True)
    manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(f"download done: {manifest['downloaded']} new, {manifest['skipped_existing']} existing, "
          f"{manifest['non_trading']} non-trading, {len(manifest['errors'])} errors")
    return manifest


def build_panel() -> Path:
    dao = DataAccess()
    raw = dao.store.settings.raw_dir / "bhavcopy"
    files = sorted(raw.glob("*.csv"))
    if not files:
        raise SystemExit("no bhavcopy files — run `python bear_reversal/bhavcopy.py download`")
    frames = []
    keep = ["symbol", "series", "date", "prev_close", "open", "high", "low", "close",
            "avg_price", "quantity", "turnover_lacs", "trades", "deliv_qty", "deliv_per"]
    for f in files:
        try:
            df = pd.read_csv(f)
        except Exception:
            continue
        df.columns = [str(c).strip() for c in df.columns]
        ren = {k.strip(): v for k, v in COLS.items()}
        df = df.rename(columns={k: v for k, v in ren.items() if k in df.columns})
        df = df[[c for c in keep if c in df.columns]].copy()
        df["series"] = df["series"].astype(str).str.strip()
        for col in ("prev_close", "open", "high", "low", "close", "avg_price"):
            if col in df:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        for col in ("quantity", "turnover_lacs", "trades", "deliv_qty", "deliv_per"):
            if col in df:
                df[col] = pd.to_numeric(df[col].astype(str).str.replace(",", ""), errors="coerce")
        frames.append(df)
    panel = pd.concat(frames, ignore_index=True)
    # holiday URLs return the previous session's file: trust the INTERNAL date
    # column and dedupe — never trust the filename.
    panel["date"] = pd.to_datetime(panel["date"].astype(str).str.strip(), format="%d-%b-%Y")
    panel = panel.drop_duplicates(subset=["symbol", "series", "date"], keep="first")
    panel["turnover_inr"] = panel["turnover_lacs"] * 1e5
    panel = panel.sort_values(["symbol", "series", "date"]).reset_index(drop=True)
    out = dao.store.settings.processed_dir / "bhavcopy_panel.parquet"
    panel.to_parquet(out, index=False)
    syms = panel["symbol"].nunique()
    print(f"panel -> {out}: {len(panel):,} rows | {syms:,} symbols | "
          f"{panel['date'].min().date()} .. {panel['date'].max().date()} | "
          f"series: {dict(panel['series'].value_counts().head(6))}")
    return out


def gaps() -> dict:
    dao = DataAccess()
    raw = dao.store.settings.raw_dir / "bhavcopy"
    have = sorted(p.stem for p in raw.glob("*.csv"))
    print(f"files: {len(have)} | range: {have[0] if have else '-'} .. {have[-1] if have else '-'}")
    if len(have) >= 2:
        d0, d1 = date.fromisoformat(have[0]), date.fromisoformat(have[-1])
        missing = []
        d = d0
        while d <= d1:
            if d.weekday() < 5 and d.isoformat() not in set(have):
                missing.append(d.isoformat())
            d += timedelta(days=1)
        print(f"missing weekdays inside range: {len(missing)} (holidays or failed downloads)")
        if missing[:10]:
            print("  first few:", missing[:10])
        lost = [d.isoformat() for d in suspected_sessions()]
        print(f"days that may hold a session we do not have: {', '.join(lost) or 'none'}")
    return {"files": len(have)}


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "download"
    if cmd == "download":
        download()
    elif cmd == "panel":
        build_panel()
    elif cmd == "gaps":
        gaps()
    elif cmd == "all":
        download()
        build_panel()
    return 0


if __name__ == "__main__":
    sys.exit(main())
