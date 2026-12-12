"""Azure official TTS adapter: SSML, voice routing, HTTP errors, PCM decode."""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime import tts as agent_tts  # noqa: E402


class FakeResponse:
    def __init__(self, status_code=200, content=b"mp3-bytes"):
        self.status_code = status_code
        self.content = content


class FakeClient:
    def __init__(self, response=None):
        self.calls = []
        self.response = response or FakeResponse()

    async def post(self, url, headers=None, content=None):
        self.calls.append({"url": url, "headers": headers, "content": content})
        return self.response


async def _fake_decode(chunks, *, cancel):
    async for _ in chunks:
        pass
    yield b"pcm-1"
    yield b"pcm-2"


def test_azure_adapter_builds_ssml_and_decodes_pcm(monkeypatch):
    monkeypatch.setattr(agent_tts, "ffmpeg_decode_mp3", _fake_decode)
    client = FakeClient()

    async def run():
        adapter = agent_tts.AzureTTSAdapter("key", "centralindia", client=client)
        cancel = asyncio.Event()
        return [chunk async for chunk in adapter.stream("Hello <team>", cancel=cancel)]

    assert asyncio.run(run()) == [b"pcm-1", b"pcm-2"]
    call = client.calls[0]
    assert call["url"] == "https://centralindia.tts.speech.microsoft.com/cognitiveservices/v1"
    assert call["headers"]["Ocp-Apim-Subscription-Key"] == "key"
    assert call["headers"]["Content-Type"] == "application/ssml+xml"
    assert b"Hello &lt;team&gt;" in call["content"]
    assert b"<voice name='en-US-AvaNeural'>" in call["content"]


def test_azure_adapter_rejects_http_errors(monkeypatch):
    monkeypatch.setattr(agent_tts, "ffmpeg_decode_mp3", _fake_decode)
    client = FakeClient(FakeResponse(status_code=429, content=b""))

    async def run():
        adapter = agent_tts.AzureTTSAdapter("key", "centralindia", client=client)
        with pytest.raises(agent_tts.TTSUnavailable):
            _ = [chunk async for chunk in adapter.stream("hi", cancel=asyncio.Event())]

    asyncio.run(run())


def test_azure_adapter_language_voices_and_required_config():
    adapter = agent_tts.AzureTTSAdapter("key", "region")
    adapter.set_language("hi")
    assert adapter._voice == "hi-IN-SwaraNeural"
    adapter.set_language("te")
    assert adapter._voice == "te-IN-ShrutiNeural"
    adapter.set_language("en")
    assert adapter._voice == "en-US-AvaNeural"

    with pytest.raises(ValueError):
        agent_tts.AzureTTSAdapter("", "region")
    with pytest.raises(ValueError):
        agent_tts.AzureTTSAdapter("key", "")
