"""Stage-wise latency for real interview turns, measured on ONE monotonic clock.

Pipeline under test (same adapters as agent_runtime.main):
    energy VAD -> batch STT (Groq) -> Gemini SSE -> sentence chunker -> Edge TTS

Why energy VAD: the product Silero wrapper is measured separately by run_vad
(it never detects speech), so using it here would only measure silence.

Marks per turn (all ``time.perf_counter``):
    speech_end       last frame of the candidate clip (ground truth, not VAD)
    vad_endpoint     turn state reached STT_FINALIZING
    stt_final        final transcript event
    llm_ttft         first LLM delta
    tts_ttfb         first TTS PCM chunk
    first_audio      first audio_out event on the wire
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time

from eval.common import (
    FRAME_BYTES,
    SAMPLE_RATE,
    Budget,
    backend_syspath,
    frames,
    load_env,
    now,
    read_wav,
    summarize,
)
from eval import fixtures

QUESTIONS = [
    "Tell me about a production system you built and the hardest bug you fixed.",
    "How would you design a rate limiter for a public API that must stay consistent across 20 servers?",
    "Walk me through how you would debug a service whose p99 latency doubled after a deploy.",
]


class _Clock:
    def __init__(self) -> None:
        self.marks: dict[str, float] = {}

    def mark(self, name: str) -> None:
        self.marks.setdefault(name, now())

    def reset(self) -> None:
        self.marks = {}


class _Calls:
    """Raw per-provider-call log: duration, provider, ok/error, no aggregation."""

    def __init__(self) -> None:
        self.entries: list[dict] = []

    def add(self, kind: str, started: float, *, ok: bool, provider: str = "", error: str = "", detail: dict | None = None) -> None:
        self.entries.append({
            "kind": kind,
            "started_at_s": round(started, 4),
            "duration_ms": round((now() - started) * 1000.0, 2),
            "ok": ok,
            "provider": provider,
            "error": error,
            **(detail or {}),
        })

    def reset(self) -> None:
        self.entries = []


class RecordingLLM:
    def __init__(self, inner, clock: _Clock, calls: _Calls):
        self._inner = inner
        self._clock = clock
        self._calls = calls

    async def stream(self, system: str, user: str):
        started = now()
        ok, error = False, ""
        chunks = 0
        try:
            async for delta in self._inner.stream(system, user):
                self._clock.mark("llm_ttft")
                chunks += 1
                yield delta
            ok = True
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            self._calls.add(
                "llm", started, ok=ok, provider=str(getattr(self._inner, "provider", "")),
                error=error, detail={"chunks": chunks, "model": str(getattr(self._inner, "_model", ""))},
            )

    async def complete(self, system: str, user: str):
        return await self._inner.complete(system, user)

    def __getattr__(self, name):
        return getattr(self._inner, name)


class RecordingTTS:
    name = "recording-tts"

    def __init__(self, inner, clock: _Clock, calls: _Calls):
        self._inner = inner
        self._clock = clock
        self._calls = calls

    async def stream(self, text: str, *, cancel):
        started = now()
        ok, error = False, ""
        chunks = 0
        try:
            async for pcm in self._inner.stream(text, cancel=cancel):
                self._clock.mark("tts_ttfb")
                chunks += 1
                yield pcm
            ok = True
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            self._calls.add(
                "tts", started, ok=ok, provider=str(getattr(self._inner, "last_provider", "") or ""),
                error=error, detail={"chunks": chunks, "chars": len(text), "cancelled": bool(cancel.is_set())},
            )

    def __getattr__(self, name):
        return getattr(self._inner, name)


class StubLLM:
    async def stream(self, system: str, user: str):
        for piece in ('{"interviewer_line": "', "Got it - that is a reasonable ", 'approach.", "relevance": 6}'):
            await asyncio.sleep(0.01)
            yield piece

    async def complete(self, system: str, user: str) -> str:
        return "".join([piece async for piece in self.stream(system, user)])

    def set_turn_context(self, signals):
        return None


class StubTTS:
    name = "stub-tts"

    async def stream(self, text: str, *, cancel):
        for _ in range(5):
            if cancel.is_set():
                return
            await asyncio.sleep(0.01)
            yield b"\x00\x00" * 320

    def set_language(self, language):
        return None

    def prefer_free(self):
        return None


class StubSTT:
    provider = "stub"

    def __init__(self):
        self._frames: list[bytes] = []

    async def send(self, pcm: bytes) -> None:
        self._frames.append(pcm)

    async def finish(self) -> str:
        return "This is a stub transcript for harness validation only."

    async def cancel(self) -> None:
        self._frames.clear()


async def _stub_stt_factory(language=None):
    return StubSTT()


def _fixture_audio(mode: str):
    if mode == "real":
        manifest = fixtures.ensure()
        entries = fixtures.speech_bearing(manifest)
        if not entries:
            raise SystemExit("no speech fixtures; run: python -m eval.fixtures")
        return [(entry["id"], read_wav(fixtures.fixture_path(entry["id"]))[0]) for entry in entries]
    # Stub mode must not depend on network fixtures: a deterministic tone is fine
    # because it is NOT a quality measurement.
    import math
    import struct

    samples = b"".join(
        struct.pack("<h", int(6000 * math.sin(2 * math.pi * 220 * i / SAMPLE_RATE)))
        for i in range(SAMPLE_RATE)
    )
    return [("stub_tone", samples)]


async def run(*, turns: int, mode: str, budget: Budget, realtime: bool = False, vad_engine: str = "energy", fixture: str | None = None) -> dict:
    """realtime=True paces audio frames at 20 ms so the measured wall-clock
    latency includes the VAD/endpointing wait exactly as a candidate feels it.
    realtime=False fast-forwards audio and measures the provider stages only
    (vad_endpoint is then reported in stream time)."""
    pace = 0.02 if realtime else 0.0
    load_env()
    backend_syspath()
    from agent_runtime.llm import GeminiStreamingLLM
    from agent_runtime.stt import STTService
    from agent_runtime.tts import CachedTTSAdapter, EdgeTTSAdapter, FallbackTTSAdapter
    from agent_runtime.vad import create_vad
    from agent_runtime.voice_loop import VoiceLoop

    clock = _Clock()
    calls = _Calls()
    clips = _fixture_audio(mode)
    if fixture:
        wanted = {item.strip() for item in fixture.split(",") if item.strip()}
        clips = [clip for clip in clips if clip[0] in wanted]
        if not clips:
            raise SystemExit(f"fixture not found: {fixture}")

    if mode == "real":
        from agent_runtime.stt import BatchFallbackSTT

        async def batch_factory(language=None):
            return BatchFallbackSTT(language=language or "en")

        stt_service = STTService(batch_factory, batch_factory)
        model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
        llm = RecordingLLM(
            GeminiStreamingLLM((os.environ.get("GEMINI_API_KEY") or "").strip(), model=model),
            clock, calls,
        )
        tts = RecordingTTS(
            CachedTTSAdapter(FallbackTTSAdapter([EdgeTTSAdapter("en-US-AvaNeural")])), clock, calls
        )
        # Time the STT finish() call itself (provider + fallback switch).
        original_open = stt_service.open

        async def open_recorded(on_partial=None, language=None):
            stream = await original_open(on_partial, language)
            original_finish = stream.finish

            async def finish_recorded():
                started = now()
                ok, error = False, ""
                text, provider = "", ""
                try:
                    text, provider = await original_finish()
                    ok = True
                    return text, provider
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    raise
                finally:
                    calls.add(
                        "stt", started, ok=ok, provider=str(provider or getattr(stream, "provider", "")),
                        error=error, detail={"chars": len(text or "")},
                    )

            stream.finish = finish_recorded
            return stream

        stt_service.open = open_recorded  # type: ignore[method-assign]
    else:
        stt_service = STTService(_stub_stt_factory, _stub_stt_factory)
        llm = RecordingLLM(StubLLM(), clock, calls)
        tts = RecordingTTS(StubTTS(), clock, calls)

    events: list[dict] = []

    def emit(event: dict) -> None:
        if event.get("type") == "audio_out":
            clock.mark("first_audio")
        if event.get("type") == "final_transcript":
            clock.mark("stt_final")
        events.append(event)

    from eval.common import BACKEND

    silero_model = BACKEND / "models" / "silero_vad.onnx"
    engine = vad_engine
    if engine == "silero" and not silero_model.exists():
        engine = "energy"
    loop = VoiceLoop(
        vad=create_vad(engine, model_path=silero_model if engine == "silero" else None),
        stt_service=stt_service,
        llm=llm,
        tts=tts,
        session_budget_inr=100.0,
    )
    loop.set_emit(emit)

    # Mark the endpoint decision at the exact tick that finalises STT: the
    # state has already moved on by the time on_audio() returns.
    from agent_runtime.turn import TurnAction

    original_tick = loop.turn.tick

    def marked_tick(*args, **kwargs):
        produced = original_tick(*args, **kwargs)
        if any(event.action is TurnAction.FINALIZE_STT for event in produced):
            clock.mark("vad_endpoint")
        return produced

    loop.turn.tick = marked_tick  # type: ignore[method-assign]

    per_turn: list[dict] = []
    failures: list[dict] = []
    for index in range(turns):
        fixture_id, pcm = clips[index % len(clips)]
        clock.reset()
        calls.reset()
        await loop.start_question(question_id=f"q{index + 1}", question=QUESTIONS[index % len(QUESTIONS)])
        ts = 0
        for frame in frames(pcm):
            ts += 20
            await loop.on_audio(frame, ts)
            await asyncio.sleep(pace if pace else 0)
        clock.mark("speech_end")
        ts_speech_end = ts
        endpoint_ts = None
        for _ in range(400):  # up to 8 s of trailing silence for endpointing
            ts += 20
            await loop.on_audio(b"\x00\x00" * 320, ts)
            await asyncio.sleep(pace if pace else 0)
            if clock.marks.get("vad_endpoint"):
                endpoint_ts = ts
                break

        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if any(event.get("type") == "turn_complete" for event in events):
                break
            await asyncio.sleep(0.02)
        completed = [event for event in events if event.get("type") == "turn_complete"]
        events.clear()
        if not completed:
            failures.append({
                "turn": index + 1,
                "fixture": fixture_id,
                "reason": "turn_complete not received within 90 s",
                "final_turn_state": loop.turn.state.value,
                "provider_calls": list(calls.entries),
                "events": [event.get("type") for event in events],
            })
            continue
        metrics = completed[-1].get("metrics") or {}
        marks = clock.marks
        row = {
            "turn": index + 1,
            "fixture": fixture_id,
            # Stream time, not wall clock: the harness fast-forwards silence, so
            # the candidate-experienced endpoint delay is (ts_endpoint - ts_end).
            "vad_endpoint_ms": (endpoint_ts - ts_speech_end) if endpoint_ts is not None else None,
            "stt_final_ms": round((marks["stt_final"] - marks["speech_end"]) * 1000, 2) if "stt_final" in marks else None,
            "llm_ttft_ms": round((marks["llm_ttft"] - marks["speech_end"]) * 1000, 2) if "llm_ttft" in marks else None,
            "tts_ttfb_ms": round((marks["tts_ttfb"] - marks["speech_end"]) * 1000, 2) if "tts_ttfb" in marks else None,
            "first_audio_ms": round((marks["first_audio"] - marks["speech_end"]) * 1000, 2) if "first_audio" in marks else None,
            "turn_total_ms": metrics.get("turn_total_ms"),
            "cost_inr": metrics.get("cost_inr"),
            "marks_ms_from_speech_end": {
                name: round((value - marks["speech_end"]) * 1000, 2) for name, value in marks.items()
            },
            "provider_calls": list(calls.entries),
        }
        per_turn.append(row)
        if mode == "real":
            budget.charge(float(metrics.get("cost_inr") or 0.0), f"turn {index + 1}")

    await loop.aclose()
    stages = ("vad_endpoint_ms", "stt_final_ms", "llm_ttft_ms", "tts_ttfb_ms", "first_audio_ms", "turn_total_ms")
    summary = {
        stage: summarize([row[stage] for row in per_turn if isinstance(row.get(stage), (int, float))])
        for stage in stages
    }
    table = [["turn", "fixture", *stages, "cost INR"]]
    for row in per_turn:
        table.append([
            row["turn"], row["fixture"],
            *[row[stage] if row[stage] is not None else "-" for stage in stages],
            row["cost_inr"],
        ])

    provider_calls = [entry for row in per_turn for entry in row["provider_calls"]]
    provider_summary: dict[str, dict] = {}
    for kind in ("stt", "llm", "tts"):
        entries = [entry for entry in provider_calls if entry["kind"] == kind]
        durations = [entry["duration_ms"] for entry in entries]
        provider_summary[kind] = {
            "calls": len(entries),
            "ok": sum(1 for entry in entries if entry["ok"]),
            "errors": [
                {"provider": entry["provider"], "error": entry["error"]}
                for entry in entries if not entry["ok"]
            ],
            "providers": sorted({entry["provider"] for entry in entries if entry["provider"]}),
            "duration_ms": summarize(durations),
        }

    return {
        "mode": mode,
        "realtime": realtime,
        "vad_engine": engine,
        "turns_requested": turns,
        "turns_completed": len(per_turn),
        "failures": failures,
        "summary": summary,
        "provider_summary": provider_summary,
        "provider_calls": provider_calls,
        "budget": budget.snapshot(),
        "table": table,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=int, default=30)
    parser.add_argument("--mode", choices=("real", "stub"), default="real")
    parser.add_argument("--budget-inr", type=float, default=25.0)
    parser.add_argument("--realtime", action="store_true", help="pace audio at 20 ms like a real call")
    parser.add_argument("--vad-engine", choices=("silero", "energy"), default="silero")
    parser.add_argument("--fixture", help="run only this fixture id (repeated)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    budget = Budget(limit_inr=args.budget_inr)
    payload = asyncio.run(
        run(
            turns=args.turns,
            mode=args.mode,
            budget=budget,
            realtime=args.realtime,
            vad_engine=args.vad_engine,
            fixture=args.fixture,
        )
    )
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(json.dumps({k: v for k, v in payload.items() if k != "table"}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
