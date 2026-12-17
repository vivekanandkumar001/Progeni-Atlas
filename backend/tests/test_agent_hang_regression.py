"""Regression: a failed provider must never leave the turn stuck.

Real failure observed in the 30-turn real-time eval (turn 27): a provider
error path spoke the fallback line but never emitted ``turn_complete``, so the
client kept the same question forever. Root cause: ``TurnManager.on_error``
sets state LISTENING, and ``_speak_fallback`` only completes the turn when the
state is SPEAKING.

These tests are deterministic and offline.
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


class FakeSTT:
    provider = "fake-stream"

    async def send(self, pcm):
        pass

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


class FailingLLM:
    async def stream(self, system, user):
        yield '{"interviewer_line": "Okay, let us go'
        raise RuntimeError("gemini timeout")

    async def complete(self, system, user):
        raise RuntimeError("gemini timeout")


class SilentTTS:
    """A provider that returns no audio and no error (real M6 failure mode)."""

    name = "silent-tts"

    async def stream(self, text, *, cancel):
        if False:  # async generator with zero chunks
            yield b""

    def set_language(self, language):
        return None


class WorkingTTS:
    name = "working-tts"

    async def stream(self, text, *, cancel):
        for _ in range(2):
            if cancel.is_set():
                return
            yield b"\x00\x01" * 320

    def set_language(self, language):
        return None


class ExplodingTTS:
    name = "exploding-tts"

    async def stream(self, text, *, cancel):
        raise RuntimeError("tts down")
        yield b""  # pragma: no cover

    def set_language(self, language):
        return None


def _stt_service():
    async def primary(on_partial):
        return FakeSTT()

    async def fallback():
        return FakeFallback()

    return STTService(primary, fallback)


async def _run_turn(*, llm, tts, timeout_s: float = 3.0):
    events = []
    ts = [0]
    loop = VoiceLoop(
        vad=EnergyVad(),
        stt_service=_stt_service(),
        llm=llm,
        tts=tts,
        clock=lambda: ts[0],
    )
    loop.set_emit(events.append)
    await loop.start_question(question_id="q1", question="Tell me about caching.")
    for _ in range(6):
        ts[0] += 20
        await loop.on_audio(LOUD, ts[0])
    # No partials in this fake STT, so endpointing waits its 2.5 s cap after the
    # 800 ms VAD hangover: feed 4 s of silence to reach the decision.
    for _ in range(200):
        ts[0] += 20
        await loop.on_audio(QUIET, ts[0])

    deadline = asyncio.get_event_loop().time() + timeout_s
    while asyncio.get_event_loop().time() < deadline:
        if any(event.get("type") == "turn_complete" for event in events):
            break
        await asyncio.sleep(0.01)
    await loop.aclose()
    return events


def _assert_turn_completed(events):
    types = [event.get("type") for event in events]
    assert "turn_complete" in types, f"turn hung; events={types}"


def test_llm_error_still_completes_the_turn():
    events = asyncio.run(_run_turn(llm=FailingLLM(), tts=WorkingTTS()))
    _assert_turn_completed(events)


def test_tts_with_zero_audio_still_completes_the_turn():
    events = asyncio.run(_run_turn(llm=_ok_llm(), tts=SilentTTS()))
    _assert_turn_completed(events)


def test_tts_exception_still_completes_the_turn():
    events = asyncio.run(_run_turn(llm=_ok_llm(), tts=ExplodingTTS()))
    _assert_turn_completed(events)


class _OkLLM:
    async def stream(self, system, user):
        yield '{"interviewer_line": "Nice, the LRU choice makes sense.", "decision": "PASS", "relevance": 7, "depth": 6, "correctness": 8}'

    async def complete(self, system, user):
        return ""


def _ok_llm():
    return _OkLLM()
