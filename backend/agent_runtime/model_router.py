"""Deterministic, eval-gated model routing for the interview agent.

The default is still one model. When ``AGENT_MODEL_POLICY=ab`` a session is
hashed into an A/B arm, and arm B may escalate a turn to a stronger model when
the evidence says the cheap model is likely to struggle (red flags, an active
probe, high difficulty, or the verification second pass).

Routing is a pure decision plus a thin ``RoutingLLM`` adapter, so it is fully
testable without keys and can be killed with one env flip.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import AsyncIterator

from agent_runtime.llm import LLMAdapter

logger = logging.getLogger("progeni_atlas.model_router")


@dataclass(frozen=True)
class RoutingDecision:
    model: str
    arm: str          # "A" = control/static, "B" = routed
    escalated: bool
    reason: str


def bucket(session_id: str, *, salt: str = "model") -> int:
    """Stable 0-99 bucket; the salt keeps this independent of rollout buckets."""
    digest = hashlib.sha1(f"{salt}:{session_id}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 100


def escalation_reason(signals: dict | None = None) -> str:
    """Why this turn should use the stronger model (empty string = no reason)."""
    data = signals or {}
    if data.get("budget_exhausted"):
        return ""  # hard budget: never escalate, even for a probe
    if data.get("escalate"):
        return "forced"
    if data.get("red_flags"):
        return "red_flags"
    if data.get("is_follow_up") or data.get("pending_probe"):
        return "probe"
    try:
        difficulty = int(data.get("difficulty_level") or 0)
    except (TypeError, ValueError):
        difficulty = 0
    if difficulty >= 4:
        return "difficulty"
    return ""


@dataclass(frozen=True)
class ModelPolicy:
    routine: str = "gemini-2.0-flash"
    escalate: str = "gemini-2.5-flash"
    ab_percent: int = 0
    enabled: bool = False

    def choose(self, session_id: str, signals: dict | None = None) -> RoutingDecision:
        if not self.enabled:
            return RoutingDecision(self.routine, "A", False, "disabled")
        percent = max(0, min(100, int(self.ab_percent)))
        arm = "B" if bucket(session_id) < percent else "A"
        if arm == "A":
            return RoutingDecision(self.routine, "A", False, "control")
        reason = escalation_reason(signals)
        if reason:
            return RoutingDecision(self.escalate, "B", True, reason)
        return RoutingDecision(self.routine, "B", False, "routine")


class RoutingLLM:
    """``LLMAdapter`` that picks one of two models for each call."""

    provider = "gemini-routing"

    def __init__(
        self,
        policy: ModelPolicy,
        models: dict[str, LLMAdapter],
        *,
        session_id: str = "",
    ) -> None:
        if not models:
            raise ValueError("at least one model is required")
        self._policy = policy
        self._models = dict(models)
        self._session_id = session_id
        self._signals: dict = {}
        self.last_decision: RoutingDecision | None = None
        self.last_usage: dict | None = None

    def set_turn_context(self, signals: dict | None) -> None:
        self._signals = dict(signals or {})

    def _pick(self) -> LLMAdapter:
        decision = self._policy.choose(self._session_id, self._signals)
        self.last_decision = decision
        return self._models.get(decision.model) or next(iter(self._models.values()))

    async def stream(self, system: str, user: str) -> AsyncIterator[str]:
        self.last_usage = None
        model = self._pick()
        produced = False
        try:
            async for chunk in model.stream(system, user):
                produced = True
                yield chunk
            self.last_usage = getattr(model, "last_usage", None)
            return
        except Exception as exc:
            # Only retry when nothing was spoken yet: replaying after partial
            # audio would duplicate speech.
            if produced:
                raise
            routine = self._models.get(self._policy.routine)
            if routine is None or routine is model:
                raise
            logger.warning(
                "Model %s failed before first token (%s); retrying on routine model",
                getattr(model, "provider", "unknown"), exc,
            )
        async for chunk in routine.stream(system, user):
            yield chunk
        self.last_usage = getattr(routine, "last_usage", None)

    async def complete(self, system: str, user: str) -> str:
        self.last_usage = None
        model = self._pick()
        try:
            result = await model.complete(system, user)
        except Exception as exc:
            routine = self._models.get(self._policy.routine)
            if routine is None or routine is model:
                raise
            logger.warning(
                "Model %s failed (%s); retrying on routine model",
                getattr(model, "provider", "unknown"), exc,
            )
            result = await routine.complete(system, user)
            model = routine
        self.last_usage = getattr(model, "last_usage", None)
        return result

    async def aclose(self) -> None:
        for model in self._models.values():
            closer = getattr(model, "aclose", None)
            if callable(closer):
                res = closer()
                if hasattr(res, "__await__"):
                    await res
