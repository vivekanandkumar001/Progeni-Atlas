"""TTS failures must never leak provider exception text (or API keys) to clients."""
import asyncio
import logging

from agent_runtime.stt import STTService
from agent_runtime.vad import EnergyVad
from agent_runtime.voice_loop import VoiceLoop

SECRET_URL = "https://generativelanguage.googleapis.com/v1beta/models/tts:generateContent?key=AQ.SUPERSECRET123456"


class FailingTTS:
    name = "failing-tts"

    async def stream(self, text, *, cancel):
        raise RuntimeError(f"Client error '400 Bad Request' for url '{SECRET_URL}'")
        yield b""  # pragma: no cover - makes this an async generator


class FakeSTT:
    provider = "fake"

    async def send(self, pcm):
        pass

    async def finish(self):
        return ""

    async def cancel(self):
        pass


class FakeLLM:
    async def stream(self, system, user):
        yield "{}"

    async def complete(self, system, user):
        return "{}"


def _loop() -> VoiceLoop:
    async def factory(on_partial=None, language=None):
        return FakeSTT()

    return VoiceLoop(
        vad=EnergyVad(),
        stt_service=STTService(factory, factory),
        llm=FakeLLM(),
        tts=FailingTTS(),
    )


def test_speak_line_emits_only_safe_tts_error(caplog):
    caplog.set_level(logging.WARNING, logger="progeni_atlas.agent_voice_loop")
    events = []
    loop = _loop()
    loop.set_emit(events.append)

    asyncio.run(loop._speak_line("hello", loop.turn.turn_id))

    errors = [e for e in events if e.get("type") == "error"]
    assert len(errors) == 1
    assert errors[0] == {
        "type": "error",
        "code": "TTS_UNAVAILABLE",
        "retryable": True,
        "user_message": "Voice is temporarily unavailable.",
    }
    assert "SUPERSECRET" not in str(events)
    assert "SUPERSECRET" not in caplog.text
    assert "key=[redacted]" in caplog.text


def test_speak_fallback_emits_only_safe_tts_error():
    events = []
    loop = _loop()
    loop.set_emit(events.append)

    asyncio.run(loop._speak_fallback(loop.turn.turn_id))

    errors = [e for e in events if e.get("type") == "error"]
    assert errors and errors[0]["code"] == "TTS_UNAVAILABLE"
    assert "SUPERSECRET" not in str(events)
    # The failed fallback still ends the turn so the client can advance.
    assert any(e.get("type") == "turn_complete" for e in events)
