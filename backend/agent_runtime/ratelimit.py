"""Token-bucket rate limiting for agent frames/events."""
from __future__ import annotations

import time


class TokenBucket:
    def __init__(self, rate_per_sec: float = 100.0, burst: float = 200.0, clock=time.monotonic) -> None:
        self.rate = max(0.1, float(rate_per_sec))
        self.burst = max(1.0, float(burst))
        self._tokens = self.burst
        self._last = clock()
        self._clock = clock

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._last)
        self._tokens = min(self.burst, self._tokens + elapsed * self.rate)
        self._last = now

    def allow(self, cost: float = 1.0) -> bool:
        self._refill()
        if self._tokens >= cost:
            self._tokens -= cost
            return True
        return False

    @property
    def tokens(self) -> float:
        self._refill()
        return self._tokens
