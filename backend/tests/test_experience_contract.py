"""One interviewer, one experience gate - contract and session wiring."""
import asyncio

from core.experience import (
    Capability,
    CapabilityStatus,
    ExperienceGate,
    apply_experience_gate,
    capability_for_proctoring_event,
)


def test_open_gate_scores_normally():
    gate = ExperienceGate("sess-open")
    score, report = gate.final_score(72.5)
    assert score == 72.5
    assert report["gate"] == "open"
    assert report["experienceScore"] == 100
    assert report["scoreMultiplier"] == 1.0


def test_critical_failure_pauses_and_zeroes_until_recovered():
    gate = ExperienceGate("sess-media")
    snap = gate.report(
        Capability.MEDIA, CapabilityStatus.FAILED, "camera disabled", source="test"
    )
    assert snap["gate"] == "paused"
    assert "media" in snap["blockedBy"]

    score, report = gate.final_score(88.0)
    assert score == 0.0
    assert report["scoreBeforeGate"] == 88.0

    snap = gate.report(
        Capability.MEDIA, CapabilityStatus.HEALTHY, "camera restored", source="test"
    )
    assert snap["gate"] == "open"
    assert gate.final_score(88.0)[0] == 88.0


def test_strict_policy_stays_zero_after_recovery():
    gate = ExperienceGate("sess-strict", policy="strict")
    gate.report(Capability.VOICE, CapabilityStatus.FAILED, "tts down")
    gate.report(Capability.VOICE, CapabilityStatus.HEALTHY, "tts recovered")
    score, report = gate.final_score(90)
    assert score == 0.0
    assert report["experienceScore"] == 0


def test_degraded_proctoring_does_not_block():
    gate = ExperienceGate("sess-tab")
    snap = gate.report(Capability.PROCTORING, CapabilityStatus.DEGRADED, "tab switch")
    assert snap["gate"] == "degraded"
    assert gate.final_score(70)[0] == 70


def test_sandbox_is_critical_only_in_a_coding_stage():
    gate = ExperienceGate("sess-code", stage="interview")
    gate.report(Capability.SANDBOX, CapabilityStatus.FAILED, "judge0 down")
    assert gate.final_score(80)[0] == 80

    gate.set_stage("Live Coding")
    assert gate.final_score(80)[0] == 0.0


def test_proctoring_event_mapping_is_explicit():
    assert capability_for_proctoring_event("camera_disabled")[0] == Capability.MEDIA
    assert (
        capability_for_proctoring_event("camera_enabled")[1]
        == CapabilityStatus.HEALTHY
    )
    assert capability_for_proctoring_event("tab_switch")[0] == Capability.PROCTORING
    assert capability_for_proctoring_event("something_else") is None


def test_apply_experience_gate_never_invents_a_score():
    score, report = apply_experience_gate(None, {"scoreMultiplier": 0.0})
    assert score is None
    assert report["scoreMultiplier"] == 0.0


class _Collection:
    def __init__(self):
        self.docs = []

    def insert_one(self, doc):
        self.docs.append(dict(doc))

    def find(self, query):
        return [
            doc for doc in self.docs
            if all(doc.get(key) == value for key, value in (query or {}).items())
        ]


class _ExperienceDB:
    def __init__(self):
        self.interview_experience_events = _Collection()
        self.interview_agent_events = _Collection()
        self.proctoring_events = _Collection()

    def __getitem__(self, name):
        return getattr(self, name)


def test_persisted_events_replay_into_one_ordered_gate():
    from core.experience import (
        Capability,
        CapabilityStatus,
        build_experience_report,
        record_capability_event,
    )

    from datetime import datetime, timezone

    def iso(ms: int) -> str:
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()

    db = _ExperienceDB()
    db.proctoring_events.insert_one({
        "session_id": "sess-replay",
        "event_type": "camera_disabled",
        "detail": "camera lost",
        "timestamp": iso(1000),
    })
    db.interview_agent_events.insert_one({
        "session_id": "sess-replay",
        "type": "experience_capability",
        "ts": 2.0,
        "payload": {
            "capability": "media",
            "status": "healthy",
            "reason": "camera restored",
            "source": "proctoring",
            "ts_ms": 2000,
        },
    })
    record_capability_event(
        db, "sess-replay", Capability.SANDBOX, CapabilityStatus.FAILED,
        "judge0 down", source="code_run", ts_ms=3000,
    )

    report = build_experience_report(db, "sess-replay", stage="coding")
    assert report["gate"] == "paused"
    assert report["blockedBy"] == ["sandbox"]
    # The recovered media failure stays in the audit trail without blocking.
    assert report["capabilities"]["media"]["recoveries"] == 1

    record_capability_event(
        db, "sess-replay", Capability.SANDBOX, CapabilityStatus.HEALTHY,
        "judge0 restored", source="code_run", ts_ms=4000,
    )
    report = build_experience_report(db, "sess-replay", stage="coding")
    assert report["gate"] == "open"
    assert report["experienceScore"] == 100


def test_agent_session_emits_gate_event_on_camera_loss():
    from agent_runtime.event_log import EventLog
    from agent_runtime.protocol import ProctoringEventMsg
    from agent_runtime.session import InterviewAgent

    agent = InterviewAgent("sess-exp-1", EventLog())
    events = asyncio.run(
        agent.handle_proctoring_event(
            ProctoringEventMsg(event_type="camera_disabled", detail="lost", ts_ms=1000)
        )
    )
    gate_events = [
        event for event in events
        if isinstance(event, dict) and event.get("type") == "experience_gate"
    ]
    assert gate_events, events
    snapshot = gate_events[-1]["experience"]
    assert snapshot["gate"] == "paused"
    assert "media" in snapshot["blockedBy"]
