"""Premium ElevenLabs TTS adapter: request shape, PCM chunking, errors."""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime import tts as agent_tts  # noqa: E402


class FakeResponse:
    def __init__(self, status_code=200, content=b""):
        self.status_code = status_code
        self.content = content


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    async def post(self, url, params=None, headers=None, json=None):
        self.calls.append({"url": url, "params": params, "headers": headers, "json": json})
        return self.response


def test_elevenlabs_request_and_pcm_chunking():
    client = FakeClient(FakeResponse(content=b"\x00\x01" * 400))  # 800 bytes

    async def run():
        adapter = agent_tts.ElevenLabsTTSAdapter("key", "voice-1", client=client)
        adapter.set_language("hinglish")
        adapter.set_language("en")
        return [chunk async for chunk in adapter.stream("Hello there", cancel=asyncio.Event())]

    chunks = asyncio.run(run())
    assert b"".join(chunks) == b"\x00\x01" * 400
    assert [len(chunk) for chunk in chunks] == [640, 160]
    call = client.calls[0]
    assert call["url"] == "https://api.elevenlabs.io/v1/text-to-speech/voice-1"
    assert call["params"] == {"output_format": "pcm_16000"}
    assert call["headers"]["xi-api-key"] == "key"
    assert call["json"]["text"] == "Hello there"
    assert call["json"]["model_id"] == "eleven_multilingual_v2"


def test_elevenlabs_http_error_raises():
    client = FakeClient(FakeResponse(status_code=401, content=b""))

    async def run():
        adapter = agent_tts.ElevenLabsTTSAdapter("key", "voice-1", client=client)
        with pytest.raises(agent_tts.TTSUnavailable):
            _ = [chunk async for chunk in adapter.stream("hi", cancel=asyncio.Event())]

    asyncio.run(run())


def test_fallback_chain_can_drop_paid_tiers_on_budget():
    class NamedTTS:
        def __init__(self, name):
            self.name = name

        async def stream(self, text, *, cancel):
            yield self.name.encode()

    async def collect(adapter):
        return b"".join([chunk async for chunk in adapter.stream("hi", cancel=asyncio.Event())])

    async def run():
        adapter = agent_tts.FallbackTTSAdapter([NamedTTS("elevenlabs"), NamedTTS("edge")])
        assert await collect(adapter) == b"elevenlabs"
        adapter.prefer_free()
        assert await collect(adapter) == b"edge"

    asyncio.run(run())


def test_elevenlabs_cancel_stops_output_and_config_is_required():
    client = FakeClient(FakeResponse(content=b"\x00\x01" * 400))

    async def run():
        adapter = agent_tts.ElevenLabsTTSAdapter("key", "voice-1", client=client)
        cancel = asyncio.Event()
        cancel.set()
        return [chunk async for chunk in adapter.stream("hi", cancel=cancel)]

    assert asyncio.run(run()) == []
    with pytest.raises(ValueError):
        agent_tts.ElevenLabsTTSAdapter("", "voice-1")
    with pytest.raises(ValueError):
        agent_tts.ElevenLabsTTSAdapter("key", "")
