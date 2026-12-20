"""Model routing A/B: every decision must reach telemetry with full labels."""
import asyncio
from types import SimpleNamespace

from agent_runtime.model_router import ModelPolicy, RoutingLLM
from agent_runtime.telemetry import METRICS
from agent_runtime.voice_loop import VoiceLoop


class _FakeModel:
    provider = "fake"

    def __init__(self, reply: str = "{}"):
        self.reply = reply
        self.last_usage = None
        self.calls = 0

    async def stream(self, system, user):
        self.calls += 1
        yield self.reply

    async def complete(self, system, user):
        return self.reply

    async def aclose(self):
        pass


def _routing(models, *, enabled=True, ab_percent=100, session_id="ses-routing-test"):
    return RoutingLLM(
        ModelPolicy(
            routine="routine-model",
            escalate="escalate-model",
            ab_percent=ab_percent,
            enabled=enabled,
        ),
        models,
        session_id=session_id,
    )


def _stream_once(llm) -> str:
    async def _run():
        return "".join([chunk async for chunk in llm.stream("system", "user")])

    return asyncio.run(_run())


def _voice_loop(llm) -> VoiceLoop:
    return VoiceLoop(
        vad=SimpleNamespace(engine="energy", in_speech=False, process=lambda *a: None, reset=lambda: None),
        stt_service=SimpleNamespace(),
        llm=llm,
        tts=SimpleNamespace(),
    )


def test_policy_disabled_is_control_arm():
    decision = ModelPolicy(routine="r", escalate="e", ab_percent=100, enabled=False).choose("session")
    assert (decision.arm, decision.model, decision.escalated) == ("A", "r", False)


def test_policy_zero_percent_stays_in_control():
    decision = ModelPolicy(routine="r", escalate="e", ab_percent=0, enabled=True).choose("session")
    assert decision.arm == "A"


def test_policy_escalates_on_red_flags_probes_and_difficulty():
    policy = ModelPolicy(routine="r", escalate="e", ab_percent=100, enabled=True)
    red = policy.choose("session", {"red_flags": ["hand-wavy claim"]})
    assert (red.arm, red.model, red.escalated, red.reason) == ("B", "e", True, "red_flags")
    probe = policy.choose("session", {"pending_probe": True})
    assert (probe.escalated, probe.reason) == (True, "probe")
    hard = policy.choose("session", {"difficulty_level": 4})
    assert (hard.escalated, hard.reason) == (True, "difficulty")
    routine = policy.choose("session", {})
    assert (routine.arm, routine.model, routine.escalated, routine.reason) == ("B", "r", False, "routine")


def test_policy_never_escalates_after_budget():
    policy = ModelPolicy(routine="r", escalate="e", ab_percent=100, enabled=True)
    decision = policy.choose("session", {"budget_exhausted": True, "red_flags": ["x"]})
    assert decision.escalated is False
    assert decision.model == "r"


def test_routing_decision_reaches_voice_loop_metrics():
    models = {"routine-model": _FakeModel(), "escalate-model": _FakeModel()}
    llm = _routing(models)
    llm.set_turn_context({"red_flags": ["hand-wavy claim"]})
    _stream_once(llm)

    loop = _voice_loop(llm)
    loop._capture_routing_decision()

    assert loop._routing_arm == "B"
    assert loop._routing_model == "escalate-model"
    assert loop._routing_escalated is True
    assert loop._routing_reason == "red_flags"
    assert METRICS.value(
        "agent_routing_decision",
        arm="B",
        model="escalate-model",
        escalated="true",
        reason="red_flags",
    ) >= 1


def test_routine_decision_is_labeled_not_escalated():
    models = {"routine-model": _FakeModel(), "escalate-model": _FakeModel()}
    llm = _routing(models)
    llm.set_turn_context({})
    _stream_once(llm)

    loop = _voice_loop(llm)
    loop._capture_routing_decision()

    assert loop._routing_escalated is False
    assert loop._routing_reason == "routine"
    assert METRICS.value(
        "agent_routing_decision",
        arm="B",
        model="routine-model",
        escalated="false",
        reason="routine",
    ) >= 1
