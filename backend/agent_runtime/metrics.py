"""Per-turn latency metrics for the voice loop.

Marks are monotonic milliseconds supplied by the caller, so the same object
works with the runtime clock and with deterministic tests.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TurnMetrics:
    turn_id: int
    started_ms: int
    marks: dict[str, int] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)

    def mark(self, name: str, ts_ms: int) -> None:
        """Record the first occurrence of a mark (later calls are ignored)."""
        self.marks.setdefault(name, int(ts_ms))

    def count(self, name: str, amount: int = 1) -> None:
        self.counters[name] = self.counters.get(name, 0) + int(amount)

    def since(self, start: str, end: str) -> int | None:
        if start not in self.marks or end not in self.marks:
            return None
        return self.marks[end] - self.marks[start]

    def summary(self) -> dict:
        return {
            "turn_id": self.turn_id,
            # VAD end itself, measured from the turn start.
            "vad_end_ms": (
                self.marks["speech_end"] - self.started_ms
                if "speech_end" in self.marks
                else None
            ),
            # VAD end -> final transcript (the STT stage the user feels).
            "stt_final_ms": self.since("speech_end", "stt_final"),
            "llm_ttft_ms": self.since("llm_request", "llm_first_token"),
            "tts_ttfb_ms": self.since("tts_request", "tts_first_byte"),
            # Question-speak path (B1): first audio out for the question itself.
            "question_tts_ttfb_ms": self.since("question_tts_request", "question_first_audio"),
            "question_first_audio_ms": self.since("question_ready", "question_first_audio"),
            # Server-side end of generation -> first audio frame on the wire.
            "e2e_ms": self.since("speech_end", "tts_first_byte"),
            # Client-confirmed playback: the number that matches what users hear.
            "playback_start_ms": self.since("tts_first_byte", "playback_start"),
            "playback_end_ms": self.since("playback_start", "playback_end"),
            "voice_to_voice_ms": self.since("speech_end", "playback_start"),
            "turn_total_ms": self.since("turn_start", "turn_complete"),
            **{f"count_{key}": value for key, value in self.counters.items()},
        }


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile (p in 0..100)."""
    if not values:
        return None
    ordered = sorted(values)
    if p <= 0:
        return ordered[0]
    if p >= 100:
        return ordered[-1]
    rank = int(round((p / 100.0) * (len(ordered) - 1)))
    return ordered[rank]


def summarize(samples: list[dict]) -> dict:
    """p50/p95 for every numeric metric across turn summaries."""
    keys = sorted({key for sample in samples for key, value in sample.items() if isinstance(value, (int, float)) and key != "turn_id"})
    result: dict = {"samples": len(samples)}
    for key in keys:
        values = [float(sample[key]) for sample in samples if isinstance(sample.get(key), (int, float))]
        result[key] = {
            "p50": percentile(values, 50),
            "p95": percentile(values, 95),
            "count": len(values),
        }
    return result
