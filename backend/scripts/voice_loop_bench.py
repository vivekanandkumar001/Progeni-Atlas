"""Replay a WAV answer through the voice loop and print per-stage latency.

Usage (from backend/, with provider keys in .env)::

    venv/Scripts/python.exe scripts/voice_loop_bench.py answer.wav \
        --question "Tell me about a system you designed."

The WAV must be mono 16-bit (any sample rate; it is resampled to 16 kHz).
Without provider keys the loop still runs but exercises fallbacks - the printed
metrics are then NOT representative of production latency.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import wave
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND / ".env")

from agent_runtime.config import load_config  # noqa: E402
from agent_runtime.main import _build_voice_loop_factory  # noqa: E402
from agent_runtime.metrics import summarize  # noqa: E402
from agent_runtime.tts import resample_pcm16  # noqa: E402

FRAME_BYTES = 640


async def run(wav_path: Path, question: str, timeout_s: float) -> dict:
    with wave.open(str(wav_path), "rb") as handle:
        if handle.getsampwidth() != 2:
            raise SystemExit("only 16-bit WAV is supported")
        channels = handle.getnchannels()
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    if channels > 1:
        raise SystemExit("only mono WAV is supported")
    pcm = resample_pcm16(raw, rate, 16_000)

    os.environ.setdefault("AGENT_VOICE_LOOP", "true")
    config = load_config()
    factory = _build_voice_loop_factory(config)
    if factory is None:
        raise SystemExit("voice loop factory unavailable")

    events: list[dict] = []
    loop = factory("bench-session")
    loop.set_emit(events.append)
    await loop.start_question(question_id="bench-q", question=question)

    ts = 0
    for offset in range(0, len(pcm), FRAME_BYTES):
        ts += 20
        await loop.on_audio(pcm[offset:offset + FRAME_BYTES], ts)
        await asyncio.sleep(0)
    # trailing silence so endpointing can finalize
    for _ in range(250):
        ts += 20
        await loop.on_audio(b"\x00\x00" * 320, ts)
        await asyncio.sleep(0)

    deadline = asyncio.get_event_loop().time() + timeout_s
    while asyncio.get_event_loop().time() < deadline:
        if any(event.get("type") == "turn_complete" for event in events):
            break
        await asyncio.sleep(0.05)

    await loop.aclose()
    samples = [event["metrics"] for event in events if event.get("type") == "turn_complete"]
    return summarize(samples)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("wav", type=Path)
    parser.add_argument("--question", default="Tell me about a system you designed.")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(run(args.wav, args.question, args.timeout)), indent=2))


if __name__ == "__main__":
    main()
