"""Checkpoint cadence for the realtime agent session.

The durable checkpoint (last client seq, state, turn index) is recovery
metadata, not per-frame state. Writing it on every 20 ms audio frame blocks the
event loop with a synchronous Mongo round trip. Write it on turn-state change,
on an explicit force, or every ``every_n_frames`` frames instead.
"""
from __future__ import annotations


class CheckpointPolicy:
    def __init__(self, every_n_frames: int = 25) -> None:
        self.every_n_frames = max(1, int(every_n_frames))
        self._frames = 0
        self._last_state: str | None = None

    def should_checkpoint(self, state: str, *, force: bool = False) -> bool:
        """Return True when this frame should persist a checkpoint."""
        self._frames += 1
        state_changed = self._last_state != state
        if force or state_changed or self._frames >= self.every_n_frames:
            self._frames = 0
            self._last_state = state
            return True
        return False
