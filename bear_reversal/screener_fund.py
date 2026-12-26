"""Annual and quarterly fundamentals for any NSE company from its public screener.in page, point-in-time.

Why: the bagger fundamentals study (bagger_fundamentals.py) only had the 50 winners. To test
whether fundamentals separate winners from LOSERS among Next Bull signals, every signalled
company needs the same fields. Screener's company pages carry ~12 years of annual P&L,
balance sheet, cash flow, ratios and yearly shareholding (robots.txt allows /company/ pages).

Fetching: one page per company (consolidated; the standalone page when the consolidated one
has no sales), ~3 s apart. Two caches, both permanent (local, under the gitignored state/):
  state/screener/<SYM>_c|s.html     the raw pages, so a parser fix never needs a re-download
  state/fundamentals/<SYM>.json     the parsed annual and quarterly tables, headline figures,
                                    basis, URL and fetch date: the store every study reads
Parsing uses the standard library only.

Daily refresh: run_daily.py calls refresh() for the stocks on a scan list and nothing else. A page
is fetched when the company is not on file or a newer quarter should be out (due()); a failed
download keeps the old page and data.

Point-in-time: a fiscal year counts as known KNOWN_LAG days after its period end (results
are due within 60 days of a March year-end; 75 gives slack), so a signal is judged only on
annual reports public by then.

Limits: a company delisted or merged long ago may have no page (counted, by outcome, in
fund_lab.py so the bias is visible); banks/NBFCs use 'Revenue' / 'Financing Profit' rows.

    python bear_reversal/screener_fund.py SYMBOL [SYMBOL ...]    # fetch + print a summary
    python bear_reversal/screener_fund.py --universe             # fill the store for every live stock
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
CACHE = HERE / "state" / "screener"
URL = "https://www.screener.in/company/{sym}/{basis}"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept": "text/html,application/xhtml+xml"}
PAUSE = 3.0
KNOWN_LAG = 75
SECTIONS = ("profit-loss", "balance-sheet", "cash-flow", "ratios", "quarters")
QUARTERLY = ("quarters", "shareholding_q")       # these feed quarterly(), the rest annual()
REFRESH_DAYS = 120                               # refetch a page this old whatever it holds
RETRY_DAYS = 14                                  # days between two tries for a newer quarter
RESULTS_AFTER = 15                               # days after a quarter ends before results are looked for
# row label (lower-case, without the '+' expander) -> field; first match wins
ROWS = {
    "sales": ("sales", "revenue"),
    "op": ("operating profit", "financing profit"),
    "opm": ("opm %", "financing margin %"),
    "np": ("net profit",),
    "eps": ("eps in rs",),
    "eq": ("equity capital",),
    "res": ("reserves",),
    "borr": ("borrowings", "borrowing"),
    "ta": ("total assets",),
    "cfo": ("cash from operating activity",),
    "roce": ("roce %", "roe %"),
    "wc_days": ("working capital days",),
    "prom": ("promoters",),
    "fii": ("fiis",),
    "dii": ("diis",),
    "holders": ("no. of shareholders",),
}


# --------------------------------------------------------------------------- parsing
class _Tables(HTMLParser):
    """Collects every <table> as rows of cell text, remembering the enclosing section id and
    whether it sits in the yearly shareholding tab."""

    def __init__(self):
        super().__init__()
        self.section, self.tab = None, None
        self.tables: list[dict] = []
        self._cur = None
        self._row = None
        self._cell = None
        self._keys: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "section" and a.get("id"):
            self.section = a["id"]
        if tag == "div" and a.get("id") in ("quarterly-shp", "yearly-shp"):
            self.tab = a["id"]
        if tag == "table":
            self._cur = {"section": self.section, "tab": self.tab, "rows": [], "keys": []}
        elif self._cur is not None and tag == "tr":
            self._row = []
        elif self._cur is not None and tag in ("td", "th"):
            self._cell = []
            if tag == "th" and a.get("data-date-key"):
                self._cur["keys"].append(a["data-date-key"])

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._cur is not None:
            self._cur["rows"].append(self._row)
            self._row = None
        elif tag == "table" and self._cur is not None:
            self.tables.append(self._cur)
            self._cur = None
        elif tag == "section":
            self.section, self.tab = None, None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _num(s: str):
    s = s.replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return np.nan


def parse(html: str) -> dict[str, pd.DataFrame]:
    """{section: DataFrame(index=row label, columns=period end dates)} for the annual tables
    and the yearly shareholding table ('shareholding')."""
    p = _Tables()
    p.feed(html)
    out = {}
    for t in p.tables:
        sec = t["section"]
        if sec == "shareholding":
            name = "shareholding" if t["tab"] == "yearly-shp" else "shareholding_q"
        elif sec in SECTIONS:
            name = sec
        else:
            continue
        if name in out or not t["rows"]:
            continue
        head = t["rows"][0]
        cols = head[1:]
        dates = []
        for c in cols:                                   # "Mar 2021" -> period end
            try:
                dates.append(pd.Timestamp(pd.to_datetime(c, format="%b %Y")) + pd.offsets.MonthEnd(0))
            except (ValueError, TypeError):
                dates.append(None)                      # TTM and similar
        rows = {}
        for r in t["rows"][1:]:
            if len(r) < 2:
                continue
            label = r[0].replace("+", "").replace("\xa0", " ").strip().lower()
            rows[label] = [_num(x) for x in r[1:len(dates) + 1]]
        keep = [k for k, d in enumerate(dates) if d is not None]
        df = pd.DataFrame({lab: [v[k] if k < len(v) else np.nan for k in keep] for lab, v in rows.items()},
                          index=[dates[k] for k in keep]).T
        out[name] = df
    return out


def annual(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """One row per fiscal period end with the ROWS fields (NaN where a page lacks the row)."""
    return _rows_by_period({k: v for k, v in tables.items() if k not in QUARTERLY})


def quarterly(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The same for quarterly results and quarterly shareholding (half-years for most SMEs)."""
    return _rows_by_period({k: v for k, v in tables.items() if k in QUARTERLY})


