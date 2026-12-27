"""Prices no scan rule was chosen on, for unseen_lab.py.

  NSE SME board, 2012-19    the rules were chosen on the SME panel, which starts in January 2020. The files of 2012-13 are
                            on disk (bull_start_old.py); those of 2014-19 were saved for the main board only, so the SME
                            lines are fetched again here.
  BSE, 2012 to today        companies that are not on NSE: the BSE SME platform, and the BSE-only main board.

Kept apart from the live data (data/raw/bhavcopy_nse_all, data/raw/bhavcopy_bse), so no scan can read them. Both are
the exchanges' own public daily files, companies that vanished included.

    python bear_reversal/unseen_data.py nse     # 2014-19, about 100 MB, resumable, a few minutes
    python bear_reversal/unseen_data.py bse     # 2012 on, about 400 MB, resumable, about twenty minutes
    python bear_reversal/unseen_data.py build-nse build-bse build-ipos      # the panels, in state/unseen
"""
from __future__ import annotations

import io
import json
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

WORKERS, PACE_S = 4, 0.4            # four connections, each at most one request per 0.4 s
BSE = "https://www.bseindia.com/download/BhavCopy/Equity/"
BSE_NEW, BSE_ISIN = pd.Timestamp("2024-07-01"), pd.Timestamp("2016-01-01")     # when the file layouts changed
COLS = ["code", "isin", "symbol", "group", "open", "high", "low", "close", "prevclose", "volume", "turnover"]
OLD = dict(zip(["SC_CODE", "ISIN_CODE", "SC_NAME", "SC_GROUP", "OPEN", "HIGH", "LOW", "CLOSE", "PREVCLOSE", "NO_OF_SHRS", "NET_TURNOV"], COLS))
NEW = dict(zip(["FinInstrmId", "ISIN", "TckrSymb", "SctySrs", "OpnPric", "HghPric", "LwPric", "ClsPric", "PrvsClsgPric", "TtlTradgVol", "TtlTrfVal"], COLS))


def root(which: str) -> Path:
    from scanner.config import get_settings
    return get_settings().raw_dir / {"nse": "bhavcopy_nse_all", "bse": "bhavcopy_bse"}[which]


def sessions() -> pd.DatetimeIndex:
    """NSE's trading days since 2012: the old files' names, then the live panel's calendar."""
    from bagger_data import CACHE, build
    from bull_start_old import root as old_root
    build()
    old = [pd.Timestamp(f.stem) for y in (2012, 2013) for f in (old_root() / str(y)).glob("*.zip")]
    return pd.DatetimeIndex(sorted(old)).append(pd.read_parquet(CACHE / "close.parquet", columns=[]).index)


def _zip_csv(b: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        # a few BSE files hold a line with two rows run together: that line is lost, not the day
        return pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), skipinitialspace=True, low_memory=False, on_bad_lines="skip")


def _nse_day(c, d: pd.Timestamp) -> pd.DataFrame | None:
    from scanner.data.bhavcopy import LEGACY_URL
    r = c.get(LEGACY_URL.format(y=d.year, mon=d.strftime("%b").upper(), d=d))
    if r.status_code == 404:
        return None
    r.raise_for_status()
    x = _zip_csv(r.content).rename(columns=str.strip)
    x = x[x["SERIES"].astype(str).str.strip().isin({"SM", "ST", "EQ", "BE", "BZ"})]
    return pd.DataFrame({"symbol": x["SYMBOL"].astype(str).str.strip(), "series": x["SERIES"].astype(str).str.strip(),
                         "isin": x["ISIN"].astype(str).str.strip(), "open": x["OPEN"], "high": x["HIGH"], "low": x["LOW"],
                         "close": x["CLOSE"], "prevclose": x["PREVCLOSE"], "volume": x["TOTTRDQTY"], "turnover": x["TOTTRDVAL"]})


