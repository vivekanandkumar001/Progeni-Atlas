"""Synthetic WebSocket load test for the agent runtime.

Usage (from backend/, with the agent running and AGENT_ALLOW_INSECURE=true)::

    venv/Scripts/python.exe scripts/agent_load_test.py --sessions 10 --frames 30
"""
from __future__ import annotations

import argparse
import asyncio
import time

import websockets

HEADER_PREFIX = b"\x01\x01"  # kind=audio_in, version=1
PCM = b"\x00\x01" * 320


def frame(seq: int) -> bytes:
    ts = int(time.time() * 1000) & 0xFFFFFFFF
    return HEADER_PREFIX + seq.to_bytes(4, "big") + ts.to_bytes(4, "big") + PCM


async def run_session(base: str, index: int, frames: int, results: list, errors: list) -> None:
    url = f"{base}/ws/interview/load-{index}"
    try:
        async with websockets.connect(url) as ws:
            for _ in range(4):  # hello_ack, state, resume_token, replay
                await ws.recv()
            latencies = []
            for seq in range(frames):
                started = time.perf_counter()
                await ws.send(frame(seq))
                await ws.recv()  # echoed agent audio
                await ws.recv()  # ack JSON
                latencies.append((time.perf_counter() - started) * 1000)
            results.append(latencies)
    except Exception as exc:  # one failed session must not kill the run
        errors.append(f"session {index}: {exc}")


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(p / 100 * (len(ordered) - 1))))], 2)


async def main(args: argparse.Namespace) -> None:
    results: list[list[float]] = []
    errors: list[str] = []
    started = time.perf_counter()
    await asyncio.gather(*[
        run_session(args.url.rstrip("/"), index, args.frames, results, errors)
        for index in range(args.sessions)
    ])
    elapsed = time.perf_counter() - started
    flat = [value for row in results for value in row]
    print({
        "sessions": len(results),
        "errors": errors[:5],
        "frames": len(flat),
        "elapsed_s": round(elapsed, 2),
        "rtt_ms_p50": percentile(flat, 50),
        "rtt_ms_p95": percentile(flat, 95),
        "rtt_ms_p99": percentile(flat, 99),
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:8012")
    parser.add_argument("--sessions", type=int, default=10)
    parser.add_argument("--frames", type=int, default=30)
    asyncio.run(main(parser.parse_args()))
