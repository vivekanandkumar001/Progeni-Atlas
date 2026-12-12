"""Phase 3 - VoiceLoop integration with fake adapters.

Drives one full turn through the real orchestrator, turn manager, endpointing
and chunker, with fake STT/LLM/TTS. No network, no keys, no Mongo.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.stt import STTService  # noqa: E402
from agent_runtime.voice_loop import VoiceLoop  # noqa: E402
from agent_runtime.vad import EnergyVad  # noqa: E402

LOUD = (b"\x10\x27" * 320)
QUIET = (b"\x00\x00" * 320)

ASSESSMENT_JSON = (
    '{"interviewer_line": "Nice, the LRU choice makes sense. '
    'What happens on a cache stampede?", "decision": "PASS", '
    '"relevance": 7, "depth": 6, "correctness": 8}'
)


class FakeSTT:
    provider = "fake-stream"

    def __init__(self):
        self.on_partial = None
        self.frames = []

    async def send(self, pcm):
        self.frames.append(pcm)
        if len(self.frames) == 3 and self.on_partial:
            self.on_partial("I built a cache with an LRU")

    async def finish(self):
        return "I built a cache with an LRU eviction policy."

    async def cancel(self):
        pass


class FakeFallback:
    provider = "batch"

    async def send(self, pcm):
        pass

    async def finish(self):
        return ""

    async def cancel(self):
        pass


class FakeLLM:
    def __init__(self, text, step=9):
        self.chunks = [text[i:i + step] for i in range(0, len(text), step)]

    async def stream(self, system, user):
        for chunk in self.chunks:
            yield chunk

    async def complete(self, system, user):
        return "".join(self.chunks)


class FakeTTS:
    name = "fake-tts"

    def __init__(self, *, fail=False):
        self.texts = []
        self.fail = fail

    async def stream(self, text, *, cancel):
        self.texts.append(text)
        if self.fail:
            raise RuntimeError("tts down")
        for _ in range(2):
            if cancel.is_set():
                return
            yield b"\x00\x01" * 320


def make_stt_service(stream):
    async def primary(on_partial):
        stream.on_partial = on_partial
        return stream

    async def fallback():
        return FakeFallback()

    return STTService(primary, fallback)


async def run_turn(*, tts=None, stt=None, llm=None, tools=None):
    events = []
    ts = [0]

    loop = VoiceLoop(
        vad=EnergyVad(),
        stt_service=make_stt_service(stt or FakeSTT()),
        llm=llm or FakeLLM(ASSESSMENT_JSON),
        tts=tts or FakeTTS(),
        tools=tools,
        clock=lambda: ts[0],
    )
    loop.set_emit(events.append)
    await loop.start_question(question_id="q1", question="Tell me about caching.")

    async def feed(frames):
        for _ in range(frames):
            ts[0] += 20
            await loop.on_audio(LOUD, ts[0])
        for _ in range(40):
            ts[0] += 20
            await loop.on_audio(QUIET, ts[0])
        for _ in range(30):
            ts[0] += 20
            await loop.on_audio(QUIET, ts[0])

    await feed(6)  # speech start
    for _ in range(200):
        await asyncio.sleep(0)
        if any(event.get("type") == "turn_complete" for event in events):
            break
    await loop.aclose()
    return events


def _of_type(events, kind):
    return [event for event in events if event.get("type") == kind]


def test_full_turn_streams_transcript_and_audio():
    from agent_runtime.tools import ToolDispatcher

    executed = []

    async def record(args):
        executed.append(args.turn_id)
        return {"turn_id": args.turn_id}

    dispatcher = ToolDispatcher({"score_turn": record, "next_question": record})
    events = asyncio.run(run_turn(tools=dispatcher))
    kinds = [event["type"] for event in events]

    assert "partial_transcript" in kinds
    final = _of_type(events, "final_transcript")[0]
    assert final["provider"] == "fake-stream"
    assert "LRU eviction" in final["text"]

    audio = _of_type(events, "audio_out")
    assert audio and all(isinstance(item["pcm"], bytes) for item in audio)

    tool_events = _of_type(events, "tool_result")
    assert [event["tool"] for event in tool_events] == ["score_turn", "next_question"]
    assert all(event["ok"] for event in tool_events)
    assert len(executed) == 2

    completed = _of_type(events, "turn_complete")
    assert completed, f"turn never completed: {kinds[-10:]}"
    metrics = completed[0]["metrics"]
    assert metrics["stt_final_ms"] is not None
    assert metrics["e2e_ms"] is not None
    assert metrics["tts_ttfb_ms"] is not None


def test_tts_failure_falls_back_to_spoken_line():
    events = asyncio.run(run_turn(tts=FakeTTS(fail=True)))
    # A dead TTS must not loop: one fallback attempt, an error event, and the
    # turn ends back in LISTENING (no audio can be produced).
    assert _of_type(events, "error")
    assert _of_type(events, "audio_out") == []
    assert any(event.get("type") == "state" and event["state"] == "LISTENING" for event in events)


def test_empty_stt_final_speaks_fallback():
    class EmptySTT(FakeSTT):
        async def finish(self):
            return ""

    events = asyncio.run(run_turn(stt=EmptySTT()))
    audio = _of_type(events, "audio_out")
    assert audio  # fallback line was synthesized
    final = _of_type(events, "final_transcript")[0]
    assert final["text"] == ""


class BlockingTTS:
    name = "blocking"

    def __init__(self):
        self.texts = []
        self.started = asyncio.Event()

    async def stream(self, text, *, cancel):
        self.texts.append(text)
        yield b"\x00\x01" * 320
        self.started.set()
        while not cancel.is_set():
            await asyncio.sleep(0.005)


def test_barge_in_flushes_context_and_feeds_lookback():
    async def scenario():
        from agent_runtime.turn import TurnState

        events = []
        ts = [0]
        tts = BlockingTTS()
        stt = FakeSTT()
        loop = VoiceLoop(
            vad=EnergyVad(),
            stt_service=make_stt_service(stt),
            llm=FakeLLM(ASSESSMENT_JSON),
            tts=tts,
            clock=lambda: ts[0],
        )
        loop.set_emit(events.append)
        await loop.start_question(question_id="q1", question="Tell me about caching.")

        async def frames(count, pcm):
            for _ in range(count):
                ts[0] += 20
                await loop.on_audio(pcm, ts[0])
                await asyncio.sleep(0)

        await frames(6, LOUD)
        await frames(40, QUIET)
        await frames(20, QUIET)  # endpoint -> final -> LLM -> TTS

        for _ in range(400):
            await asyncio.sleep(0.001)
            if loop.turn.state is TurnState.SPEAKING:
                break
        assert loop.turn.state is TurnState.SPEAKING
        sent_before = len(stt.frames)

        await frames(6, LOUD)  # candidate interrupts
        await asyncio.sleep(0.02)
        await loop.aclose()
        return events, sent_before, len(stt.frames)

    events, sent_before, sent_after = asyncio.run(scenario())
    kinds = [event["type"] for event in events]
    assert "cancel_audio" in kinds
    assert "context_trim" in kinds
    assert sent_after > sent_before  # lookback audio reached the new STT stream


def test_voice_loop_factory_wires_without_provider_keys(monkeypatch):
    from dataclasses import replace

    from agent_runtime.config import load_config
    from agent_runtime.main import _build_voice_loop_factory

    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API", raising=False)

    factory = _build_voice_loop_factory(replace(load_config(), voice_loop=True))
    assert factory is not None
    loop = factory("wiring-test")
    assert isinstance(loop, VoiceLoop)
    asyncio.run(loop.aclose())
