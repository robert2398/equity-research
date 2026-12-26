"""Weekend sessions: which days are asked for, which files are kept, and how a gap is reported."""
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bhavcopy as bc                           # noqa: E402
import data_health as dh                        # noqa: E402

HEAD = "SYMBOL, SERIES, DATE1, PREV_CLOSE, CLOSE_PRICE\n"


def _file(day):
    return HEAD + f"ABC, EQ, {day}, 10, 11\n"


def _panel(hole=True):
    """60 stocks; the previous close of Mon 9 Nov 2026 is the close of a Sunday that is not on file."""
    days = ["2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10"]
    rows = [(pd.Timestamp(d), f"S{k}", "EQ", 100.0 * (1.02 if hole and d == days[2] else 1.0), 100.0)
            for k in range(60) for d in days]
    return pd.DataFrame(rows, columns=["date", "symbol", "series", "prev_close", "close"])


def test_file_day_reads_the_session_inside_the_file():
    assert bc.file_day(_file("06-Nov-2026")) == date(2026, 11, 6)
    assert bc.file_day("<html>") is None and bc.file_day(HEAD) is None


def test_the_days_before_a_mismatch_are_suspected():
    assert bc.suspected_sessions(_panel()) == [date(2026, 11, 7), date(2026, 11, 8)]
    assert bc.suspected_sessions(_panel(hole=False)) == []


def test_weekends_are_asked_for_when_recent_or_suspected():
    today = date.today()
    got = bc.days_to_ask(today - timedelta(days=60), today, [])
    weekend = [d for d in got if d.weekday() >= 5]
    assert weekend and min(weekend) >= today - timedelta(days=bc.WEEKEND_DAYS)
    assert len([d for d in got if d.weekday() < 5]) >= 42
    old = bc.days_to_ask(date(2026, 1, 5), date(2026, 1, 11), [date(2026, 1, 11)])
    if today > date(2026, 1, 25):
        assert old == [date(2026, 1, d) for d in (5, 6, 7, 8, 9, 11)]


@pytest.fixture
def nse(tmp_path, monkeypatch):
    """The downloader against a pretend archive: {date: text}; anything else is a 404."""
    files = {}

    class Client:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def get(self, url):
            for d, text in files.items():
                if bc._ddmmyyyy(d) in url:
                    return SimpleNamespace(status_code=200, text=text)
            return SimpleNamespace(status_code=404, text="")

    store = SimpleNamespace(settings=SimpleNamespace(raw_dir=tmp_path, processed_dir=tmp_path))
    monkeypatch.setattr(bc, "DataAccess", lambda: SimpleNamespace(store=store))
    monkeypatch.setattr(bc.httpx, "Client", Client)
    monkeypatch.setattr(bc.time, "sleep", lambda s: None)
    monkeypatch.setattr(bc, "WEEKEND_DAYS", 100000)
    (tmp_path / "bhavcopy").mkdir()
    return files, tmp_path / "bhavcopy"


def test_a_weekend_file_is_kept_only_when_it_is_for_that_day(nse):
    files, folder = nse
    files[date(2026, 11, 6)] = _file("06-Nov-2026")
    files[date(2026, 11, 7)] = _file("06-Nov-2026")          # Saturday: NSE repeats Friday's file
    files[date(2026, 11, 8)] = _file("08-Nov-2026")          # Sunday: a real Diwali session
    m = bc.download(date(2026, 11, 6), date(2026, 11, 8))
    assert sorted(f.name for f in folder.glob("*.csv")) == ["2026-11-06.csv", "2026-11-08.csv"]
    assert (m["downloaded"], m["non_trading"], m["errors"]) == (2, 1, [])


@pytest.mark.parametrize("hole", [True, False])
def test_the_health_check_names_the_session_after_a_gap(tmp_path, monkeypatch, hole):
    path = tmp_path / "panel.parquet"
    _panel(hole).to_parquet(path)
    monkeypatch.setattr(dh, "_paths", lambda: (tmp_path, path, tmp_path))
    assert dh.missing_sessions() == ([pd.Timestamp("2026-11-09")] if hole else [])
