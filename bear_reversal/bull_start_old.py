"""The start rule on 2000-2014, years it had never seen (step 6 of docs/BREADTH_AUDIT_2026-12-26.md).

market_ladder.start_frame was chosen on 2015-26. This module runs it, unchanged, on NSE's older daily
price files. They are kept apart from the live data (data/raw/bhavcopy_old), so no scan can read them.

Fixed on 26 Dec 2026, before any result was seen:
  * the rule is market_ladder's own: washout under 35%, 45% and 60% held five sessions, nine months;
  * a confirmed start "worked" if the index was 25% or more higher a year later, the measure the
    Bull Start page already uses; it is compared with every other day of the same years;
  * the index is the page's own: equal weight, stocks trading Rs 1 crore or more a day. As Rs 1 crore
    was a much larger sum then, the 500 most traded stocks are shown as a second index;
  * nothing is tuned on these years.

    python bear_reversal/bull_start_old.py download     # 2000-2013, resumable, a few minutes
    python bear_reversal/bull_start_old.py test         # rebuild the panel, write ui_data/bull_start_old.json
"""
from __future__ import annotations

import io
import json
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import httpx
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import bull_start as bs                                                # noqa: E402
import market_ladder as ml                                             # noqa: E402
from bagger_data import is_fund                                        # noqa: E402
from scanner.config import get_settings                                # noqa: E402
from scanner.data.bhavcopy import HEADERS, LEGACY_URL                  # noqa: E402
from scanner.data.corporate_actions import load_events, sync_corporate_actions   # noqa: E402
from scanner.data.pit import MAX_SESSION_GAP, back_adjust, missing_session_days   # noqa: E402

FIRST, LAST = date(2000, 1, 1), date(2013, 12, 31)
WORKERS, PACE_S = 4, 0.4            # four connections, each at most one request per 0.4 s
JOIN_TO = "2016-06-30"              # the live files are added up to here: a 2014 signal needs its next year
SINCE = "2000-09-01"                # the first 160 sessions only fill the 200-day average
NEW_YEARS_END = "2014-12-31"        # the rule was chosen on 2015-26
SERIES = {"EQ", "BE", "BZ"}
GAP_DOWN, GAP_UP = 0.65, 1.6         # an overnight move past these is a split, not a price
SYMBOLS_URL = "https://nsearchives.nseindia.com/content/equities/symbolchange.csv"
OUT = HERE / "ui_data" / "bull_start_old.json"


def root() -> Path:
    return get_settings().raw_dir / "bhavcopy_old"


def day_file(d: date) -> Path:
    return root() / str(d.year) / f"{d:%Y%m%d}.zip"


def _no_file() -> set[str]:
    p = root() / "no_file.json"
    return set(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else set()


def download(days: list[date]) -> dict:
    """Fetch the given days. A day NSE has no file for (404) is remembered and not asked again."""
    known = _no_file()
    todo = [d for d in days if not day_file(d).exists() and str(d) not in known]
    for y in {d.year for d in todo}:
        (root() / str(y)).mkdir(parents=True, exist_ok=True)
    counts, missing, errors = {"ok": 0}, [], []

    def work(part: list[date]) -> None:
        with httpx.Client(timeout=30, headers=HEADERS, follow_redirects=True) as c:
            for d in part:
                t0, last = time.time(), ""
                for attempt in range(4):
                    try:
                        r = c.get(LEGACY_URL.format(y=d.year, mon=d.strftime("%b").upper(), d=d))
                    except httpx.HTTPError as e:
                        last = type(e).__name__
                    else:
                        if r.status_code == 200 and r.content[:2] == b"PK":
                            day_file(d).write_bytes(r.content)
                            counts["ok"] += 1
                            last = "ok"
                            break
                        if r.status_code == 404:
                            missing.append(str(d))
                            last = "ok"
                            break
                        last = f"HTTP {r.status_code}"
                    time.sleep(3 * 2 ** attempt)
                if last != "ok":
                    errors.append(f"{d}: {last}")
                    if len(errors) > 20:            # NSE is refusing: stop asking
                        return
                time.sleep(max(0.0, PACE_S - (time.time() - t0)))

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(work, [todo[k::WORKERS] for k in range(WORKERS)]))
    if missing:
        (root() / "no_file.json").write_text(json.dumps(sorted(known | set(missing))), encoding="utf-8")
    return {"asked": len(todo), **counts, "no_file": len(missing), "errors": errors}


def weekdays() -> list[date]:
    every = (FIRST + timedelta(days=k) for k in range((LAST - FIRST).days + 1))
    return [d for d in every if d.weekday() < 5]


