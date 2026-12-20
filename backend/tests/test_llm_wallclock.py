"""Unit tests for the per-attempt wall-clock cap in llm_service.

httpx timeouts are per-operation, so these tests pin the outer total deadline:
a slow attempt is cut, errors and token usage cross the thread boundary, and
the bounded slot pool never leaks.
"""
import os
import sys
import time
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services import llm_service
from app.services.llm_service import _LLMFallbackTrigger, _call_with_wallclock


def test_fast_attempt_returns_value():
    assert _call_with_wallclock(lambda: 42, 1.0) == 42


def test_slow_attempt_is_cut_at_the_cap():
    started = time.time()
    with pytest.raises(_LLMFallbackTrigger):
        _call_with_wallclock(lambda: time.sleep(0.4), 0.05)
    assert time.time() - started < 0.35


def test_attempt_error_is_reraised_in_caller():
    def boom():
        raise ValueError("provider exploded")

    with pytest.raises(ValueError):
        _call_with_wallclock(boom, 1.0)


def test_usage_from_attempt_thread_reaches_caller():
    def fake_provider():
        llm_service._last_usage.set({"input_tokens": 7, "output_tokens": 3})
        return "ok"

    llm_service._last_usage.set({})
    try:
        assert _call_with_wallclock(fake_provider, 1.0) == "ok"
        assert llm_service._consume_usage() == {"input_tokens": 7, "output_tokens": 3}
    finally:
        llm_service._last_usage.set({})


def test_attempt_slots_are_released():
    time.sleep(0.5)  # let any dangling attempt from the timeout test finish
    for _ in range(3):
        _call_with_wallclock(lambda: 1, 1.0)
    acquired = 0
    while llm_service._ATTEMPT_SLOTS.acquire(blocking=False):
        acquired += 1
    for _ in range(acquired):
        llm_service._ATTEMPT_SLOTS.release()
    assert acquired == 8