def _bse_day(c, d: pd.Timestamp) -> pd.DataFrame | None:
    names = ([f"BhavCopy_BSE_CM_0_0_0_{d:%Y%m%d}_F_0000.CSV"] if d >= BSE_NEW else
             ([f"EQ_ISINCODE_{d:%d%m%y}.zip"] if d >= BSE_ISIN else []) + [f"EQ{d:%d%m%y}_CSV.ZIP"])
    for n in names:
        r = c.get(BSE + n)
        if r.status_code == 404 or r.content[:15].lower().startswith((b"<!doctype", b"<html")):    # BSE answers a missing file with a page
            continue
        r.raise_for_status()
        x = pd.read_csv(io.BytesIO(r.content), low_memory=False) if n.endswith("CSV") else _zip_csv(r.content)
        x = x.rename(columns=lambda k: str(k).strip()).rename(columns=NEW if n.endswith("CSV") else OLD)
        x = x.reindex(columns=COLS)
        for k in ("isin", "symbol", "group"):
            x[k] = x[k].fillna("").astype(str).str.strip()
        return x[x["group"].isin({"A", "B", "T", "X", "XT", "XC", "XD", "Z", "ZP", "P", "D", "DT", "M", "MT", "MS", "TS"})]
    return None


def download(which: str) -> dict:
    """Fetch the days that are not on disk. A day without a file is remembered and not asked again."""
    import httpx
    days = sessions()
    days = days[(days >= "2014-01-01") & (days < "2020-01-01")] if which == "nse" else days
    out, note = root(which), root(which) / "no_file.json"
    none = set(json.loads(note.read_text())) if note.exists() else set()
    path = lambda d: out / str(d.year) / f"{d:%Y%m%d}.parquet"                         # noqa: E731
    todo = [d for d in days if str(d.date()) not in none and not path(d).exists()]
    for y in {d.year for d in todo}:
        (out / str(y)).mkdir(parents=True, exist_ok=True)
    got, missing, errors, day = [], [], [], {"nse": _nse_day, "bse": _bse_day}[which]
    if which == "nse":
        from scanner.data.bhavcopy import HEADERS as head
    else:
        head = {"User-Agent": "python-httpx"}

    def work(part):
        with httpx.Client(timeout=40, headers=head, follow_redirects=True) as c:
            for d in part:
                t0, last = time.time(), ""
                for attempt in range(4):
                    try:
                        x = day(c, d)
                    except (httpx.HTTPError, zipfile.BadZipFile, KeyError) as e:
                        last = f"{type(e).__name__} {e}"[:120]
                        time.sleep(3 * 2 ** attempt)
                        continue
                    last = ""
                    if x is None:
                        missing.append(str(d.date()))
                    else:
                        x.to_parquet(path(d), index=False)
                        got.append(d)
                    break
                if last:
                    errors.append(f"{d.date()}: {last}")
                    if len(errors) > 20:            # the exchange is refusing: stop asking
                        return
                time.sleep(max(0.0, PACE_S - (time.time() - t0)))

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(work, [todo[k::WORKERS] for k in range(WORKERS)]))
    out.mkdir(parents=True, exist_ok=True)
    note.write_text(json.dumps(sorted(none | set(missing))))
    return {"asked": len(todo), "ok": len(got), "no_file": missing[:20], "errors": errors[:20]}


# --------------------------------------------------------------------------- panels
STATE = HERE / "state" / "unseen"
FIELDS = ("open", "high", "low", "close", "turnover", "volume")
BSE_SME = {"M", "MT", "MS", "TS"}
WIDE_FLOOR = 5e6                    # Rs 50 lakh a day; the live Next Bull floor is Rs 2 crore
BREAK_DAYS = 15                     # a price that comes back changed after a longer stop is a new share, not a profit


def _days(which: str, first: str = "2012", last: str = "2100") -> pd.DataFrame:
    files = [f for f in sorted(root(which).glob("*/*.parquet")) if first <= f.stem < last]
    with ThreadPoolExecutor(8) as ex:
        parts = list(ex.map(lambda f: pd.read_parquet(f).assign(date=pd.Timestamp(f.stem)), files))
    d = pd.concat(parts, ignore_index=True)
    for c in ("open", "high", "low", "close", "prevclose", "volume", "turnover"):
        d[c] = pd.to_numeric(d[c], errors="coerce").astype(float)
    return d[d["close"] > 0]


