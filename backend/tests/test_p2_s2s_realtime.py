"""P2 premium S2S: provider codecs over an injectable transport (no network)."""
import asyncio
import base64
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.s2s import (  # noqa: E402
    GeminiLiveCodec,
    OpenAIRealtimeCodec,
    RealtimeS2SSession,
    gemini_audio_message,
    gemini_setup_message,
    open_realtime_session,
    openai_audio_append,
    openai_session_update,
    parse_gemini_message,
    parse_openai_message,
)


class FakeConnection:
    def __init__(self, incoming):
        self.sent = []
        self.incoming = list(incoming)
        self.closed = False

    async def send_text(self, text):
        self.sent.append(json.loads(text))

    async def recv(self):
        return self.incoming.pop(0)

    async def close(self):
        self.closed = True


class FakeTransport:
    def __init__(self, connection):
        self.connection = connection
        self.args = None

    async def connect(self, url, headers):
        self.args = (url, headers)
        return self.connection


def test_gemini_codec_setup_audio_and_events():
    async def run():
        incoming = [json.dumps({
            "serverContent": {
                "modelTurn": {"parts": [{
                    "inlineData": {
                        "mimeType": "audio/pcm;rate=24000",
                        "data": base64.b64encode(b"abc").decode(),
                    }
                }]},
                "outputTranscription": {"text": "nice answer"},
                "turnComplete": True,
            }
        })]
        connection = FakeConnection(incoming)
        transport = FakeTransport(connection)
        session = await open_realtime_session(
            GeminiLiveCodec(model="gemini-test", voice="Aoede"),
            "secret-key",
            transport,
            instructions="Be brief.",
        )

        assert transport.args[0].endswith("?key=secret-key")
        assert connection.sent[0]["setup"]["model"] == "models/gemini-test"
        assert connection.sent[0]["setup"]["systemInstruction"]["parts"][0]["text"] == "Be brief."

        await session.send_audio(b"\x00\x01" * 320)
        sent_audio = connection.sent[1]["realtimeInput"]["audio"]
        assert sent_audio["data"] == base64.b64encode(b"\x00\x01" * 320).decode()
        assert sent_audio["mimeType"] == "audio/pcm;rate=16000"

        events = await session.receive()
        assert {"type": "audio_out", "pcm": b"abc", "mime": "audio/pcm;rate=24000"} in events
        assert {"type": "transcript", "role": "interviewer", "text": "nice answer"} in events
        assert {"type": "turn_complete"} in events

        await session.close()
        assert connection.closed is True

    asyncio.run(run())


def test_openai_codec_headers_setup_and_events():
    async def run():
        incoming = [json.dumps({
            "type": "response.audio.delta",
            "delta": base64.b64encode(b"xyz").decode(),
        })]
        connection = FakeConnection(incoming)
        transport = FakeTransport(connection)
        session = await open_realtime_session(
            OpenAIRealtimeCodec(model="gpt-realtime", voice="shimmer"),
            "secret-key",
            transport,
            instructions="Interview well.",
        )

        assert transport.args[0].endswith("?model=gpt-realtime")
        assert transport.args[1]["Authorization"] == "Bearer secret-key"
        assert connection.sent[0]["type"] == "session.update"
        assert connection.sent[0]["session"]["instructions"] == "Interview well."

        await session.send_audio(b"1234")
        assert connection.sent[1] == {
            "type": "input_audio_buffer.append",
            "audio": base64.b64encode(b"1234").decode(),
        }
        assert await session.receive() == [{"type": "audio_out", "pcm": b"xyz"}]

    asyncio.run(run())


def test_parsers_are_total_and_ignore_unknown_messages():
    assert parse_gemini_message(None) == []
    assert parse_gemini_message({}) == []
    # setupComplete is an empty object on the wire: key presence, not truthiness.
    assert parse_gemini_message({"setupComplete": {}}) == [{"type": "setup_complete"}]
    assert parse_gemini_message({"serverContent": {"inputTranscription": {"text": "hi"}}}) == [
        {"type": "transcript", "role": "candidate", "text": "hi"}
    ]
    assert parse_openai_message({"type": "response.done"}) == [{"type": "turn_complete"}]
    assert parse_openai_message({"type": "error", "error": {"message": "nope"}}) == [
        {"type": "error", "message": "nope"}
    ]
    assert parse_openai_message({"type": "unknown.event"}) == []


def test_message_builders_are_pure():
    setup = gemini_setup_message(model="models/gemini-x", voice="Kore")
    assert setup["setup"]["model"] == "models/gemini-x"
    assert setup["setup"]["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Kore"
    assert gemini_audio_message(b"\x00\x00")["realtimeInput"]["audio"]["mimeType"] == "audio/pcm;rate=16000"
    update = openai_session_update(instructions="hello")
    assert update["type"] == "session.update"
    assert update["session"]["instructions"] == "hello"
    assert openai_audio_append(b"\x00\x00")["audio"] == base64.b64encode(b"\x00\x00").decode()


def test_session_ignores_malformed_provider_frames():
    async def run():
        connection = FakeConnection(["not json", json.dumps({"type": "response.done"})])
        session = RealtimeS2SSession(OpenAIRealtimeCodec(), connection)
        assert await session.receive() == []
        assert await session.receive() == [{"type": "turn_complete"}]

    asyncio.run(run())
