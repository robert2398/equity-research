"""No test may read or write the real file of signals above Rs 200."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def isolate_above_market(tmp_path, monkeypatch):
    import signal_ledger as sl
    monkeypatch.setattr(sl, "ABOVE_MARKET", tmp_path / "above.json")