_TOP = re.compile(r'class="name">\s*([^<]+?)\s*</span>.*?class="number">\s*([^<]*?)\s*</span>', re.S)
_NAME = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S)


def headline(html: str, tables: dict[str, pd.DataFrame]) -> dict:
    """Company name, market cap and price on the day the page was fetched, and whether it is a lender
    (banks and finance companies: sales, debt and cash flow mean something else there)."""
    i = html.find('id="top-ratios"')
    top = {k.lower(): _num(v) for k, v in _TOP.findall(html[i:html.find("</ul>", i)])} if i >= 0 else {}
    name = _NAME.search(html)
    pl = tables.get("profit-loss")
    val = lambda k: None if not np.isfinite(top.get(k, np.nan)) else top[k]          # noqa: E731
    return {"name": unescape(" ".join(re.sub(r"<[^>]+>", " ", name.group(1)).split())) if name else None,
            "mcap_cr": val("market cap"), "price": val("current price"),
            "lender": bool(pl is not None and "financing profit" in pl.index)}


def _rows_by_period(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    frames = []
    for name, df in tables.items():
        f = {}
        for field, labels in ROWS.items():
            for lab in labels:
                if lab in df.index:
                    f[field] = df.loc[lab]
                    break
        if f:
            frames.append(pd.DataFrame(f))
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, axis=1, sort=True)
    out = out.T.groupby(level=0).first().T             # a field found in two tables: first wins
    out.index.name = "period_end"
    return out.sort_index()


# --------------------------------------------------------------------------- fetching
def _path(sym: str, basis: str) -> Path:
    return CACHE / f"{re.sub(r'[^A-Za-z0-9&_-]', '_', sym)}_{'c' if basis else 's'}.html"


class FetchError(RuntimeError):
    """The page could not be read this time (it may well exist)."""


class SlowDown(FetchError):
    """Screener asked us to stop for now."""


def _get(client, sym: str, basis: str, fresh: bool = False) -> str | None:
    """Page text, from the cache unless `fresh`; None for a page that does not exist (cached as an
    empty file). A saved page is only replaced by a page that arrived."""
    p = _path(sym, basis)
    if p.exists() and not fresh:
        txt = p.read_text(encoding="utf-8")
        return txt or None
    for attempt in range(3):
        try:
            r = client.get(URL.format(sym=sym, basis=basis))
        except Exception:
            time.sleep(PAUSE * (attempt + 2))
            continue
        time.sleep(PAUSE)
        if r.status_code == 200:
            p.write_text(r.text, encoding="utf-8")
            return r.text
        if r.status_code == 404:
            p.write_text("", encoding="utf-8")
            return None
        if r.status_code == 429:                        # slow down: one retry, then stop for today
            if attempt:
                raise SlowDown("screener.in asked us to slow down")
            time.sleep(60)
            continue
        raise FetchError(f"HTTP {r.status_code}")
    raise FetchError("no answer from screener.in")


