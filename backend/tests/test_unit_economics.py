"""Unit-economics math for the ₹3.5-5 per 10-minute target."""
import importlib.util
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "backend" / "scripts" / "unit_economics.py"


def _load():
    spec = importlib.util.spec_from_file_location("unit_economics", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_all_in_cost_falls_with_volume():
    mod = _load()
    assert mod.all_in_per_session(4500, 2000, 2.0) == 4.25
    assert mod.all_in_per_session(4500, 500, 2.0) == 11.0
    assert mod.all_in_per_session(4500, 10000, 2.0) == 2.45
    assert mod.all_in_per_session(4500, 0, 2.0) is None


def test_target_window_is_reachable_at_moderate_volume():
    mod = _load()
    assert 3.5 <= mod.all_in_per_session(4500, 2000, 2.0) <= 5.0
    assert mod.all_in_per_session(4500, 1000, 2.0) > 5.0


def test_break_even():
    mod = _load()
    assert mod.break_even_sessions(4500, 5.0, 2.0) == 1500
    assert mod.break_even_sessions(4500, 2.0, 2.0) is None
