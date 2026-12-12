"""Circuit breaker for provider calls (STT/LLM/TTS).

States: CLOSED -> OPEN after ``failure_threshold`` consecutive failures ->
HALF_OPEN after ``reset_timeout_s`` (one probe allowed) -> CLOSED on success
or OPEN again on failure. Time is injectable, so tests are deterministic.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class CircuitSnapshot:
    name: str
    state: CircuitState
    failures: int
    opened_at: float | None
    rejected: int


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 3,
        reset_timeout_s: float = 30.0,
        clock=time.monotonic,
    ) -> None:
        self.name = name
        self.failure_threshold = max(1, int(failure_threshold))
        self.reset_timeout_s = float(reset_timeout_s)
        self._clock = clock
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at: float | None = None
        self._rejected = 0

    @property
    def state(self) -> CircuitState:
        if self._state is CircuitState.OPEN and self._opened_at is not None:
            if self._clock() - self._opened_at >= self.reset_timeout_s:
                self._state = CircuitState.HALF_OPEN
        return self._state

    def allow(self) -> bool:
        state = self.state
        if state is CircuitState.CLOSED:
            return True
        if state is CircuitState.HALF_OPEN:
            return True  # single probe; callers record the outcome
        self._rejected += 1
        return False

    def record_success(self) -> None:
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        was_open = self._state is CircuitState.OPEN
        self._failures += 1
        if self._state is CircuitState.HALF_OPEN or self._failures >= self.failure_threshold:
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
            if not was_open:
                try:
                    from agent_runtime.telemetry import METRICS

                    METRICS.inc("circuit_opened", name=self.name)
                except Exception:
                    pass

    def snapshot(self) -> CircuitSnapshot:
        return CircuitSnapshot(
            name=self.name,
            state=self.state,
            failures=self._failures,
            opened_at=self._opened_at,
            rejected=self._rejected,
        )
