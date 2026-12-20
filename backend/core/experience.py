"""One interviewer, one experience contract.

Voice, proctoring and the code sandbox are capabilities of a single video
interviewer - not independent services. This module is the single source of
truth for their health and for the all-or-nothing experience gate.

Gate policy (``EXPERIENCE_GATE_POLICY``):

* ``recoverable`` (default) - a critical failure pauses the interview and
  zeroes the final score only while it stays unrecovered. An explicit HEALTHY
  report recovers it; the failure stays in the audit trail and the dossier is
  flagged for human review.
* ``strict`` - any critical failure in the session history zeroes the score,
  even after recovery.

Capabilities are critical per stage: MEDIA, VOICE and PROCTORING always;
SANDBOX only while a coding stage is active.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Iterable

EXPERIENCE_COLLECTION = "interview_experience_events"
AGENT_EVENTS_COLLECTION = "interview_agent_events"
PROCTORING_COLLECTION = "proctoring_events"

POLICY_RECOVERABLE = "recoverable"
POLICY_STRICT = "strict"

GATE_OPEN = "open"
GATE_DEGRADED = "degraded"
GATE_PAUSED = "paused"


def _env_policy() -> str:
    value = (os.environ.get("EXPERIENCE_GATE_POLICY") or POLICY_RECOVERABLE).strip().lower()
    return POLICY_STRICT if value == POLICY_STRICT else POLICY_RECOVERABLE


def now_ms() -> int:
    return int(time.time() * 1000)


class Capability(str):
    """Capability names as plain strings keep JSON/pydantic symmetry easy."""
    MEDIA = "media"
    VOICE = "voice"
    PROCTORING = "proctoring"
    SANDBOX = "sandbox"

    @classmethod
    def values(cls) -> tuple[str, ...]:
        return (cls.MEDIA, cls.VOICE, cls.PROCTORING, cls.SANDBOX)


class CapabilityStatus(str):
    UNKNOWN = "unknown"
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    FAILED = "failed"

    @classmethod
    def values(cls) -> tuple[str, ...]:
        return (cls.UNKNOWN, cls.HEALTHY, cls.DEGRADED, cls.FAILED)


CRITICAL_CAPABILITIES: tuple[str, ...] = (
    Capability.MEDIA,
    Capability.VOICE,
    Capability.PROCTORING,
)
CODING_STAGE_CAPABILITIES: tuple[str, ...] = (Capability.SANDBOX,)

_CODING_STAGE_HINTS = ("cod", "sandbox", "whiteboard", "technical core")


def normalize_stage(stage: str | None) -> str:
    """Collapse the many stage labels into the two the gate cares about."""
    value = str(stage or "").strip().lower()
    if any(hint in value for hint in _CODING_STAGE_HINTS):
        return "coding"
    return "interview"


def _coerce_capability(value: Any) -> str:
    text = str(getattr(value, "value", value) or "").strip().lower()
    return text if text in Capability.values() else Capability.PROCTORING


def _coerce_status(value: Any) -> str:
    text = str(getattr(value, "value", value) or "").strip().lower()
    return text if text in CapabilityStatus.values() else CapabilityStatus.UNKNOWN


@dataclass
class CapabilityState:
    capability: str
    status: str = CapabilityStatus.UNKNOWN
    reason: str = ""
    updated_at_ms: int = 0
    failures: int = 0
    recoveries: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "status": self.status,
            "reason": self.reason,
            "updatedAtMs": int(self.updated_at_ms),
            "failures": int(self.failures),
            "recoveries": int(self.recoveries),
        }


class ExperienceGate:
    """Replayable health state for one interview session.

    The gate is pure: callers feed capability reports in timestamp order and
    read a deterministic snapshot. The same class runs in the realtime agent,
    in the Flask scorecard and in tests.
    """

    def __init__(
        self,
        session_id: str = "",
        *,
        stage: str | None = "interview",
        policy: str | None = None,
        clock: Callable[[], int] = now_ms,
    ) -> None:
        self._session_id = str(session_id or "")
        self._stage = normalize_stage(stage)
        self._policy = str(policy or _env_policy()).strip().lower()
        if self._policy not in (POLICY_RECOVERABLE, POLICY_STRICT):
            self._policy = POLICY_RECOVERABLE
        self._clock = clock
        self._capabilities: dict[str, CapabilityState] = {
            name: CapabilityState(capability=name) for name in Capability.values()
        }
        self._history: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ #
    # State updates
    # ------------------------------------------------------------------ #
    def set_stage(self, stage: str | None) -> None:
        self._stage = normalize_stage(stage)

    @property
    def stage(self) -> str:
        return self._stage

    @property
    def policy(self) -> str:
        return self._policy

    def report(
        self,
        capability: Any,
        status: Any,
        reason: str = "",
        *,
        source: str = "",
        ts_ms: int | None = None,
    ) -> dict[str, Any]:
        name = _coerce_capability(capability)
        new_status = _coerce_status(status)
        state = self._capabilities[name]
        previous = state.status
        if new_status == CapabilityStatus.FAILED:
            state.failures += 1
        elif new_status == CapabilityStatus.HEALTHY and previous == CapabilityStatus.FAILED:
            state.recoveries += 1
        state.status = new_status
        state.reason = str(reason or "")[:500]
        state.updated_at_ms = int(ts_ms if ts_ms is not None else self._clock())
        self._history.append({
            "capability": name,
            "status": new_status,
            "reason": state.reason,
            "source": str(source or "")[:64],
            "tsMs": state.updated_at_ms,
            "previous": previous,
        })
        return self.snapshot()

    # ------------------------------------------------------------------ #
    # Evaluation
    # ------------------------------------------------------------------ #
    def critical_capabilities(self) -> tuple[str, ...]:
        if self._stage == "coding":
            return tuple(CRITICAL_CAPABILITIES) + tuple(CODING_STAGE_CAPABILITIES)
        return tuple(CRITICAL_CAPABILITIES)

    def blocked_by(self) -> list[str]:
        return [
            name
            for name in self.critical_capabilities()
            if self._capabilities[name].status == CapabilityStatus.FAILED
        ]

    def currently_failed(self) -> bool:
        return bool(self.blocked_by())

    def ever_failed(self) -> bool:
        return any(
            self._capabilities[name].failures > 0 for name in self.critical_capabilities()
        )

    def zeroed(self) -> bool:
        if self.currently_failed():
            return True
        return self._policy == POLICY_STRICT and self.ever_failed()

    def gate(self) -> str:
        if self.currently_failed():
            return GATE_PAUSED
        if any(
            self._capabilities[name].status == CapabilityStatus.DEGRADED
            for name in self.critical_capabilities()
        ):
            return GATE_DEGRADED
        return GATE_OPEN

    def score_multiplier(self) -> float:
        return 0.0 if self.zeroed() else 1.0

    def experience_score(self) -> int:
        return 0 if self.zeroed() else 100

    def snapshot(self) -> dict[str, Any]:
        blocked = self.blocked_by()
        return {
            "sessionId": self._session_id,
            "stage": self._stage,
            "gate": self.gate(),
            "policy": self._policy,
            "scoreMultiplier": self.score_multiplier(),
            "experienceScore": self.experience_score(),
            "blockedBy": blocked,
            "capabilities": {
                name: state.to_dict() for name, state in self._capabilities.items()
            },
            "eventCount": len(self._history),
            "updatedAtMs": self._clock(),
        }

    def final_score(self, raw_score: float | int | None) -> tuple[float | None, dict[str, Any]]:
        """Apply the all-or-nothing gate to a candidate score.

        Returns ``(score, report)``. ``report["scoreBeforeGate"]`` keeps the
        technical score visible for the human reviewer even when the gate
        zeroes it.
        """
        report = self.snapshot()
        if raw_score is None:
            return None, report
        value = float(raw_score)
        report["scoreBeforeGate"] = value
        if self.zeroed():
            return 0.0, report
        return value, report


# --------------------------------------------------------------------------- #
# Proctoring / media event mapping
# --------------------------------------------------------------------------- #
_PROCTORING_CAPABILITY_MAP: dict[str, tuple[str, str, str]] = {
    # A dead camera or mic is a critical media failure, not a "counter".
    "camera_disabled": (Capability.MEDIA, CapabilityStatus.FAILED, "camera disabled"),
    "mic_disabled": (Capability.MEDIA, CapabilityStatus.FAILED, "microphone disabled"),
    "media_disconnect": (Capability.MEDIA, CapabilityStatus.FAILED, "media disconnected"),
    # Explicit recovery reports (sent when the candidate restores devices).
    "camera_enabled": (Capability.MEDIA, CapabilityStatus.HEALTHY, "camera restored"),
    "mic_enabled": (Capability.MEDIA, CapabilityStatus.HEALTHY, "microphone restored"),
    "media_reconnect": (Capability.MEDIA, CapabilityStatus.HEALTHY, "media restored"),
    # Disclosed counters degrade the proctoring signal but never fail it.
    "tab_switch": (Capability.PROCTORING, CapabilityStatus.DEGRADED, "tab switch"),
    "window_blur": (Capability.PROCTORING, CapabilityStatus.DEGRADED, "window blur"),
    "fullscreen_exit": (Capability.PROCTORING, CapabilityStatus.DEGRADED, "fullscreen exit"),
    "paste_event": (Capability.PROCTORING, CapabilityStatus.DEGRADED, "paste event"),
}


def capability_for_proctoring_event(event_type: str) -> tuple[str, str, str] | None:
    return _PROCTORING_CAPABILITY_MAP.get(str(event_type or "").strip().lower())


# --------------------------------------------------------------------------- #
# Persistence helpers (db is passed in; core stays import-cycle free)
# --------------------------------------------------------------------------- #
def record_capability_event(
    db,
    session_id: str,
    capability: str,
    status: str,
    reason: str = "",
    *,
    source: str = "",
    turn_id: int | None = None,
    ts_ms: int | None = None,
) -> bool:
    """Append one capability transition to the experience event log."""
    if db is None:
        return False
    name = _coerce_capability(capability)
    state = _coerce_status(status)
    doc = {
        "session_id": str(session_id),
        "capability": name,
        "status": state,
        "reason": str(reason or "")[:500],
        "source": str(source or "")[:64],
        "turn_id": turn_id,
        "ts_ms": int(ts_ms if ts_ms is not None else now_ms()),
    }
    try:
        db[EXPERIENCE_COLLECTION].insert_one(doc)
        return True
    except Exception:
        return False


def record_proctoring_capability(
    db,
    session_id: str,
    event_type: str,
    *,
    source: str = "",
    turn_id: int | None = None,
    ts_ms: int | None = None,
) -> bool:
    mapped = capability_for_proctoring_event(event_type)
    if mapped is None:
        return False
    capability, status, reason = mapped
    return record_capability_event(
        db,
        session_id,
        capability,
        status,
        reason,
        source=source,
        turn_id=turn_id,
        ts_ms=ts_ms,
    )


def _iso_to_ms(value: Any) -> int | None:
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp() * 1000)
    except (TypeError, ValueError):
        return None


def _iter_session_events(db, session_id: str) -> Iterable[dict[str, Any]]:
    """Normalize every capability source into one timestamp-ordered stream."""
    if db is None:
        return []
    collected: list[dict[str, Any]] = []

    try:
        for doc in db[EXPERIENCE_COLLECTION].find({"session_id": session_id}):
            collected.append({
                "capability": doc.get("capability"),
                "status": doc.get("status"),
                "reason": doc.get("reason") or "",
                "source": doc.get("source") or "experience",
                "ts_ms": int(doc.get("ts_ms") or 0),
            })
    except Exception:
        pass

    try:
        for doc in db[AGENT_EVENTS_COLLECTION].find({
            "session_id": session_id,
            "type": "experience_capability",
        }):
            payload = doc.get("payload") or {}
            collected.append({
                "capability": payload.get("capability"),
                "status": payload.get("status"),
                "reason": payload.get("reason") or "",
                "source": payload.get("source") or "agent",
                "ts_ms": int(payload.get("ts_ms") or float(doc.get("ts") or 0) * 1000),
            })
    except Exception:
        pass

    try:
        for doc in db[PROCTORING_COLLECTION].find({"session_id": session_id}):
            mapped = capability_for_proctoring_event(doc.get("event_type"))
            if mapped is None:
                continue
            capability, status, reason = mapped
            collected.append({
                "capability": capability,
                "status": status,
                "reason": doc.get("detail") or reason,
                "source": doc.get("source") or "proctoring",
                "ts_ms": _iso_to_ms(doc.get("timestamp")) or 0,
            })
    except Exception:
        pass

    collected.sort(key=lambda item: int(item.get("ts_ms") or 0))
    return collected


def stage_from_session(session_doc: dict[str, Any] | None) -> str:
    """Derive the gate stage from the recorded interview arc."""
    doc = session_doc or {}
    for turn in doc.get("history") or []:
        if isinstance(turn, dict) and normalize_stage(turn.get("stage")) == "coding":
            return "coding"
    config = doc.get("config") or {}
    if config.get("coding_enabled") or config.get("include_code") or config.get("coding_problem"):
        return "coding"
    for question in doc.get("questions") or []:
        if isinstance(question, dict) and normalize_stage(question.get("stage")) == "coding":
            return "coding"
    return "interview"


def build_experience_report(
    db,
    session_id: str,
    *,
    stage: str | None = None,
    policy: str | None = None,
) -> dict[str, Any]:
    """Replay all persisted capability events into one gate snapshot."""
    gate = ExperienceGate(session_id, stage=stage or "interview", policy=policy)
    for event in _iter_session_events(db, session_id):
        capability = str(event.get("capability") or "")
        status = str(event.get("status") or "")
        if capability not in Capability.values() or status not in CapabilityStatus.values():
            continue
        gate.report(
            capability,
            status,
            event.get("reason") or "",
            source=event.get("source") or "",
            ts_ms=event.get("ts_ms") or None,
        )
    return gate.snapshot()


def apply_experience_gate(
    raw_score: float | int | None,
    report: dict[str, Any] | None,
) -> tuple[float | None, dict[str, Any]]:
    """Zero a score when the experience gate is closed; keep the audit trail."""
    snapshot = dict(report or {})
    if raw_score is None:
        return None, snapshot
    value = float(raw_score)
    snapshot["scoreBeforeGate"] = value
    if float(snapshot.get("scoreMultiplier", 1.0) or 0.0) <= 0.0:
        return 0.0, snapshot
    return value, snapshot
