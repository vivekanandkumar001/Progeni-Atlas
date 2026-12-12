"""Proctoring event bus and in-loop response policy.

The product stance is deliberate (see ``useInterviewProctoring.ts``): these are
disclosed counters for a human reviewer, never auto-scored violations and never
an automatic termination. The agent may *speak* a short, non-accusatory warning
at a turn boundary, pause when the camera dies, or escalate for review.

Policy rules:
  * duplicate events of the same type within ``dedupe_window_ms`` are ignored
  * camera / media loss is high severity -> pause the turn
  * warnings are rate-limited and only delivered at a turn boundary
  * escalation is a review flag, not a termination
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

DEFAULT_WARNING_LINE = "Just a heads-up that this interview is being reviewed for integrity - let's keep the tab on the call."
CAMERA_LINE = "I noticed your camera or microphone dropped. Take a moment to reconnect it and we'll continue."
ESCALATION_LINE = "I have to pause here - a few integrity signals have been recorded. The hiring team will review them, and you'll hear from us."


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


EVENT_SEVERITY: dict[str, Severity] = {
    "tab_switch": Severity.MEDIUM,
    "window_blur": Severity.LOW,
    "fullscreen_exit": Severity.MEDIUM,
    "paste_event": Severity.MEDIUM,
    "camera_disabled": Severity.HIGH,
    "media_disconnect": Severity.HIGH,
}


class ProctoringAction(str, Enum):
    IGNORE = "ignore"
    WARN_NEXT_TURN = "warn_next_turn"
    PAUSE_TURN = "pause_turn"
    ESCALATE = "escalate"


@dataclass(frozen=True)
class ProctoringEvent:
    event_type: str
    ts_ms: int
    detail: str = ""

    @property
    def severity(self) -> Severity:
        return EVENT_SEVERITY.get(self.event_type, Severity.LOW)


@dataclass
class ProctoringDecision:
    action: ProctoringAction
    spoken_line: str | None = None
    reason: str = ""


@dataclass
class ProctoringPolicy:
    warn_threshold: int = 2
    escalate_threshold: int = 5
    min_warning_gap_ms: int = 120_000
    dedupe_window_ms: int = 5_000

    def __post_init__(self) -> None:
        self._counts: dict[str, int] = {}
        self._last_seen: dict[str, int] = {}
        self._last_warning_ms: int | None = None
        self._escalated = False

    def on_event(self, event: ProctoringEvent, *, turn_active: bool) -> ProctoringDecision:
        last = self._last_seen.get(event.event_type)
        if last is not None and event.ts_ms - last < self.dedupe_window_ms:
            return ProctoringDecision(ProctoringAction.IGNORE, reason="duplicate")
        self._last_seen[event.event_type] = event.ts_ms
        self._counts[event.event_type] = self._counts.get(event.event_type, 0) + 1
        total = sum(self._counts.values())

        if event.severity is Severity.HIGH:
            return ProctoringDecision(ProctoringAction.PAUSE_TURN, CAMERA_LINE, reason="media_lost")

        if total >= self.escalate_threshold and not self._escalated:
            self._escalated = True
            return ProctoringDecision(ProctoringAction.ESCALATE, ESCALATION_LINE, reason="threshold")

        if total >= self.warn_threshold:
            if self._last_warning_ms is not None and event.ts_ms - self._last_warning_ms < self.min_warning_gap_ms:
                return ProctoringDecision(ProctoringAction.IGNORE, reason="rate_limited")
            self._last_warning_ms = event.ts_ms
            return ProctoringDecision(ProctoringAction.WARN_NEXT_TURN, DEFAULT_WARNING_LINE, reason="warning")

        return ProctoringDecision(ProctoringAction.IGNORE, reason="below_threshold")

    def snapshot(self) -> dict:
        return {
            "counts": dict(self._counts),
            "total": sum(self._counts.values()),
            "escalated": self._escalated,
        }


@dataclass
class ProctoringBus:
    """Ingest events, apply policy, keep a replayable log."""

    policy: ProctoringPolicy = field(default_factory=ProctoringPolicy)
    events: list[ProctoringEvent] = field(default_factory=list)
    decisions: list[ProctoringDecision] = field(default_factory=list)

    def publish(self, event: ProctoringEvent, *, turn_active: bool) -> ProctoringDecision:
        self.events.append(event)
        decision = self.policy.on_event(event, turn_active=turn_active)
        self.decisions.append(decision)
        return decision

    def snapshot(self) -> dict:
        data = self.policy.snapshot()
        data["events"] = [event.event_type for event in self.events]
        data["actions"] = [decision.action.value for decision in self.decisions]
        return data