def download_records() -> None:
    """NSE's symbol changes, and its split and bonus record (thin before 2006)."""
    r = httpx.get(SYMBOLS_URL, headers=HEADERS, timeout=30)
    r.raise_for_status()
    (root() / "symbolchange.csv").write_bytes(r.content)
    print(sync_corporate_actions(str(FIRST), str(LAST), root() / "corporate_actions"))


def symbol_changes() -> pd.DataFrame:
    rows = [line.rsplit(",", 3)[1:] for line in
            (root() / "symbolchange.csv").read_text(encoding="utf-8", errors="replace").splitlines()[1:]]
    ch = pd.DataFrame([r for r in rows if len(r) == 3], columns=["old", "new", "date"])
    ch["date"] = pd.to_datetime(ch["date"].str.strip(), format="%d-%b-%Y", errors="coerce")
    ch["old"], ch["new"] = ch["old"].str.strip(), ch["new"].str.strip()
    return ch.dropna().query("old != new").sort_values("date").reset_index(drop=True)


def latest_symbol(symbol: pd.Series, day: pd.Series, changes: pd.DataFrame) -> pd.Series:
    """The name each row's stock trades under today. Files before 2011 have no ISIN, so a stock is
    followed through NSE's symbol changes; a symbol given to another company later stays apart."""
    steps = {old: list(zip(g["date"], g["new"])) for old, g in changes.groupby("old")}

    def follow(name: str, d: pd.Timestamp) -> str:
        while True:
            step = next((x for x in steps.get(name, ()) if x[0] > d), None)
            if step is None:
                return name
            d, name = step

    out = symbol.to_numpy(dtype=object, copy=True)
    for old, at in symbol.reset_index(drop=True).groupby(symbol.to_numpy()).indices.items():
        if old in steps:
            when = pd.DatetimeIndex([w for w, _ in steps[old]])
            k = when.searchsorted(day.iloc[at], side="right")         # changes already behind the row
            names = [follow(old, w) for w in [pd.Timestamp.min, *when]]
            out[at] = [names[i] for i in k]
    return pd.Series(out, index=symbol.index)


def read_days() -> pd.DataFrame:
    """Every main-board line of the old files: date, symbol, isin ('' before 2011) and prices."""
    cols = {"SYMBOL": "symbol", "SERIES": "series", "ISIN": "isin", "OPEN": "open", "HIGH": "high", "LOW": "low",
            "CLOSE": "close", "PREVCLOSE": "prevclose", "TOTTRDQTY": "volume", "TOTTRDVAL": "turnover"}
    frames = []
    for f in sorted(root().glob("*/*.zip")):
        with zipfile.ZipFile(f) as z:
            d = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), na_filter=False, skipinitialspace=True)
        d = d.rename(columns=lambda c: cols.get(str(c).strip(), c))
        d["isin"] = d["isin"].astype(str).str.strip() if "isin" in d else ""
        frames.append(d[list(cols.values())].assign(date=pd.Timestamp(f.stem)))
    raw = pd.concat(frames, ignore_index=True)
    for c in ("symbol", "series"):
        raw[c] = raw[c].astype(str).str.strip()
    raw = raw[raw["series"].isin(SERIES)]
    for c in ("open", "high", "low", "close", "prevclose", "volume", "turnover"):
        raw[c] = pd.to_numeric(raw[c], errors="coerce").astype(float)
    return raw[raw["close"] > 0].reset_index(drop=True)


def one_line_per_stock(raw: pd.DataFrame) -> pd.DataFrame:
    """Key every row by the stock's name today and keep one line a day: the one that traded most in
    that month. (From July to December 2001 every stock traded as EQ and BE at once, at different
    prices.) Funds go out: by ISIN where there is one, else by name."""
    raw = raw.assign(key=latest_symbol(raw["symbol"], raw["date"], symbol_changes()))
    fund = raw["key"].isin(raw.loc[(raw["isin"] != "") & ~raw["isin"].str.match(r"^INE.{4}01"), "key"].unique())
    raw = raw[~(fund | raw["key"].map({k: is_fund(k) for k in raw["key"].unique()}))]
    month = raw["date"].dt.year * 12 + raw["date"].dt.month
    raw = raw.assign(line=raw.groupby([raw["key"], month, raw["series"]])["turnover"].transform("sum"))
    return (raw.sort_values(["line", "turnover"], ascending=False).drop_duplicates(["date", "key"])
               .sort_values(["key", "date"]).drop(columns="line").reset_index(drop=True))


def events() -> pd.DataFrame:
    ev = pd.concat([load_events(root() / "corporate_actions"), load_events()], ignore_index=True)
    ev["key"] = latest_symbol(ev["symbol"].astype(str), pd.to_datetime(ev["ex_date"]), symbol_changes())
    return ev.drop_duplicates(["key", "ex_date"])


