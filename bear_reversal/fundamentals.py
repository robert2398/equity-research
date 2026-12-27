"""The Fundamentals tab of the stock chart, and the daily fetch behind it.

Which numbers, and why these: fund_lab.py put 29 financial traits to past breakouts and past scan
signals, comparing stocks of the same year. Two short lists came out.

  ROOM TO GROW   raised the chance of a 3x or 5x
      cheap against sales      price / sales 1 or less
      cheap against profit     price / earnings 15 or less, or price / book 1.5 or less
      small company            market cap under Rs 1,000 cr
      not crowded yet          big funds hold under 2%, or the promoters raised their stake
  SAFETY         did not raise it, but cut the chance of a 30% fall
      making a profit, cash coming in, debt no more than net worth, ROCE 10% or more

High ROCE, fat margins, fast profit growth and the latest quarter's growth did not raise the chance of a
big winner, so they are shown but not counted. Information only: no scan reads these scores.

The daily fetch: run() refreshes the screener.in page of every stock on a scan list and every stock you
hold or are researching, when screener_fund.due() says so. run_daily.py calls it.

    python bear_reversal/fundamentals.py            # fetch what is due now
    python bear_reversal/fundamentals.py SYMBOL     # print one stock's two lists
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

UI = HERE / "ui_data"
PS_MAX, PE_MAX, PB_MAX, SMALL_CR, FUNDS_MAX, PROM_UP = 1.0, 15.0, 1.5, 1000.0, 2.0, 0.1
CASH_MIN = 0.08                       # last year's cash from the business, as a share of the market cap
DEBT_MAX, ROCE_MIN = 1.0, 10.0
MINE = ("BOUGHT", "RESEARCHING", "WAIT")


# --------------------------------------------------------------------------- the two lists
def _n(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return np.nan
    return v if np.isfinite(v) else np.nan


def _any(*tests):
    """True when one holds, None when none holds but one is unknown."""
    return True if any(t is True for t in tests) else None if any(t is None for t in tests) else False


def _is(v, ok):
    return None if not np.isfinite(v) else bool(ok(v))


def checks(f: dict) -> dict:
    """{"room": [...], "safety": [...]} from plain facts: ps, pe, pb, mcap_cr, funds, prom_chg, np, cfo, de,
    roce, lender. Each check is {key, ok}; ok is None when the number is unknown or has no meaning."""
    g = {k: _n(f.get(k)) for k in ("ps", "pe", "pb", "mcap_cr", "funds", "prom_chg", "np", "cfo", "de", "roce")}
    lender = bool(f.get("lender"))
    loss = np.isfinite(g["np"]) and g["np"] <= 0
    pe = False if loss else _is(g["pe"], lambda v: 0 < v <= PE_MAX)
    cash = False if lender else _is(g["cfo"] / g["mcap_cr"] if g["mcap_cr"] > 0 else np.nan, lambda v: v >= CASH_MIN)
    room = {"sales": None if lender else _is(g["ps"], lambda v: v <= PS_MAX),
            "profit": _any(pe, _is(g["pb"], lambda v: 0 < v <= PB_MAX), cash),
            "small": _is(g["mcap_cr"], lambda v: v < SMALL_CR),
            "early": _any(_is(g["funds"], lambda v: v < FUNDS_MAX), _is(g["prom_chg"], lambda v: v > PROM_UP))}
    safety = {"earning": _is(g["np"], lambda v: v > 0),
              "cash": None if lender else _is(g["cfo"], lambda v: v > 0),
              "debt": None if lender else _is(g["de"], lambda v: 0 <= v <= DEBT_MAX),
              "return": _is(g["roce"], lambda v: v >= ROCE_MIN)}
    return {"room": [{"key": k, "ok": v} for k, v in room.items()],
            "safety": [{"key": k, "ok": v} for k, v in safety.items()]}


def verdict(c: dict) -> str:
    """One plain sentence from the two lists. Unknown checks are left out of the share."""
    def share(k):
        known = [x["ok"] for x in c[k] if x["ok"] is not None]
        return sum(known) / len(known) if known else 0.0
    room, safe = share("room"), share("safety") >= .75
    if room >= .5:
        size = "Good" if room >= .75 else "Some"
        return f"{size} room to grow, on a sound base" if safe else f"{size} room to grow, but on a weak base"
    return "A sound company, with little room left at this price" if safe else "Little room to grow, on a weak base"


def _table(rows: list[dict] | None) -> pd.DataFrame:
    d = pd.DataFrame(rows or [])
    if d.empty:
        return d
    d["period_end"] = pd.to_datetime(d["period_end"])
    return d.set_index("period_end").apply(pd.to_numeric, errors="coerce").sort_index()


def _col(d: pd.DataFrame, k: str) -> pd.Series:
    return d[k].dropna() if k in d else pd.Series(dtype=float)


def _last(d: pd.DataFrame, k: str) -> float:
    s = _col(d, k)
    return float(s.iloc[-1]) if len(s) else np.nan


def _year_ago(s: pd.Series) -> float:
    """The value one year before the last one (nan when that period is not on the page)."""
    if not len(s):
        return np.nan
    return _n(s.get(s.index[-1] - pd.DateOffset(years=1) + pd.offsets.MonthEnd(0)))


def last_12_months(q: pd.DataFrame, y: pd.DataFrame, k: str) -> tuple[float, str]:
    """Sum of the last four quarters (two half-years for most SMEs), else the last full year."""
    s = _col(q, k)
    if len(s) >= 2:
        gap = (s.index[-1] - s.index[-2]).days
        n = 4 if gap < 120 else 2
        if len(s) >= n and (s.index[-1] - s.index[-n]).days < 300:
            return float(s.iloc[-n:].sum()), f"year to {s.index[-1]:%b %Y}"
    s = _col(y, k)
    return (float(s.iloc[-1]), f"year to {s.index[-1]:%b %Y}") if len(s) else (np.nan, "")


def _r(v, nd=2):
    v = _n(v)
    return None if not np.isfinite(v) else round(v, nd)


def _growth(now: float, before: float):
    return _r(now / before - 1, 3) if np.isfinite(now) and np.isfinite(before) and before > 0 else None


def facts(doc: dict, move: float = 1.0) -> dict:
    """The figures behind the checks. `move` = price now / price on the day the page was fetched."""
    q, y, h = _table(doc.get("quarterly")), _table(doc.get("annual")), doc.get("headline") or {}
    sales, period = last_12_months(q, y, "sales")
    profit, _ = last_12_months(q, y, "np")
    mcap = _n(h.get("mcap_cr")) * _n(move)
    worth = _last(y, "eq") + (0 if np.isnan(_last(y, "res")) else _last(y, "res"))
    own = q if len(_col(q, "prom")) or len(_col(q, "fii")) or len(_col(q, "dii")) else y
    shares = own.reindex(columns=["prom", "fii", "dii", "holders"]).dropna(how="all")
    fii, dii = shares["fii"], shares["dii"]
    funds = (fii.fillna(0) + dii.fillna(0)) if len(shares) else pd.Series(dtype=float)
    prom = shares["prom"].dropna()
    debt = _last(y, "borr")
    return {"lender": bool(h.get("lender")), "period": period, "mcap_cr": mcap, "sales": sales, "np": profit,
            "ps": mcap / sales if sales > 0 else np.nan, "pe": mcap / profit if profit > 0 else np.nan,
            "pb": mcap / worth if worth > 0 else np.nan, "worth": worth, "debt": debt,
            "de": debt / worth if worth > 0 else np.nan, "cfo": _last(y, "cfo"),
            "cfo_year": f"{_col(y, 'cfo').index[-1]:%b %Y}" if len(_col(y, "cfo")) else None,
            "roce": _last(y, "roce"), "prom": _n(prom.iloc[-1]) if len(prom) else np.nan,
            "prom_chg": (_n(prom.iloc[-1]) - _year_ago(prom)) if len(prom) else np.nan,
            "funds": _n(funds.iloc[-1]) if len(funds) else np.nan, "funds_ago": _year_ago(funds),
            "holders": _last(shares, "holders"), "holders_ago": _year_ago(shares["holders"].dropna())}


def view(symbol: str, close: pd.Series | None = None) -> dict | None:
    """Everything the tab shows for one stock, from the saved record (no network). `close` = its split-
    adjusted closes: they bring the market cap from the day of the page to the last close."""
    from screener_fund import load_full
    doc = load_full(symbol)
    if doc is None:
        return None
    base = {"symbol": symbol, "fetched": doc["fetched"], "url": doc["url"], "basis": doc.get("basis")}
    if not doc.get("annual"):
        return {**base, "empty": True}
    move, as_of = 1.0, doc["fetched"]
    if close is not None and len(close.dropna()):
        c = close.dropna()
        then = c[c.index <= pd.Timestamp(doc["fetched"])]
        if len(then):
            move, as_of = float(c.iloc[-1] / then.iloc[-1]), str(c.index[-1].date())
    f = facts(doc, move)
    q, y = _table(doc["quarterly"]), _table(doc["annual"])
    qs = q[q["sales"].notna()] if "sales" in q else q.iloc[0:0]
    ago = lambda s, d: _n(s.get(d - pd.DateOffset(years=1) + pd.offsets.MonthEnd(0)))         # noqa: E731
    quarters = [{"period": f"{d:%b %Y}", "sales": _r(r.get("sales"), 1), "np": _r(r.get("np"), 1), "opm": _r(r.get("opm"), 0),
                 "sales_yoy": _growth(_n(r.get("sales")), ago(qs["sales"], d)),
                 "np_ago": _r(ago(_col(qs, "np"), d), 1), "np_yoy": _growth(_n(r.get("np")), ago(_col(qs, "np"), d))}
                for d, r in qs.iterrows()]
    ys = y[y["sales"].notna()] if "sales" in y else y.iloc[0:0]
    years = [{"period": f"{d:%b %Y}", **{k: _r(r.get(k), 1) for k in ("sales", "np", "opm", "roce", "borr", "cfo")}}
             for d, r in ys.iterrows()]
    c = checks(f)
    return {**base, "name": (doc.get("headline") or {}).get("name"), "price_date": as_of,
            "half_yearly": bool(len(qs) > 1 and (qs.index[-1] - qs.index[-2]).days > 120),
            "facts": {k: (_r(v, 2) if isinstance(v, float) else v) for k, v in f.items()}, **c, "verdict": verdict(c),
            "room_n": sum(x["ok"] is True for x in c["room"]), "safety_n": sum(x["ok"] is True for x in c["safety"]),
            "quarters": quarters[-13:], "years": years[-8:], "record": record(), "skip": next_bull_skip(symbol)}


def next_bull_skip(symbol: str) -> list[str] | None:
    """Why Next Bull grades this stock X (never a buy), or None. That verdict outranks both lists: one of its
    vetoes, big funds under 2%, is a plus for breakouts in general but went with worse Next Bull trades."""
    d = _read("next_bull_watch.json")
    for r in [*(d.get("signals") or []), *(d.get("warming") or []), *(d.get("leaders") or [])]:
        if r.get("symbol") == symbol and r.get("grade") == "X":
            return r.get("vetoes") or ["hard veto"]
    return None


def record() -> dict | None:
    """What each score did in the past (fund_lab.py), for the tab's evidence line."""
    p = UI / "fund_lab.json"
    if not p.exists():
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    return {k: d[k] for k in ("room", "safety", "span")}


