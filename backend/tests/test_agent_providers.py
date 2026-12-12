"""Phase 3 - provider adapters (STT/LLM/TTS) with injected fakes.

No real API keys or network: Deepgram parsing, SSE parsing, WAV/resample and
fallback behavior are tested with fakes and httpx.MockTransport.
"""
import asyncio
import io
import os
import sys
import wave

import httpx
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.llm import (  # noqa: E402
    GeminiStreamingLLM,
    extract_gemini_text,
    parse_sse_events,
)
from agent_runtime.resilience import CircuitBreaker  # noqa: E402
from agent_runtime.stt import (  # noqa: E402
    BatchFallbackSTT,
    ResilientSTTStream,
    STTService,
    parse_deepgram_message,
    pcm16_to_wav,
)
from agent_runtime.tts import (  # noqa: E402
    FallbackTTSAdapter,
    VoicePolicyError,
    extract_inline_audio,
    pcm_duration_ms,
    resample_pcm16,
    validate_voice,
    wav_to_pcm16,
)


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------------ STT

def test_pcm16_to_wav_roundtrip():
    pcm = b"\x01\x00" * 320
    wav = pcm16_to_wav(pcm)
    with wave.open(io.BytesIO(wav), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getframerate() == 16_000
        assert handle.readframes(handle.getnframes()) == pcm


def test_parse_deepgram_message():
    partial = {"type": "Results", "is_final": False, "channel": {"alternatives": [{"transcript": "I built"}]}}
    final = {"type": "Results", "is_final": True, "channel": {"alternatives": [{"transcript": "I built a cache"}]}}
    assert parse_deepgram_message(partial)[0].kind == "partial"
    assert parse_deepgram_message(final)[0].text == "I built a cache"
    assert parse_deepgram_message({"type": "Metadata"}) == []
    assert parse_deepgram_message({"type": "Results", "channel": {"alternatives": [{"transcript": ""}]}}) == []


class FakeStream:
    def __init__(self, provider, *, text="final text", fail_finish=False):
        self.provider = provider
        self.text = text
        self.fail_finish = fail_finish
        self.sent = []
        self.cancelled = False

    async def send(self, pcm):
        self.sent.append(pcm)

    async def finish(self):
        if self.fail_finish:
            raise RuntimeError("stream exploded")
        return self.text

    async def cancel(self):
        self.cancelled = True


def test_resilient_stt_falls_back_to_batch_on_finish_failure():
    primary = FakeStream("deepgram", fail_finish=True)
    fallback = FakeStream("batch", text="batch transcript")
    breaker = CircuitBreaker("stt", failure_threshold=3)
    stream = ResilientSTTStream(primary, fallback, breaker)

    run(stream.send(b"\x00\x00" * 320))
    text, provider = run(stream.finish())

    assert text == "batch transcript"
    assert provider == "batch"
    assert fallback.sent  # buffered frame replayed into the fallback
    assert breaker.snapshot().failures == 1


def test_resilient_stt_success_records_success():
    primary = FakeStream("deepgram", text="primary transcript")
    fallback = FakeStream("batch")
    breaker = CircuitBreaker("stt")
    stream = ResilientSTTStream(primary, fallback, breaker)
    run(stream.send(b"\x00\x00" * 320))
    text, provider = run(stream.finish())
    assert (text, provider) == ("primary transcript", "deepgram")
    assert breaker.snapshot().failures == 0


def test_stt_service_breaker_open_uses_fallback_only():
    breaker = CircuitBreaker("stt", failure_threshold=1)
    breaker.record_failure()
    fallback = FakeStream("batch")
    opened = []

    async def primary_factory(on_partial):
        opened.append(True)
        return FakeStream("deepgram")

    async def fallback_factory():
        return fallback

    service = STTService(primary_factory, fallback_factory, breaker=breaker)
    stream = run(service.open())
    run(stream.send(b"\x00\x00" * 320))
    text, provider = run(stream.finish())
    assert opened == []
    assert (text, provider) == ("final text", "batch")
    assert len(fallback.sent) == 1  # never double-fed


def test_batch_fallback_uses_injected_transcriber():
    captured = {}

    def fake_transcribe(path, language="en"):
        captured["language"] = language
        with open(path, "rb") as handle:
            captured["header"] = handle.read(4)
        return ("hello world", "groq")

    stream = BatchFallbackSTT(fake_transcribe)
    run(stream.send(b"\x00\x00" * 320))
    assert run(stream.finish()) == "hello world"
    assert captured["language"] == "en"
    assert captured["header"] == b"RIFF"


# ------------------------------------------------------------------------ LLM

def test_parse_sse_events_and_extract():
    lines = [
        "",
        ": keep-alive",
        'data: {"candidates":[{"content":{"parts":[{"text":"Hel"}]}}]}',
        "data: [DONE]",
        "data: not-json",
    ]
    payloads = list(parse_sse_events(lines))
    assert len(payloads) == 1
    assert extract_gemini_text(payloads[0]) == "Hel"
    assert extract_gemini_text({}) == ""


def test_gemini_streaming_llm_with_mock_transport():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.read().decode("utf-8")
        body = (
            'data: {"candidates":[{"content":{"parts":[{"text":"Hel"}]}}]}\n\n'
            'data: {"candidates":[{"content":{"parts":[{"text":"lo"}]}}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    async def collect():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        llm = GeminiStreamingLLM("test-key", client=client)
        chunks = [chunk async for chunk in llm.stream("system prompt", "user prompt")]
        await client.aclose()
        return chunks

    chunks = run(collect())
    assert chunks == ["Hel", "lo"]
    assert "streamGenerateContent" in seen["url"]
    assert "system_instruction" in seen["body"]


# ------------------------------------------------------------------------ TTS

def test_validate_voice_enforces_female_allowlist():
    assert validate_voice("en-US-AvaNeural") == "en-US-AvaNeural"
    with pytest.raises(VoicePolicyError):
        validate_voice("en-US-GuyNeural")
    with pytest.raises(VoicePolicyError):
        validate_voice("")


def test_resample_pcm16_changes_length():
    pcm = b"\x00\x00" * 480  # 480 samples @24k = 20 ms
    out = resample_pcm16(pcm, 24_000, 16_000)
    assert len(out) == 320 * 2
    assert resample_pcm16(pcm, 24_000, 24_000) == pcm


def test_wav_to_pcm16_resamples_and_downmixes():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(24_000)
        handle.writeframes(b"\x00\x01" * 2 * 2400)  # 2400 stereo frames = 100 ms
    pcm = wav_to_pcm16(buf.getvalue())
    assert len(pcm) == 1600 * 2  # 100 ms at 16 kHz mono
    assert pcm_duration_ms(pcm) == 100


def test_extract_inline_audio():
    import base64

    payload = {"candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(b"wav-bytes").decode()}}]}}]}
    assert extract_inline_audio(payload) == b"wav-bytes"
    with pytest.raises(Exception):
        extract_inline_audio({"candidates": []})


class FakeTTS:
    def __init__(self, name, *, chunks=None, fail=False):
        self.name = name
        self.chunks = chunks or []
        self.fail = fail

    async def stream(self, text, *, cancel):
        if self.fail:
            raise RuntimeError(f"{self.name} down")
        for chunk in self.chunks:
            yield chunk


def test_fallback_tts_tries_next_provider_and_updates_breakers():
    failing = FakeTTS("bad", fail=True)
    working = FakeTTS("good", chunks=[b"a" * 640, b"b" * 640])
    breakers = [CircuitBreaker("tts:bad", failure_threshold=1), CircuitBreaker("tts:good")]

    async def collect():
        adapter = FallbackTTSAdapter([failing, working], breakers)
        cancel = asyncio.Event()
        return [chunk async for chunk in adapter.stream("hello", cancel=cancel)]

    chunks = run(collect())
    assert chunks == [b"a" * 640, b"b" * 640]
    assert breakers[0].snapshot().failures == 1
    assert breakers[1].snapshot().failures == 0
