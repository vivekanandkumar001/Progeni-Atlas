"""Session ownership helpers for the realtime agent.

* ``LeaseRenewer`` keeps the cross-pod Mongo lease alive while a connection is
  active (the lease TTL is short; without renewal another pod can take over a
  live interview).
* ``SocketOwnership`` keeps exactly one live WebSocket per session and closes
  the previous one on an authorized takeover.
"""
from __future__ import annotations

import asyncio
from typing import Any


class LeaseRenewer:
    def __init__(
        self,
        event_log,
        session_id: str,
        owner_id: str,
        ttl_seconds: int,
        *,
        interval: float | None = None,
    ) -> None:
        self._event_log = event_log
        self._session_id = session_id
        self._owner_id = owner_id
        self._ttl = max(5, int(ttl_seconds))
        self._interval = float(interval if interval is not None else self._ttl / 3)
        self._task: asyncio.Task | None = None

    @property
    def interval(self) -> float:
        return self._interval

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            renewed = await asyncio.to_thread(
                self._event_log.renew_lease, self._session_id, self._owner_id, self._ttl
            )
            if not renewed:
                return

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


class SocketOwnership:
    """One live WebSocket per session; takeover closes the old one."""

    CLOSE_CODE = 4010

    def __init__(self) -> None:
        self._sockets: dict[str, Any] = {}

    async def register(self, session_id: str, socket: Any, *, takeover: bool = False) -> bool:
        previous = self._sockets.get(session_id)
        if previous is not None and previous is not socket:
            if not takeover:
                return False
            try:
                await previous.close(code=self.CLOSE_CODE, reason="session takeover")
            except Exception:
                pass
        self._sockets[session_id] = socket
        return True

    def unregister(self, session_id: str, socket: Any) -> bool:
        """True when this socket was still the owner (safe to tear down)."""
        if self._sockets.get(session_id) is socket:
            self._sockets.pop(session_id, None)
            return True
        return False

    def peek(self, session_id: str):
        return self._sockets.get(session_id)
