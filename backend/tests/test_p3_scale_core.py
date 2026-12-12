"""P3 scale core: per-turn usage/cost metering and cross-pod resume memory."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.event_log import EventLog  # noqa: E402
from agent_runtime.session import InterviewAgent  # noqa: E402
from agent_runtime.stt import STTService  # noqa: E402
from agent_runtime.usage import UsageMeter  # noqa: E402
from agent_runtime.vad import EnergyVad  # noqa: E402
from agent_runtime.voice_loop import VoiceLoop  # noqa: E402

LOUD = (b"\x10\x27" * 320)
QUIET = (b"\x00\x00" * 320)
PASS_JSON = '{"interviewer_line": "Got it.", "decision": "PASS", "relevance": 7, "depth": 6, "correctness": 7}'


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
        return "I built a cache with an LRU."

    async def cancel(self):
        pass


class FakeLLM:
    def __init__(self, payload=PASS_JSON):
        self.payload = payload
        self.calls = 0

    async def stream(self, system, user):
        self.calls += 1
        step = 7
        for i in range(0, len(self.payload), step):
            yield self.payload[i:i + step]

    async def complete(self, system, user):
        return "".join([chunk async for chunk in self.stream(system, user)])


class FakeTTS:
    name = "edge"
    last_provider = "edge"

    async def stream(self, text, *, cancel):
        yield b"\x00\x01" * 320


def _stt_service():
    async def primary(on_partial):
        stream = FakeSTT()
        stream.on_partial = on_partial
        return stream

    async def fallback():
        return FakeSTT()

    return STTService(primary, fallback)


async def _run_turn(loop, ts):
    events = []
    loop.set_emit(events.append)
    await loop.start_question(question_id="q1", question="Tell me about caching.")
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
    return events


# --------------------------------------------------------------------------- #
# Usage / cost
# --------------------------------------------------------------------------- #

def test_usage_meter_prices_are_component_wise():
    meter = UsageMeter()
    meter.add_llm(input_chars=4000, output_chars=400)
    meter.add_stt(60_000, provider="deepgram")
    meter.add_tts(1000, provider="gemini")
    snap = meter.snapshot()

    assert snap["llm_input_tokens_est"] == 1000
    assert snap["llm_output_tokens_est"] == 100
    assert abs(snap["llm_inr"] - 0.0509) < 0.001
    assert abs(snap["stt_inr"] - 0.444) < 0.001
    assert abs(snap["tts_inr"] - 1.48) < 0.01
    assert abs(snap["cost_inr"] - 1.9749) < 0.02

    edge = UsageMeter()
    edge.add_tts(1000, provider="edge")
    assert edge.tts_paid_chars == 0
    assert edge.tts_cost_inr() == 0.0


def test_usage_meter_prices_tts_by_provider():
    neural = UsageMeter()
    neural.add_tts(1000, provider="azure")
    assert abs(neural.tts_cost_inr() - 1.48) < 0.01

    free = UsageMeter()
    free.add_tts(1000, provider="edge")
    assert free.tts_cost_inr() == 0.0


def test_fallback_tts_can_drop_paid_tiers_on_budget():
    from agent_runtime import tts as agent_tts

    class NamedTTS:
        def __init__(self, name):
            self.name = name

        async def stream(self, text, *, cancel):
            yield self.name.encode()

    async def collect(adapter):
        return b"".join([chunk async for chunk in adapter.stream("hi", cancel=asyncio.Event())])

    async def run():
        adapter = agent_tts.FallbackTTSAdapter([NamedTTS("azure"), NamedTTS("edge")])
        assert await collect(adapter) == b"azure"
        adapter.prefer_free()
        assert await collect(adapter) == b"edge"

    asyncio.run(run())


def test_budget_exhaustion_forces_free_tts():
    class BudgetTTS(FakeTTS):
        def __init__(self):
            self.free_only = False

        def prefer_free(self):
            self.free_only = True

    async def run():
        tts = BudgetTTS()
        loop = VoiceLoop(
            vad=EnergyVad(),
            stt_service=_stt_service(),
            llm=FakeLLM(),
            tts=tts,
            session_budget_inr=0.01,
        )
        loop._accumulate_cost(0.02)
        assert loop._budget_exhausted is True
        assert tts.free_only is True
        await loop.aclose()

    asyncio.run(run())


def test_usage_meter_prefers_provider_reported_tokens():
    meter = UsageMeter()
    meter.add_llm(input_chars=4000, output_chars=400)
    meter.set_llm_tokens(1000, 100)
    snap = meter.snapshot()
    assert snap["llm_token_source"] == "provider"
    assert snap["llm_input_tokens"] == 1000
    assert snap["llm_output_tokens"] == 100
    assert abs(snap["llm_inr"] - 0.0509) < 0.001

    estimated = UsageMeter()
    estimated.add_llm(input_chars=4000, output_chars=400)
    assert estimated.snapshot()["llm_token_source"] == "estimated"


def test_turn_metrics_carry_usage_and_cost():
    async def run():
        llm = FakeLLM()
        ts = [0]
        loop = VoiceLoop(
            vad=EnergyVad(),
            stt_service=_stt_service(),
            llm=llm,
            tts=FakeTTS(),
            clock=lambda: ts[0],
        )
        events = await _run_turn(loop, ts)
        await loop.aclose()
        complete = [event for event in events if event.get("type") == "turn_complete"][0]
        metrics = complete["metrics"]
        usage = metrics["usage"]
        assert usage["llm_input_chars"] > 0
        assert usage["llm_output_chars"] == len(PASS_JSON)
        assert usage["stt_audio_ms"] > 0
        assert usage["tts_chars"] > 0
        assert metrics["cost_inr"] > 0
        assert metrics["cost_inr"] == usage["cost_inr"]
        assert "session_cost_inr" in metrics
        assert metrics["budget_exhausted"] is False

    asyncio.run(run())


def test_turn_uses_provider_tokens_when_every_call_reports_them():
    class UsageLLM(FakeLLM):
        last_usage = {"input_tokens": 200, "output_tokens": 50}

    async def run():
        ts = [0]
        loop = VoiceLoop(
            vad=EnergyVad(),
            stt_service=_stt_service(),
            llm=UsageLLM(),
            tts=FakeTTS(),
            clock=lambda: ts[0],
        )
        events = await _run_turn(loop, ts)
        await loop.aclose()
        metrics = [e for e in events if e.get("type") == "turn_complete"][0]["metrics"]
        assert metrics["usage"]["llm_token_source"] == "provider"
        assert metrics["usage"]["llm_input_tokens"] == 200
        assert metrics["usage"]["llm_output_tokens"] == 50

    asyncio.run(run())


def test_session_budget_stops_second_pass_and_escalation():
    async def run():
        llm = FakeLLM()
        loop = VoiceLoop(
            vad=EnergyVad(),
            stt_service=_stt_service(),
            llm=llm,
            tts=FakeTTS(),
            session_budget_inr=0.01,
        )
        loop._accumulate_cost(0.006)
        assert loop._budget_exhausted is False
        loop._accumulate_cost(0.006)
        assert loop._budget_exhausted is True

        await loop.start_question(question_id="q1", question="Q")
        calls = llm.calls
        assert await loop._run_second_pass({}, loop._turn.turn_id) is None
        assert llm.calls == calls  # no verification call once the budget is spent
        await loop.aclose()

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# Resume memory
# --------------------------------------------------------------------------- #

class FakeVoiceLoop:
    def __init__(self):
        self.restored = None
        self.emit = None

    def set_emit(self, emit):
        self.emit = emit

    def memory_snapshot(self):
        return {
            "recent_turns": [{"question": "q", "answer": "a"}],
            "asked_questions": ["q"],
            "language": "en",
        }

    def restore_memory(self, memory):
        self.restored = memory


def test_event_log_checkpoints_memory_without_losing_state():
    log = EventLog()
    log.checkpoint("s1", memory={"language": "hi"}, state="LISTENING", turn_index=3)
    checkpoint = log.get_checkpoint("s1")
    assert checkpoint["memory"] == {"language": "hi"}
    assert checkpoint["state"] == "LISTENING"
    assert checkpoint["turn_index"] == 3


def test_agent_persists_memory_on_turn_complete_and_restores_it():
    log = EventLog()
    voice = FakeVoiceLoop()
    agent = InterviewAgent("s1", log, voice_loop=voice)

    agent._voice_emit({"type": "turn_complete", "metrics": {"cost_inr": 0.2}})

    checkpoint = log.get_checkpoint("s1")
    assert checkpoint["memory"]["asked_questions"] == ["q"]
    events = log.list_after("s1", 0)
    assert events[0]["type"] == "turn_metrics"
    assert events[0]["payload"]["cost_inr"] == 0.2

    agent.restore_memory({"language": "hinglish"})
    assert voice.restored == {"language": "hinglish"}


def test_voice_loop_memory_snapshot_is_capped():
    async def run():
        loop = VoiceLoop(
            vad=EnergyVad(),
            stt_service=_stt_service(),
            llm=FakeLLM(),
            tts=FakeTTS(),
        )
        loop.restore_memory({
            "recent_turns": [{"question": f"q{i}", "answer": "a"} for i in range(5)],
            "asked_questions": [f"q{i}" for i in range(9)],
            "language": "hinglish",
        })
        snap = loop.memory_snapshot()
        assert len(snap["recent_turns"]) == 3
        assert len(snap["asked_questions"]) == 6
        assert snap["language"] == "hinglish"
        await loop.aclose()

    asyncio.run(run())