# --------------------------------------------------------------------------- permanent store
# One JSON per company: the parsed annual table + where/when it came from. Reused by every
# study and the daily screens without touching the network; refreshed only when older than
# the caller's max age (new annual results). A company with no usable page is stored too
# (empty 'annual'), so it is not fetched again until it is stale.
STORE = HERE / "state" / "fundamentals"


def _store_path(sym: str) -> Path:
    return STORE / f"{re.sub(r'[^A-Za-z0-9&_-]', '_', sym)}.json"


def _records(a: pd.DataFrame | None) -> list[dict]:
    if a is None or a.empty:
        return []
    return [{"period_end": str(pd.Timestamp(d).date()),
             **{k: (None if pd.isna(v) else float(v)) for k, v in r.items()}}
            for d, r in a.drop(columns=["symbol", "basis"], errors="ignore").iterrows()]


def save_json(sym: str, a: pd.DataFrame, basis: str | None, fetched: str,
              q: pd.DataFrame | None = None, head: dict | None = None) -> None:
    STORE.mkdir(parents=True, exist_ok=True)
    doc = {"symbol": sym, "basis": basis, "fetched": fetched, "source": "screener.in",
           "url": URL.format(sym=sym, basis="consolidated/" if basis == "C" else ""),
           "known_lag_days": KNOWN_LAG, "annual": _records(a), "quarterly": _records(q),
           "headline": head or {}}
    _write_doc(sym, doc)


def _write_doc(sym: str, doc: dict) -> None:
    tmp = _store_path(sym).with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    tmp.replace(_store_path(sym))


def load_json(sym: str) -> dict | None:
    p = _store_path(sym)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def load_full(sym: str) -> dict | None:
    """load_json, with the quarterly and headline parts read from the saved page when the record is from
    before they were kept. No network."""
    doc = load_json(sym)
    if doc is None or "quarterly" in doc:
        return doc
    p = _path(sym, "" if doc.get("basis") == "S" else "consolidated/")
    html = p.read_text(encoding="utf-8") if doc.get("basis") and p.exists() else ""
    t = parse(html) if html else {}
    doc.update(quarterly=_records(quarterly(t)) if t else [], headline=headline(html, t) if t else {})
    _write_doc(sym, doc)
    return doc


def due(doc: dict | None, today: date | None = None) -> bool:
    """Should this company's page be fetched again? Yes when it is not on file, is REFRESH_DAYS old, or a
    newer quarter should be out by now and the last try was RETRY_DAYS ago. Most SMEs report only for
    March and September, so nothing newer is looked for in between."""
    today = today or date.today()
    if doc is None:
        return True
    age = (today - date.fromisoformat(doc["fetched"])).days
    if age < RETRY_DAYS or age > REFRESH_DAYS:
        return age > REFRESH_DAYS
    have = [pd.Timestamp(r["period_end"]) for r in doc.get("quarterly") or [] if r.get("sales") is not None]
    if not have:
        return True
    half_yearly = len(have) > 1 and {d.month for d in have} <= {3, 9}
    ends = pd.date_range(end=pd.Timestamp(today) - pd.Timedelta(days=RESULTS_AFTER), periods=4, freq="QE-DEC")
    want = [e for e in ends if e.month in (3, 9) or not half_yearly][-1]
    return max(have) < want


def _frame(doc: dict) -> pd.DataFrame:
    if not doc or not doc.get("annual"):
        return pd.DataFrame()
    a = pd.DataFrame(doc["annual"])
    a["period_end"] = pd.to_datetime(a["period_end"])
    num = a.columns.drop("period_end")                 # an all-null field loads as None, not NaN
    a[num] = a[num].apply(pd.to_numeric, errors="coerce").astype(float)
    return a.set_index("period_end").assign(symbol=doc["symbol"], basis=doc["basis"])


