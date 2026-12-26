"""The bear-reversal tracker counts trading days, not runs of the daily command."""
import copy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import tracker                                                              # noqa: E402

CFG = {"entry": {"fresh_trigger_sessions": 2, "stale_formation_sessions": 3, "cooldown_sessions": 2}}


def _c(sym, state="WATCH", pivot=100.0, score=70.0):
    return SimpleNamespace(symbol=sym, state=state, sector="X", setups=["H"], pivot=pivot, stop=90.0, score=score,
                           provisional=False, suppress_reason=None)


@pytest.fixture
def run(tmp_path, monkeypatch):
    """run(day, triggered, watched) = one run of the daily command: load, update, save."""
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(tracker, "STATE_FILE", tmp_path / "state.json")

    def go(day, triggered=(), watched=()):
        t = tracker.Tracker()
        _, changes = t.update(day, [_c(s, "TRIGGERED") for s in triggered], [_c(s) for s in watched], 0, CFG)
        t.save()
        return t.data, changes
    return go


def _still(d):
    return {k: v for k, v in copy.deepcopy(d).items() if k != "last_run"}


def test_a_second_run_on_the_same_day_changes_nothing(run):
    run("2026-12-22", ["HIT"], ["LOOK"])
    first, changes = run("2026-12-23", ["NEW"], ["LOOK"])                    # HIT is no longer on the scan
    assert first["formations"]["HIT"]["age_since_trigger"] == 1 and first["formations"]["LOOK"]["sessions_seen"] == 2
    for _ in range(5):                                                       # enough to extend HIT if runs counted
        again, repeated = run("2026-12-23", ["NEW"], ["LOOK"])
        assert _still(again) == _still(first)
        assert repeated == changes and [t["symbol"] for t in repeated] == ["NEW"]      # the report keeps them


def test_the_next_trading_day_still_counts(run):
    run("2026-12-21", ["HIT"], ["LOOK"])
    ages = []
    for day in ("2026-12-22", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-24"):
        d, changes = run(day, [], ["LOOK"])
        ages.append(d["formations"]["HIT"]["age_since_trigger"])
    assert ages == [1, 1, 2, 3, 3] and d["formations"]["LOOK"]["sessions_seen"] == 4
    d, changes = run("2026-12-28", [], ["LOOK"])
    assert d["formations"]["HIT"]["state"] == "EXTENDED" and [t["event"] for t in changes] == ["EXTENDED"]
    assert d["formations"]["HIT"]["cooldown_left"] == 2
    assert run("2026-12-28", [], ["LOOK"])[0]["formations"]["HIT"]["cooldown_left"] == 2           # same day
    assert run("2026-12-29", [], ["LOOK"])[0]["formations"]["HIT"]["cooldown_left"] == 1
    assert "HIT" not in run("2026-12-30", [], ["LOOK"])[0]["formations"]


def test_a_second_run_still_takes_in_what_is_new(run):
    run("2026-12-23", [], ["LOOK"])
    d, changes = run("2026-12-23", ["LOOK"], ["LATE"])
    assert d["formations"]["LOOK"]["state"] == "TRIGGERED" and d["formations"]["LOOK"]["trigger_date"] == "2026-12-23"
    assert d["formations"]["LATE"]["sessions_seen"] == 1 and {t["symbol"] for t in changes} == {"LOOK"}


def test_looking_at_an_older_day_does_not_let_today_count_twice(run):
    run("2026-12-22", ["HIT"], [])
    d, _ = run("2026-12-23")
    old, _ = run("2026-12-01")                                               # run_daily.py --as-of 2026-12-01
    assert _still(old) == _still(d) and old["as_of"] == "2026-12-23"
    assert _still(run("2026-12-23")[0]) == _still(d)