def unrecorded(adj: pd.DataFrame) -> pd.DataFrame:
    """Splits that neither NSE's record nor the standard ratios caught (a split plus a bonus, a
    demerger, years before the record starts): an overnight gap beyond GAP_DOWN or GAP_UP, which
    NSE's daily price bands do not allow. A crash during the day stays a crash."""
    adj = adj.sort_values(["key", "date"])
    day = adj["date"].map({d: i for i, d in enumerate(sorted(adj["date"].unique()))})
    apart = day - day.groupby(adj["key"]).shift(1)
    first = adj["open"].where(adj["open"] > 0, adj["close"])
    gap = first / adj.groupby("key")["close"].shift(1)
    hit = (apart <= MAX_SESSION_GAP) & ((gap < GAP_DOWN) | (gap > GAP_UP))
    x = adj[hit]
    return pd.DataFrame({"key": x["key"], "ex_date": x["date"], "mult": x["factor"] * gap[hit], "spin_off": False})


def panel() -> pd.DataFrame:
    """Old files plus the first live years, one adjusted row per stock and day."""
    live = [pd.read_parquet(f) for y in ("2014", "2015", "2016")
            for f in sorted((get_settings().raw_dir / "bhavcopy" / y).glob("*.parquet"))]
    raw = pd.concat([read_days(), *live], ignore_index=True)
    raw["date"] = pd.to_datetime(raw["date"]).astype("datetime64[ns]")
    raw, ev = one_line_per_stock(raw[raw["date"] <= JOIN_TO]), events()
    more = unrecorded(back_adjust(raw, ev))
    return back_adjust(raw, pd.concat([more, ev], ignore_index=True).drop_duplicates(["key", "ex_date"]))


def lost_sessions(raw: pd.DataFrame) -> list[date]:
    """Days without a file on which the market seems to have traded (Diwali, budget weekends)."""
    days = pd.DatetimeIndex(sorted(raw["date"].unique()))
    out = []
    for d in missing_session_days(raw):
        i = days.get_loc(d)
        out += [x.date() for x in pd.date_range(days[i - 1], d, inclusive="neither")] if i else []
    return out


def test(adj: pd.DataFrame | None = None) -> dict:
    """Run market_ladder's rule, as configured for the live scans, on SINCE to NEW_YEARS_END."""
    adj = panel() if adj is None else adj
    close = adj.pivot(index="date", columns="key", values="close").sort_index()
    turnover = adj.pivot(index="date", columns="key", values="turnover").sort_index()
    cfg = ml.config()
    above, n = ml.above_200dma(close)
    f = ml.frame(above / n.clip(lower=1), cfg, n).loc[:NEW_YEARS_END]
    s = ml.start_frame(f, cfg)
    shown = f["b200"].loc[SINCE:].dropna()
    main, top = (bs.market_index(close, turnover, SINCE, k) for k in (None, 500))
    rows = bs.recoveries(f, s, main, SINCE)
    for r, r500 in zip(rows, bs.recoveries(f, s, top, SINCE)):
        for k in ("ready", "start"):
            if r[k]:
                r[k]["m12_top500"] = r500[k]["m12"]
    return {"from": str(shown.index[0].date()), "to": str(shown.index[-1].date()),
            "stocks": [int(n[shown.index[0]]), int(n[shown.index[-1]])],
            "lines": {"ready": cfg["prove_it"], "confirmed": cfg["confirmed"], "washout": cfg["washout"], "hold": int(cfg["hold"])},
            "worked": bs.WORKED, "every_day": bs.every_day(main, shown.index),
            "series": {"dates": [str(d.date()) for d in shown.index], "breadth200": [round(float(v), 4) for v in shown]},
            "recoveries": rows[::-1]}


def main() -> int:
    t = time.time()
    if (sys.argv[1] if len(sys.argv) > 1 else "test") == "download":
        print(download(weekdays()), f"{time.time() - t:.0f}s")
        download_records()
        raw = one_line_per_stock(read_days())
        print("weekend sessions:", download(lost_sessions(raw)), f"{time.time() - t:.0f}s")
        return 0
    d = test()
    OUT.write_text(json.dumps(d, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    pct = lambda v: "   -" if v is None else f"{v:+4.0%}"
    print(d["from"], d["to"], d["stocks"], d["every_day"], f"{time.time() - t:.0f}s")
    for r in reversed(d["recoveries"]):
        print(f"low {r['low_date']} {r['low']:.0%}", *(
            f"| {k} {r[k]['date']} after {r[k]['wait']:3d}, up {pct(r[k]['gain_from_low'])}: 6m {pct(r[k]['m6'])} "
            f"12m {pct(r[k]['m12'])} worst {pct(r[k]['worst'])} (top 500 12m {pct(r[k]['m12_top500'])})"
            if r[k] else f"| {k} never" for k in ("ready", "start")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