def _cut_restarts(raw: pd.DataFrame) -> pd.DataFrame:
    """A stock that stops for over BREAK_DAYS and returns at under half or over twice the price has usually had its capital
    rewritten. What comes after is another key, so no result runs across it."""
    raw = raw.sort_values(["key", "date"]).reset_index(drop=True)
    g = raw.groupby("key")
    x = raw["close"] / g["close"].shift(1)
    new = (g["date"].diff().dt.days > BREAK_DAYS) & ((x > 2) | (x < .5))
    n = new.groupby(raw["key"]).cumsum()
    raw["key"] = raw["key"].where(n == 0, raw["key"] + "#" + n.astype(int).astype(str))
    return raw


def _wide(raw: pd.DataFrame, sme=None, t2t=None) -> dict[str, pd.DataFrame]:
    """The dict sme_data.load() returns, from one long table of raw prices, split-adjusted the same way."""
    from sme_data import _adjust
    raw = _cut_restarts(raw)
    adj = _adjust(raw)
    w = {c: (raw if c == "turnover" else adj).pivot(index="date", columns="key", values=c).sort_index() for c in FIELDS}
    w["close_raw"] = raw.pivot(index="date", columns="key", values="close").sort_index()
    if sme is not None:
        w["is_sme"] = raw.assign(v=raw[sme[0]].isin(sme[1])).pivot(index="date", columns="key", values="v").sort_index()
        w["is_t2t"] = raw.assign(v=raw[sme[0]].isin(t2t)).pivot(index="date", columns="key", values="v").sort_index()
    return w


def _save(name: str, w: dict, facts: pd.DataFrame) -> None:
    d = STATE / name
    d.mkdir(parents=True, exist_ok=True)
    for k, f in w.items():
        (f.astype("float32") if k not in ("is_sme", "is_t2t") else f).to_parquet(d / f"{k}.parquet")
    facts.to_parquet(d / "facts.parquet")


def load(name: str) -> dict:
    """close, open ... as sme_data.load(), plus `facts`: name, first session and first previous close of each stock."""
    d = STATE / name
    w = {f.stem: pd.read_parquet(f) for f in d.glob("*.parquet")}
    w["symbol"] = pd.Series(w["close"].columns, index=w["close"].columns)
    return w


def _facts(raw: pd.DataFrame, name: str) -> pd.DataFrame:
    raw = raw.sort_values("date")
    g = raw.groupby("key")
    first = g.first()
    return pd.DataFrame({"name": g[name].last(), "first": first["date"], "issue": first["prevclose"], "first_turnover": first["turnover"],
                         "first_close": first["close"], "last": g["date"].last()})


def build_nse_sme() -> None:
    """Every company that traded on the NSE SME board before 2020, with its later prices on either board."""
    from bull_start_old import root as old_root, symbol_changes, latest_symbol
    parts = []
    for y in (2012, 2013):
        for f in sorted((old_root() / str(y)).glob("*.zip")):
            x = _zip_csv(f.read_bytes()).rename(columns=str.strip)
            x = x[x["SERIES"].astype(str).str.strip().isin({"SM", "ST", "EQ", "BE", "BZ"})]
            parts.append(pd.DataFrame({"symbol": x["SYMBOL"].astype(str).str.strip(), "series": x["SERIES"].astype(str).str.strip(),
                                       "isin": x["ISIN"].astype(str).str.strip(), "open": x["OPEN"], "high": x["HIGH"], "low": x["LOW"], "close": x["CLOSE"],
                                       "prevclose": x["PREVCLOSE"], "volume": x["TOTTRDQTY"], "turnover": x["TOTTRDVAL"], "date": pd.Timestamp(f.stem)}))
    raw = pd.concat([*parts, _days("nse")], ignore_index=True)
    ids = set(raw.loc[raw["series"].isin({"SM", "ST"}), "isin"].str[:9])
    raw = raw[raw["isin"].str[:9].isin(ids)]
    from scanner.config import get_settings
    new = pd.read_parquet(get_settings().processed_dir / "bhavcopy_panel.parquet",
                          columns=["date", "symbol", "series", "prev_close", "open", "high", "low", "close", "quantity", "turnover_inr"])
    new = new[new["series"].isin({"SM", "ST", "EQ", "BE", "BZ"})].rename(
        columns={"prev_close": "prevclose", "quantity": "volume", "turnover_inr": "turnover"})
    new["date"] = pd.to_datetime(new["date"])
    raw["date"], ch = pd.to_datetime(raw["date"]), symbol_changes()
    raw["key"] = latest_symbol(raw["symbol"], raw["date"], ch)
    # one name a company: its latest, whatever it was called when the ISIN was issued
    last = raw.sort_values("date").groupby(raw["isin"].str[:9])["key"].last()
    raw["key"] = raw["isin"].str[:9].map(last)
    new["key"] = latest_symbol(new["symbol"], new["date"], ch)
    raw = pd.concat([raw, new[(new["date"] >= "2020-01-01") & new["key"].isin(set(raw["key"]))]], ignore_index=True)
    raw = raw.sort_values("turnover", ascending=False).drop_duplicates(["date", "key"])
    _save("nse_sme", _wide(raw, ("series", {"SM", "ST"}), {"ST", "BE", "BZ"}), _facts(raw, "symbol"))