# --------------------------------------------------------------------------- the daily fetch
def _read(name: str) -> dict:
    p = UI / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def sme_names(momentum: dict | None) -> list[str]:
    """Stocks on the SME buy list, then those close to a breakout, then the momentum list."""
    m = momentum or {}
    buy = m.get("buy") or {}
    return [r["symbol"] for r in (buy.get("signals") or []) + (buy.get("basing") or []) + (m.get("names") or [])]


def ipo_names(ipo: dict | None) -> list[str]:
    """IPOs that gave a buy signal, the freshest first."""
    rows = [r for r in (ipo or {}).get("rows", []) if r.get("signal_date")]
    return [r["symbol"] for r in sorted(rows, key=lambda r: r["signal_date"], reverse=True)]


def scanned() -> list[str]:
    """Every stock on a scan list today plus the ones you hold, wait for or research, the most useful
    first: if a run is cut short the rest is fetched the next day."""
    from signal_ledger import view as ledger
    try:
        rows = ledger()["rows"]
    except Exception as e:
        print(f"  signal ledger not read: {type(e).__name__}: {e}")
        rows = []
    rank = lambda r: (r["status"] not in MINE, not r.get("must_buy"), r["sessions_since_last"])     # noqa: E731
    live = sorted((r for r in rows if r["live"] or r["status"] in MINE), key=rank)
    nb, cand = _read("next_bull_watch.json"), _read("candidates.json")
    names = [r["symbol"] for r in live]
    names += [r["symbol"] for k in ("signals", "leaders", "warming") for r in nb.get(k) or []]
    names += [r["symbol"] for k in ("actionable", "watch", "sme_watch") for r in cand.get(k) or []]
    names += sme_names(cand.get("sme_momentum")) + ipo_names(_read("ipo_watch.json"))
    return list(dict.fromkeys(names))


def run() -> dict:
    from screener_fund import load_full, refresh
    names = scanned()
    got = refresh(names)
    have = [d for d in (load_full(s) for s in names) if d and d.get("annual")]
    return {"scanned": len(names), "fetched": len(got), "with_data": len(have)}


if __name__ == "__main__":
    if len(sys.argv) > 1:
        for s in sys.argv[1:]:
            v = view(s.upper())
            print(s.upper(), "not on file" if v is None else "no results on its page" if v.get("empty") else
                  {k: v[k] for k in ("name", "fetched", "facts", "room", "safety")})
    else:
        print(run())
