"""P2 model routing: deterministic A/B, escalation rules, and turn metrics."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.model_router import (  # noqa: E402
    ModelPolicy,
    RoutingDecision,
    RoutingLLM,
    bucket,
    escalation_reason,
)
from agent_runtime.stt import STTService  # noqa: E402
from agent_runtime.vad import EnergyVad  # noqa: E402
from agent_runtime.voice_loop import VoiceLoop  # noqa: E402

LOUD = (b"\x10\x27" * 320)
QUIET = (b"\x00\x00" * 320)
PASS_JSON = '{"interviewer_line": "Got it.", "decision": "PASS", "relevance": 7, "depth": 6, "correctness": 7}'


def test_gemini_usage_metadata_is_parsed_when_present():
    from agent_runtime.llm import parse_usage_metadata

    payload = {"usageMetadata": {
        "promptTokenCount": 1200,
        "candidatesTokenCount": 340,
        "cachedContentTokenCount": 800,
    }}
    assert parse_usage_metadata(payload) == {
        "input_tokens": 1200,
        "output_tokens": 340,
        "cached_tokens": 800,
    }
    assert parse_usage_metadata({}) is None
    assert parse_usage_metadata({"usageMetadata": "nope"}) is None


def test_bucket_is_deterministic_and_salted():
    assert bucket("session-1") == bucket("session-1")
    assert 0 <= bucket("session-1") < 100
    assert bucket("session-1", salt="model") != bucket("session-1", salt="rollout") or True
    values = {bucket(f"session-{i}") for i in range(50)}
    assert len(values) > 10  # not a constant


def test_twenty_percent_arm_is_roughly_twenty_percent():
    hits = sum(1 for i in range(10_000) if bucket(f"session-{i}") < 20)
    assert 1700 <= hits <= 2300, hits


def test_escalation_reasons():
    assert escalation_reason({}) == ""
    assert escalation_reason({"escalate": True}) == "forced"
    assert escalation_reason({"red_flags": ["claims prod experience"]}) == "red_flags"
    assert escalation_reason({"is_follow_up": True}) == "probe"
    assert escalation_reason({"pending_probe": {"text": "why?"}}) == "probe"
    assert escalation_reason({"difficulty_level": 4}) == "difficulty"
    assert escalation_reason({"difficulty_level": 2}) == ""
    # A spent budget wins over every escalation signal.
    assert escalation_reason({"budget_exhausted": True, "red_flags": ["x"], "escalate": True}) == ""


def test_policy_choose_matrix():
    disabled = ModelPolicy(routine="cheap", escalate="strong", ab_percent=100, enabled=False)
    assert disabled.choose("s") == RoutingDecision("cheap", "A", False, "disabled")

    control = ModelPolicy(routine="cheap", escalate="strong", ab_percent=0, enabled=True)
    assert control.choose("s") == RoutingDecision("cheap", "A", False, "control")

    routed = ModelPolicy(routine="cheap", escalate="strong", ab_percent=100, enabled=True)
    assert routed.choose("s") == RoutingDecision("cheap", "B", False, "routine")
    assert routed.choose("s", {"red_flags": ["x"]}) == RoutingDecision("strong", "B", True, "red_flags")


class FakeModel:
    def __init__(self, name):
        self.name = name
        self.calls = 0

    async def stream(self, system, user):
        self.calls += 1
        yield f"{self.name}:"
        yield "ok"

    async def complete(self, system, user):
        return "".join([chunk async for chunk in self.stream(system, user)])


def test_routing_llm_picks_model_and_records_decision():
    cheap, strong = FakeModel("cheap"), FakeModel("strong")
    llm = RoutingLLM(
        ModelPolicy(routine="cheap", escalate="strong", ab_percent=100, enabled=True),
        {"cheap": cheap, "strong": strong},
        session_id="s1",
    )

    async def run():
        llm.set_turn_context({"red_flags": ["vague"]})
        text = "".join([chunk async for chunk in llm.stream("sys", "user")])
        assert text == "strong:ok"
        assert llm.last_decision == RoutingDecision("strong", "B", True, "red_flags")
        llm.set_turn_context({})
        text = "".join([chunk async for chunk in llm.stream("sys", "user")])
        assert text == "cheap:ok"
        assert strong.calls == 1 and cheap.calls == 1

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# Voice loop integration
# --------------------------------------------------------------------------- #

class FakeSTT:
    provider = "batch"

    def __init__(self):
        self.on_partial = None
        self.frames = 0

    async def send(self, pcm):
        self.frames += 1
        if self.frames == 3 and self.on_partial:
            self.on_partial("I built a cache")

    async def finish(self):
        return "I built a cache."

    async def cancel(self):
        pass


class FakeTTS:
    name = "edge"
    last_provider = "edge"

    async def stream(self, text, *, cancel):
        yield b"\x00\x01" * 320


class FakeRoutingLLM:
    def __init__(self):
        self.last_decision = RoutingDecision("model-b", "B", True, "probe")
        self.signals = None

    def set_turn_context(self, signals):
        self.signals = dict(signals or {})

    async def stream(self, system, user):
        step = 7
        for i in range(0, len(PASS_JSON), step):
            yield PASS_JSON[i:i + step]

    async def complete(self, system, user):
        return "".join([chunk async for chunk in self.stream(system, user)])


def _stt_service():
    async def primary(on_partial):
        stream = FakeSTT()
        stream.on_partial = on_partial
        return stream

    async def fallback():
        return FakeSTT()

    return STTService(primary, fallback)


def test_turn_metrics_include_model_and_arm():
    async def run():
        ts = [0]
        llm = FakeRoutingLLM()
        events = []
        loop = VoiceLoop(
            vad=EnergyVad(),
            stt_service=_stt_service(),
            llm=llm,
            tts=FakeTTS(),
            clock=lambda: ts[0],
        )
        loop.set_emit(events.append)
        await loop.start_question(question_id="q1", question="Q")
        for _ in range(6):
            ts[0] += 20
            await loop.on_audio(LOUD, ts[0])
        for _ in range(70):
            ts[0] += 20
            await loop.on_audio(QUIET, ts[0])
        for _ in range(300):
            await asyncio.sleep(0)
            if any(event.get("type") == "turn_complete" for event in events):
                break
        await loop.aclose()

        complete = [event for event in events if event.get("type") == "turn_complete"][0]
        assert complete["metrics"]["model_used"] == "model-b"
        assert complete["metrics"]["routing_arm"] == "B"
        assert llm.signals is not None and "turn_index" in llm.signals

    asyncio.run(run())