def load_store(symbols=None) -> pd.DataFrame:
    """Long table (period_end, symbol, basis, fields) from the JSON store."""
    paths = ([_store_path(s) for s in symbols] if symbols is not None else sorted(STORE.glob("*.json")))
    parts = [_frame(json.loads(p.read_text(encoding="utf-8"))).reset_index()
             for p in paths if p.exists()]
    parts = [p for p in parts if len(p)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


OWNERS = ("prom", "fii", "dii", "holders")


def load_owners(symbols) -> dict[str, pd.DataFrame]:
    """{symbol: shareholding by period end}, the yearly and the quarterly table joined. The yearly one keeps
    only the newest quarter beside its March columns, so alone it has no reading a year before that quarter.
    `funds` = FIIs + DIIs. A table leaves out a row that is nil throughout, so a blank in the three years of
    quarters is nil when the row has a figure elsewhere. A row never seen stays unknown, and so does the sum."""
    out = {}
    for s in symbols:
        doc = load_full(s)
        rows = [r for part in ("annual", "quarterly") for r in (doc or {}).get(part) or []
                if any(r.get(k) is not None for k in OWNERS)]
        if rows:
            f = pd.DataFrame(rows).reindex(columns=["period_end", *OWNERS])
            f["period_end"] = pd.to_datetime(f["period_end"])
            f = f.astype({k: float for k in OWNERS}).groupby("period_end").first().sort_index()
            fii, dii = (f[k].fillna(0) if f[k].notna().any() else f[k] for k in ("fii", "dii"))
            out[s] = f.assign(funds=fii + dii)
    return out


def one_year(s: pd.Series, slack: int = 46) -> tuple[float, float]:
    """(newest reading of `s`, the one a year before it), `s` by period end. "A year before" is the nearest
    reading within half a quarter of that day. A newest reading without one (the quarterly table goes back
    only three years) gives way to an older one, at most a year old. (nan, nan) when no two are a year apart."""
    for k in range(len(s) - 1, 0, -1):
        if (s.index[-1] - s.index[k]).days > 366:
            break
        gap = abs(s.index[:k] - (s.index[k] - pd.DateOffset(years=1)))
        j = int(gap.argmin())
        if gap[j].days <= slack:
            return float(s.iloc[k]), float(s.iloc[j])
    return np.nan, np.nan


def _parse_pages(pages: list[tuple[str, str | None]]) -> tuple[pd.DataFrame, str | None, dict]:
    """(annual table, "C" or "S", {q, head} for save_json) of the first page with two years of sales on it,
    else of the first with two quarters: a company split off or listed lately has no full years yet."""
    young = None
    for basis, html in pages:
        if not html:
            continue
        t = parse(html)
        a = annual(t)
        if not a.empty and "sales" in a and a["sales"].notna().sum() >= 2 and a["sales"].abs().sum() > 0:
            return a, ("C" if basis else "S"), {"q": quarterly(t), "head": headline(html, t)}
        q = quarterly(t)
        if young is None and not a.empty and "sales" in q and q["sales"].notna().sum() >= 2 and q["sales"].abs().sum() > 0:
            young = a, ("C" if basis else "S"), {"q": q, "head": headline(html, t)}
    return young or (pd.DataFrame(), None, {})


def _full_years(a: pd.DataFrame) -> bool:
    return "sales" in a and a["sales"].notna().sum() >= 2


def _client():
    import httpx
    return httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True)


def fetch(sym: str, client=None, max_age_days: int | None = None, force: bool = False) -> pd.DataFrame:
    """Annual fundamentals for one NSE symbol (consolidated, else standalone). Served from the
    JSON store when it is younger than max_age_days (None = any age); else, or with `force`, fetched,
    parsed and stored. Raises FetchError, leaving the store as it was, when the page does not arrive."""
    doc = load_json(sym)
    if doc is not None and not force and (max_age_days is None or
                                          (date.today() - date.fromisoformat(doc["fetched"])).days <= max_age_days):
        return _frame(doc)
    CACHE.mkdir(parents=True, exist_ok=True)
    order = ("", "consolidated/") if doc and doc.get("basis") == "S" else ("consolidated/", "")   # known page first
    own = client is None
    client = client or _client()
    try:
        pages = []
        for basis in order:                              # the second page only when the first lacks full years
            pages.append((basis, _get(client, sym, basis, fresh=doc is not None)))
            a, b, more = _parse_pages(pages)
            if _full_years(a):
                break
        if b is None and doc and doc.get("annual"):
            raise FetchError("the page came back without results")
        save_json(sym, a, b, date.today().isoformat(), **more)
        return a.assign(symbol=sym, basis=b) if b else pd.DataFrame()
    finally:
        if own:
            client.close()


