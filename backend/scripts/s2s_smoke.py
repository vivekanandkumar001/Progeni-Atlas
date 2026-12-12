"""Live speech-to-speech smoke test through the real codec/session layer.

Usage (from the repo root)::

    backend/venv/Scripts/python.exe backend/scripts/s2s_smoke.py --provider gemini
    backend/venv/Scripts/python.exe backend/scripts/s2s_smoke.py --provider openai

Reads GEMINI_API_KEY / OPENAI_API_KEY from the environment or backend/.env.
Never prints key material. Exit 0 only when the provider completes a turn with
audio or a transcript.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND / ".env")

from agent_runtime.s2s import (  # noqa: E402
    GeminiLiveCodec,
    OpenAIRealtimeCodec,
    gemini_text_message,
    open_realtime_session,
)

PROMPT = "Say hello in one short sentence."


class WSConnection:
    def __init__(self, ws):
        self.ws = ws

    async def send_text(self, text: str) -> None:
        await self.ws.send(text)

    async def recv(self):
        return await self.ws.recv()

    async def close(self) -> None:
        await self.ws.close()


class WSTransport:
    async def connect(self, url: str, headers: dict[str, str]):
        import websockets

        ws = await websockets.connect(url, additional_headers=headers or {}, max_size=None)
        return WSConnection(ws)


def _clean(message: str, key: str) -> str:
    return str(message).replace(key, "***")[:240] if key else str(message)[:240]


async def run(provider: str) -> int:
    if provider == "gemini":
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API")
        codec = GeminiLiveCodec()
    else:
        key = os.environ.get("OPENAI_API_KEY")
        codec = OpenAIRealtimeCodec()
    if not key:
        print(f"{provider}: no key configured")
        return 2

    try:
        session = await open_realtime_session(
            codec,
            key,
            WSTransport(),
            instructions="You are a concise interviewer. Reply in one short sentence.",
        )
    except Exception as exc:  # live provider errors must not leak the key
        print(f"{provider}: connect failed: {type(exc).__name__}: {_clean(str(exc), key)}")
        return 1

    audio_bytes = 0
    transcript: list[str] = []
    try:
        if provider == "gemini":
            await session.connection.send_text(json.dumps(gemini_text_message(PROMPT)))
        else:
            await session.connection.send_text(json.dumps({
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": PROMPT}],
                },
            }))
            await session.connection.send_text(json.dumps({"type": "response.create"}))

        for _ in range(80):
            events = await asyncio.wait_for(session.receive(), timeout=30)
            for event in events:
                kind = event.get("type")
                if kind == "audio_out":
                    audio_bytes += len(event.get("pcm") or b"")
                elif kind == "transcript":
                    transcript.append(str(event.get("text") or ""))
                elif kind == "error":
                    print(f"{provider}: provider error: {event.get('message')}")
                    return 1
                elif kind == "turn_complete":
                    spoken = "".join(transcript)[:300]
                    print(f"{provider}: audio_bytes={audio_bytes} transcript={spoken!r}")
                    return 0 if (audio_bytes or spoken) else 1
        print(f"{provider}: timeout audio_bytes={audio_bytes} transcript={''.join(transcript)[:300]!r}")
        return 1
    finally:
        await session.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("gemini", "openai"), default="gemini")
    return asyncio.run(run(parser.parse_args().provider))


if __name__ == "__main__":
    sys.exit(main())