def build_bse() -> None:
    """bse_sme: every company that traded on the BSE SME platform, with its later prices on the BSE main board.
    bse_only: main-board stocks that traded WIDE_FLOOR a day at some time, `on_nse` True on days NSE quoted them too."""
    from bagger_data import CACHE, is_fund
    raw = _days("bse")
    raw["code"] = raw["code"].astype(int).astype(str)
    isin = raw[raw["isin"] != ""].sort_values("date").groupby("code")["isin"].last()
    raw["isin"] = raw["code"].map(isin).fillna("")
    raw = raw[(raw["isin"] == "") | raw["isin"].str.match(r"^INE.{4}01")]              # shares only: no funds, bonds, warrants
    raw = raw.sort_values("turnover", ascending=False).drop_duplicates(["date", "code"]).assign(key=lambda d: d["code"])
    sme = set(raw.loc[raw["group"].isin(BSE_SME), "code"])
    S = raw[raw["code"].isin(sme)]
    _save("bse_sme", _wide(S, ("group", BSE_SME), {"MT", "TS", "T", "XT", "Z", "ZP"}), _facts(S, "symbol").join(isin.rename("isin")))
    main = raw[~raw["code"].isin(sme)]
    busy = main.pivot(index="date", columns="code", values="turnover").sort_index().rolling(60, min_periods=20).median().max()
    main = main[main["code"].isin(busy[busy >= WIDE_FLOOR].index)]
    nse = pd.read_parquet(CACHE / "close.parquet").notna()
    w = _wide(main)
    days, cols = w["close"].index, w["close"].columns
    code = pd.Series(cols, index=cols).str.split("#").str[0]
    known = nse.reindex(days.union(nse.index)).fillna(False).rolling(20, min_periods=1).max().reindex(days) > 0
    keys = code.map(isin).str[:9]
    on = known.reindex(columns=keys.fillna("-").to_numpy()).fillna(False)
    on.columns = cols
    w["on_nse"] = on.astype(float)
    f = _facts(main, "symbol").join(isin.rename("isin"))
    f["fund"] = [is_fund(s) for s in f["name"]]
    _save("bse_only", w, f)


def build_old_ipos() -> None:
    """First-year prices of the NSE main-board listings of 2001-15. NSE's first previous close is the issue price; a stock
    that merely moved to NSE rarely has a whole-rupee one and Rs 1 crore of trading on its first day."""
    from bull_start_old import panel
    p = panel().sort_values(["key", "date"])
    lf = np.log(p["factor"]).groupby(p["key"])
    p["raw"] = p["close"] / np.exp(lf.transform("sum") - lf.cumsum())                  # the price quoted that day
    f = p.groupby("key").head(1)
    f = f[(f["date"] >= "2001-01-01") & (f["date"] < "2016-01-01")]
    f = f[f["prevclose"].gt(0) & (f["prevclose"] == f["prevclose"].round(0)) & (f["turnover"] >= 1e7)]
    p = p[p["key"].isin(f["key"])]
    p = p[p.groupby("key").cumcount() < 320]
    STATE.mkdir(parents=True, exist_ok=True)
    p.to_parquet(STATE / "old_ipos.parquet", index=False)


if __name__ == "__main__":
    for w in sys.argv[1:]:
        t = time.time()
        job = {"build-nse": build_nse_sme, "build-bse": build_bse, "build-ipos": build_old_ipos}.get(w)
        print(w, job() if job else download(w), f"{time.time() - t:.0f}s")