def refresh(symbols, client=None, label: str = "fundamentals") -> list[str]:
    """Fetch the pages that are due() among `symbols`, in the order given, and return the symbols
    fetched. Never raises: a page that fails keeps its old data, and three failures in a row or a request
    to slow down end the run, so the rest is picked up next time."""
    todo = [s for s in dict.fromkeys(str(x) for x in symbols) if due(load_full(s))]
    if not todo:
        return []
    print(f"{label}: {len(todo)} pages to fetch from screener.in, about "
          f"{max(1, round(len(todo) * (PAUSE + 1.5) / 60))} min", flush=True)
    done, failed, row = [], [], 0
    own = client is None
    try:
        client = client or _client()
        for k, s in enumerate(todo, 1):
            try:
                fetch(s, client, force=True)
                done.append(s)
                row = 0
            except Exception as e:                       # one page never blocks the daily run
                failed.append(s)
                row += 1
                print(f"  {s}: {type(e).__name__}: {e}", flush=True)
                if row >= 3 or isinstance(e, SlowDown):
                    print(f"  stopped; {len(todo) - len(done)} left for the next run", flush=True)
                    break
            if k % 25 == 0:
                print(f"  {k}/{len(todo)}", flush=True)
    except Exception as e:
        print(f"{label} refresh skipped: {type(e).__name__}: {e}", flush=True)
    finally:
        if own and client is not None:
            client.close()
    return done


def rebuild_store_from_cache() -> int:
    """Fill the JSON store from already-downloaded pages (no network)."""
    n = 0
    syms = {p.stem.rsplit("_", 1)[0] for p in CACHE.glob("*.html")}
    for sym in sorted(syms):
        pages = []
        for basis in ("consolidated/", ""):
            p = _path(sym, basis)
            if p.exists():
                pages.append((basis, p.read_text(encoding="utf-8") or None))
        if not pages:
            continue
        a, b, more = _parse_pages(pages)
        when = date.fromtimestamp(max(_path(sym, bb).stat().st_mtime for bb, _ in pages
                                      if _path(sym, bb).exists())).isoformat()
        save_json(sym, a, b, when, **more)
        n += 1
    return n


def fetch_many(symbols, out: Path | None = None, log_every: int = 25,
               max_age_days: int | None = None) -> pd.DataFrame:
    """Fetch a list of symbols (resumable: stored ones are skipped) into one long table."""
    CACHE.mkdir(parents=True, exist_ok=True)
    parts, missing = [], []
    with _client() as c:
        for k, s in enumerate(symbols, 1):
            try:
                a = fetch(s, c, max_age_days)
            except SlowDown:
                raise
            except FetchError as e:                    # not stored, so the next run tries it again
                print(f"  {s}: {e}", flush=True)
                a = pd.DataFrame()
            if a.empty:
                missing.append(s)
            else:
                parts.append(a.reset_index())
            if k % log_every == 0:
                print(f"  {k}/{len(symbols)} fetched · {len(missing)} without data", flush=True)
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(out, index=False)
        (out.with_suffix(".missing.json")).write_text(json.dumps(missing))
    return df


def known_at(df: pd.DataFrame, when: pd.Timestamp) -> pd.DataFrame:
    """Rows of one company's annual table public by `when` (period end + KNOWN_LAG days)."""
    return df[df["period_end"] + pd.Timedelta(days=KNOWN_LAG) <= when]


def universe_symbols() -> list[str]:
    """Every NSE stock that traded in the last 30 sessions: main board (no ETFs/funds) + SME."""
    for p in (str(HERE), str(HERE.parent)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from bagger_data import is_fund, load
    from sme_data import load as load_sme
    w = load()
    live = w["close"].iloc[-30:].notna().any()
    main = w["symbol"][live]
    main = main[~main.map(is_fund).fillna(False).astype(bool)]
    S = load_sme()
    sme = S["close"].columns[S["close"].iloc[-30:].notna().any()]
    return sorted(set(main.astype(str)) | set(sme))


def fetch_universe(max_age_days: int | None = None) -> pd.DataFrame:
    """Fill the store for the whole live universe; resumable (stored companies are skipped)."""
    syms = universe_symbols()
    print(f"{len(syms)} symbols in the live universe", flush=True)
    return fetch_many(syms, log_every=100, max_age_days=max_age_days)


if __name__ == "__main__":
    if "--universe" in sys.argv:
        df = fetch_universe()
        print("done:", df["symbol"].nunique() if len(df) else 0, "companies with data", flush=True)
        sys.exit(0)
    for s in sys.argv[1:]:
        a = fetch(s)
        print(s, "no data" if a.empty else f"{len(a)} years ({a['basis'].iloc[0]})")
        if not a.empty:
            print(a.drop(columns=["symbol", "basis"]).tail(4).round(1).to_string())
