"""Phase 4 - proctoring event bus and in-loop policy."""
import asyncio
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.event_log import EventLog  # noqa: E402
from agent_runtime.proctoring import (  # noqa: E402
    ProctoringAction,
    ProctoringBus,
    ProctoringEvent,
    ProctoringPolicy,
)
from agent_runtime.protocol import ProctoringEventMsg  # noqa: E402
from agent_runtime.session import InterviewAgent  # noqa: E402


def test_duplicate_events_are_ignored():
    policy = ProctoringPolicy(dedupe_window_ms=5000)
    first = policy.on_event(ProctoringEvent("tab_switch", 1000), turn_active=True)
    second = policy.on_event(ProctoringEvent("tab_switch", 2000), turn_active=True)
    assert first.action is ProctoringAction.IGNORE
    assert second.action is ProctoringAction.IGNORE
    assert second.reason == "duplicate"


def test_camera_loss_pauses_turn():
    policy = ProctoringPolicy()
    decision = policy.on_event(ProctoringEvent("camera_disabled", 1000), turn_active=True)
    assert decision.action is ProctoringAction.PAUSE_TURN
    assert decision.spoken_line


def test_warning_after_threshold_and_rate_limit():
    policy = ProctoringPolicy(warn_threshold=2, min_warning_gap_ms=120_000)
    assert policy.on_event(ProctoringEvent("tab_switch", 1000), turn_active=True).action is ProctoringAction.IGNORE
    warned = policy.on_event(ProctoringEvent("window_blur", 2000), turn_active=True)
    assert warned.action is ProctoringAction.WARN_NEXT_TURN
    limited = policy.on_event(ProctoringEvent("paste_event", 3000), turn_active=True)
    assert limited.action is ProctoringAction.IGNORE
    assert limited.reason == "rate_limited"
    later = policy.on_event(ProctoringEvent("fullscreen_exit", 200_000), turn_active=True)
    assert later.action is ProctoringAction.WARN_NEXT_TURN


def test_escalation_is_one_shot_and_never_terminates():
    policy = ProctoringPolicy(warn_threshold=2, escalate_threshold=3, min_warning_gap_ms=0)
    policy.on_event(ProctoringEvent("tab_switch", 1000), turn_active=True)
    policy.on_event(ProctoringEvent("window_blur", 2000), turn_active=True)
    escalated = policy.on_event(ProctoringEvent("paste_event", 3000), turn_active=True)
    assert escalated.action is ProctoringAction.ESCALATE
    again = policy.on_event(ProctoringEvent("fullscreen_exit", 4000), turn_active=True)
    assert again.action is not ProctoringAction.ESCALATE
    snapshot = policy.snapshot()
    assert snapshot["escalated"] is True
    assert snapshot["total"] == 4


def test_bus_keeps_replayable_log():
    bus = ProctoringBus()
    bus.publish(ProctoringEvent("tab_switch", 1000), turn_active=True)
    bus.publish(ProctoringEvent("camera_disabled", 2000), turn_active=True)
    snapshot = bus.snapshot()
    assert snapshot["events"] == ["tab_switch", "camera_disabled"]
    assert snapshot["actions"] == ["ignore", "pause_turn"]


class StubVoiceLoop:
    """Duck-typed VoiceLoop: records interrupt/announce, reports a live state."""

    def __init__(self):
        self.calls = []
        self.turn = types.SimpleNamespace(state=types.SimpleNamespace(value="SPEAKING"))

    def set_emit(self, emit):
        self.calls.append("set_emit")

    def interrupt(self):
        self.calls.append("interrupt")

    def announce(self, text):
        self.calls.append(("announce", text))


def test_session_routes_proctoring_into_policy_and_voice_loop():
    stub = StubVoiceLoop()
    agent = InterviewAgent("s1", EventLog(), voice_loop=stub)
    events = asyncio.run(agent.handle_proctoring_event(
        ProctoringEventMsg(event_type="camera_disabled", ts_ms=1000)
    ))
    decision = events[0]
    assert decision["type"] == "proctoring_decision"
    assert decision["action"] == "pause_turn"
    assert "interrupt" in stub.calls
    assert any(isinstance(call, tuple) and call[0] == "announce" for call in stub.calls)


def test_session_proctoring_without_voice_loop_still_decides():
    agent = InterviewAgent("s1", EventLog())
    events = asyncio.run(agent.handle_proctoring_event(
        ProctoringEventMsg(event_type="tab_switch", ts_ms=1000)
    ))
    assert events[0]["action"] == "ignore"  # first event is below the warn threshold
