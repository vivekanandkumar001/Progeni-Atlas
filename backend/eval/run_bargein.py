"""Barge-in check with real audio and real TTS.

The agent is speaking through the real Edge-TTS adapter (output paced to
playback speed). We then feed the candidate track of an interruption fixture
at real time (20 ms frames) and measure:

    cancel_latency_ms   first interruption frame -> ``cancel_audio`` event
    frames_after_cancel audio_out frames emitted after cancellation
    stt_frames_after    frames forwarded to the (new) STT stream
    state               turn state right after the interruption

Pass criteria: ``cancel_audio`` observed, 0 audio frames after cancellation
(within a 500 ms observation window), turn state INTERRUPTED or
CANDIDATE_SPEAKING.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time

from eval.common import backend_syspath, frames, load_env, now, read_wav
from eval import fixtures

QUESTION = "Tell me about a production system you built and the hardest bug you fixed."


class PacedTTS:
    """Real TTS, paced like playback so the speaking window is realistic."""

    name = "paced-edge"

    def __init__(self, inner, state: dict):
        self._inner = inner
        self._state = state

    async def stream(self, text: str, *, cancel):
        async for pcm in self._inner.stream(text, cancel=cancel):
            if cancel.is_set():
                self._state["chunks_after_cancel"] += 1
                return
            self._state["tts_chunks"] += 1
            yield pcm
            await asyncio.sleep(len(pcm) / 32.0 / 1000.0)  # 32 bytes per ms

    def __getattr__(self, name):
        return getattr(self._inner, name)


async def one_run(run_index: int, candidate_id: str, offset_s: float, vad_engine: str) -> dict:
    backend_syspath()
    from agent_runtime.llm import GeminiStreamingLLM
    from agent_runtime.stt import BatchFallbackSTT, STTService
    from agent_runtime.tts import CachedTTSAdapter, EdgeTTSAdapter, FallbackTTSAdapter
    from agent_runtime.vad import create_vad
    from agent_runtime.voice_loop import VoiceLoop

    state = {
        "tts_chunks": 0, "chunks_after_cancel": 0, "stt_frames_after": 0,
        "interrupted": False, "audio_count": 0, "audio_at_cancel": None,
    }
    marks: dict[str, float] = {}

    def emit(event: dict) -> None:
        kind = event.get("type")
        if kind == "audio_out":
            state["audio_count"] += 1
            marks.setdefault("last_audio", now())
        if kind == "cancel_audio" and "cancel_audio_seen" not in marks:
            marks["cancel_audio_seen"] = now()
            state["audio_at_cancel"] = state["audio_count"]
            marks["state_at_cancel"] = loop.turn.state.value
        if kind == "state" and event.get("state") in ("INTERRUPTED", "CANDIDATE_SPEAKING"):
            marks.setdefault("interrupted_state", now())

    async def batch_factory(language=None):
        return BatchFallbackSTT(language=language or "en")

    stt_service = STTService(batch_factory, batch_factory)
    original_open = stt_service.open

    async def open_counted(on_partial=None, language=None):
        stream = await original_open(on_partial, language)
        original_send = stream.send

        async def send_counted(pcm):
            if state["interrupted"]:
                state["stt_frames_after"] += 1
            await original_send(pcm)

        stream.send = send_counted
        return stream

    stt_service.open = open_counted  # type: ignore[method-assign]

    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    from eval.common import BACKEND

    silero_model = BACKEND / "models" / "silero_vad.onnx"
    engine = vad_engine
    if engine == "silero" and not silero_model.exists():
        engine = "energy"
    loop = VoiceLoop(
        vad=create_vad(engine, model_path=silero_model if engine == "silero" else None),
        stt_service=stt_service,
        llm=GeminiStreamingLLM((os.environ.get("GEMINI_API_KEY") or "").strip(), model=model),
        tts=PacedTTS(CachedTTSAdapter(FallbackTTSAdapter([EdgeTTSAdapter("en-US-AvaNeural")])), state),
        session_budget_inr=100.0,
    )
    loop.set_emit(emit)
    await loop.start_question(question_id="barge-q", question=QUESTION)

    # 1) The candidate answers first (real human speech) so the agent starts replying.
    answer_pcm, _ = read_wav(fixtures.fixture_path("en_us_m_pittsburgh"))
    ts = 0
    for frame in frames(answer_pcm):
        ts += 20
        await loop.on_audio(frame, ts)
        await asyncio.sleep(0)

    # 2) Wait until the agent is audibly speaking (first audio_out) while
    #    keeping the turn fed with silence frames on the audio clock.
    deadline = time.monotonic() + 90
    while "last_audio" not in marks and time.monotonic() < deadline:
        ts += 20
        await loop.on_audio(b"\x00\x00" * 320, ts)
        await asyncio.sleep(0.02)
    if "last_audio" not in marks:
        return {"run": run_index, "candidate": candidate_id, "error": "agent never produced audio before timeout"}

    candidate, _ = read_wav(fixtures.fixture_path(candidate_id))
    offset = int(float(offset_s) * 16_000) * 2
    candidate = candidate[offset:]
    state["interrupted"] = True
    marks["interrupt_start"] = now()
    for frame in frames(candidate):
        if "cancel_audio_seen" in marks and now() - marks["cancel_audio_seen"] > 0.5:
            break
        ts += 20
        await loop.on_audio(frame, ts)
        await asyncio.sleep(0.02)  # real time, like a real candidate speaking

    # Give any in-flight TTS a moment to try to resume.
    for _ in range(25):
        await asyncio.sleep(0.02)

    result = {
        "run": run_index,
        "candidate": candidate_id,
        "offset_s": offset_s,
        "vad_engine": engine,
        "cancel_audio": "cancel_audio_seen" in marks,
        "cancel_latency_ms": round((marks["cancel_audio_seen"] - marks["interrupt_start"]) * 1000, 2) if "cancel_audio_seen" in marks else None,
        "audio_frames_after_cancel": (
            state["audio_count"] - state["audio_at_cancel"]
            if state["audio_at_cancel"] is not None else None
        ),
        "tts_chunks_after_cancel": state["chunks_after_cancel"],
        "stt_frames_after": state["stt_frames_after"],
        "state_at_cancel": marks.get("state_at_cancel"),
        "state_after": loop.turn.state.value,
        "pass": (
            "cancel_audio_seen" in marks
            and state["chunks_after_cancel"] == 0
            and state["audio_count"] == state["audio_at_cancel"]
            and marks.get("state_at_cancel") in ("INTERRUPTED", "CANDIDATE_SPEAKING")
        ),
    }
    await loop.aclose()
    return result


async def run(*, runs: int = 20, vad_engine: str = "silero") -> dict:
    load_env()
    manifest = fixtures.ensure()
    entries = fixtures.speech_bearing(manifest)
    if not entries:
        raise SystemExit("no speech fixtures; run: python -m eval.fixtures")
    # One interruption per run: real human candidate audio over real TTS.
    # Offsets vary so the interruption does not always land at the same point.
    plan = [
        (entries[index % len(entries)]["id"], (2.0 + (index % 4) * 0.5))
        for index in range(runs)
    ]
    rows = []
    for index, (candidate_id, offset_s) in enumerate(plan):
        rows.append(await one_run(index + 1, candidate_id, offset_s, vad_engine))
    latencies = [row["cancel_latency_ms"] for row in rows if isinstance(row.get("cancel_latency_ms"), (int, float))]
    table = [["run", "candidate", "offset s", "cancel audio", "cancel latency ms", "chunks after cancel", "STT frames after", "pass"]]
    for row in rows:
        table.append([
            row.get("run"), row.get("candidate"), row.get("offset_s"), row.get("cancel_audio"),
            row.get("cancel_latency_ms"), row.get("tts_chunks_after_cancel"),
            row.get("stt_frames_after"), row.get("pass"),
        ])
    return {
        "vad_engine": rows[0].get("vad_engine") if rows else vad_engine,
        "runs_requested": runs,
        "pass_count": sum(1 for row in rows if row.get("pass")),
        "cancel_latency_ms": {
            "n": len(latencies),
            "p50": round(sorted(latencies)[len(latencies) // 2], 2) if latencies else None,
            "p95": round(sorted(latencies)[int(round(0.95 * (len(latencies) - 1)))], 2) if latencies else None,
            "min": round(min(latencies), 2) if latencies else None,
            "max": round(max(latencies), 2) if latencies else None,
        },
        "runs": rows,
        "table": table,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--vad-engine", choices=("silero", "energy"), default="silero")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    payload = asyncio.run(run(runs=args.runs, vad_engine=args.vad_engine))
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(json.dumps({"runs": payload["runs"]}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
