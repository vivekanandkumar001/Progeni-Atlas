"""Single active connection per interview session.

Two tabs on the same interview must not drive one agent object. Default
policy: the second connection is rejected; it may only take over with a
valid resume token (see ``main``).
"""
from __future__ import annotations

import asyncio
import os
import uuid
from typing import Callable

from agent_runtime.event_log import EventLog
from agent_runtime.session import InterviewAgent
from agent_runtime.voice_loop import VoiceLoop


class SessionRegistry:
    def __init__(
        self,
        event_log: EventLog,
        *,
        echo: bool = True,
        reorder_window: int = 64,
        voice_loop_factory: Callable[[str], VoiceLoop] | None = None,
        lease_ttl_seconds: int = 60,
    ) -> None:
        self._event_log = event_log
        self._echo = echo
        self._reorder_window = reorder_window
        self._voice_loop_factory = voice_loop_factory
        self._agents: dict[str, InterviewAgent] = {}
        self._active: dict[str, int] = {}
        self._lock = asyncio.Lock()
        self._owner_id = f"pod-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._lease_ttl_seconds = max(5, int(lease_ttl_seconds))

    @property
    def owner_id(self) -> str:
        return self._owner_id

    @property
    def lease_ttl_seconds(self) -> int:
        return self._lease_ttl_seconds

    async def acquire(self, session_id: str, *, takeover: bool = False) -> InterviewAgent | None:
        """Reserve the session; returns None when another connection owns it."""
        async with self._lock:
            if self._active.get(session_id, 0) > 0 and not takeover:
                return None
            # One pod drives one session: the durable lease is the cross-process guard.
            acquired = await asyncio.to_thread(
                self._event_log.acquire_lease,
                session_id,
                self._owner_id,
                self._lease_ttl_seconds,
            )
            if not acquired:
                return None
            self._active[session_id] = self._active.get(session_id, 0) + 1
            agent = self._agents.get(session_id)
            if agent is None:
                agent = InterviewAgent(
                    session_id,
                    self._event_log,
                    echo=self._echo,
                    reorder_window=self._reorder_window,
                    voice_loop=(
                        self._voice_loop_factory(session_id)
                        if self._voice_loop_factory is not None
                        else None
                    ),
                )
                self._agents[session_id] = agent
            return agent

    async def release(self, session_id: str) -> None:
        async with self._lock:
            remaining = max(0, self._active.get(session_id, 0) - 1)
            if remaining:
                self._active[session_id] = remaining
            else:
                self._active.pop(session_id, None)
                self._agents.pop(session_id, None)
                await asyncio.to_thread(
                    self._event_log.release_lease, session_id, self._owner_id
                )

    def peek(self, session_id: str) -> InterviewAgent | None:
        return self._agents.get(session_id)
