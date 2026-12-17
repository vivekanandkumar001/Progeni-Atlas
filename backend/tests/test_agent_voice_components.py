"""Phase 3 - pure voice-loop components.

Covers VAD, semantic endpointing, circuit breaker, sentence chunker,
incremental JSON extraction and turn latency metrics. No network, no Mongo.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.chunker import SentenceChunker  # noqa: E402
from agent_runtime.endpointing import (  # noqa: E402
    EndpointDecision,
    EndpointPolicy,
    is_likely_complete,
)
from agent_runtime.metrics import TurnMetrics, percentile, summarize  # noqa: E402
from agent_runtime.partial_json import extract_string_field  # noqa: E402
from agent_runtime.resilience import CircuitBreaker, CircuitState  # noqa: E402
from agent_runtime.vad import EnergyVad, VadEventType, create_vad, frame_rms  # noqa: E402

LOUD = (b"\x10\x27" * 320)  # ~0.3 RMS
QUIET = (b"\x00\x00" * 320)


# --------------------------------------------------------------------- VAD

def test_frame_rms():
    assert frame_rms(QUIET) == 0.0
    assert frame_rms(LOUD) > 0.2
    assert frame_rms(b"") == 0.0


def test_energy_vad_onset_and_hangover():
    vad = EnergyVad()
    events = [vad.process(LOUD, i * 20) for i in range(6)]
    assert events[5] is not None and events[5].type == VadEventType.SPEECH_START
    silent = [vad.process(QUIET, 1000 + i * 20) for i in range(40)]
    ends = [e for e in silent if e is not None]
    assert len(ends) == 1 and ends[0].type == VadEventType.SPEECH_END


def test_create_vad_falls_back_without_model():
    vad = create_vad("silero", model_path=None)
    assert vad.engine == "silero"
    assert vad.using_silero is False
    # energy fallback still detects speech
    events = [vad.process(LOUD, i * 20) for i in range(6)]
    assert any(e and e.type == VadEventType.SPEECH_START for e in events)


def test_silero_wrapper_with_fake_session():
    np = pytest.importorskip("numpy")

    class FakeSession:
        def __init__(self, probs):
            self.probs = iter(probs)
            self.shapes = []

        def run(self, output_names, inputs):
            self.shapes.append(tuple(inputs["input"].shape))
            return np.array([[next(self.probs)]]), np.zeros((2, 1, 128), dtype="float32")

    vad = create_vad("silero")
    session = FakeSession([0.9, 0.1])
    vad._session = session  # noqa: SLF001 - injected test double
    # 20 ms frames are buffered into 512-sample windows; the model receives
    # 512 new samples + 64 samples of rolling context = 576.
    assert vad.process(LOUD, 0) is None
    assert vad.process(LOUD, 20).type == VadEventType.SPEECH_START
    assert vad.process(LOUD, 40) is None
    assert vad.process(LOUD, 60).type == VadEventType.SPEECH_END
    assert session.shapes == [(1, 576), (1, 576)]


# --------------------------------------------------------------- endpointing

@pytest.mark.parametrize(
    "text,expected",
    [
        ("I built a Redis cache with a sliding window", True),
        ("I built a Redis cache and", False),
        ("um", False),
        ("", False),
        ("yes", False),
        ("How does the read path work?", True),
        ("so the queue basically", False),
        ("the latency was high because", False),
    ],
)
def test_is_likely_complete(text, expected):
    assert is_likely_complete(text) is expected


def test_endpoint_policy_matrix():
    policy = EndpointPolicy(min_wait_ms=300, max_wait_ms=2500)
    assert policy.decide(now_ms=100, speech_end_ms=None, transcript="", vad_speaking=False) is EndpointDecision.WAIT
    assert policy.decide(now_ms=100, speech_end_ms=0, transcript="x", vad_speaking=True) is EndpointDecision.RESUME
    assert policy.decide(now_ms=200, speech_end_ms=0, transcript="I built a cache", vad_speaking=False) is EndpointDecision.WAIT
    assert policy.decide(now_ms=400, speech_end_ms=0, transcript="I built a cache", vad_speaking=False) is EndpointDecision.FINALIZE
    assert policy.decide(now_ms=400, speech_end_ms=0, transcript="I built a cache and", vad_speaking=False) is EndpointDecision.WAIT
    assert policy.decide(now_ms=2600, speech_end_ms=0, transcript="I built a cache and", vad_speaking=False) is EndpointDecision.FINALIZE


# ---------------------------------------------------------------- resilience

def test_circuit_breaker_lifecycle():
    now = [0.0]
    breaker = CircuitBreaker("stt", failure_threshold=2, reset_timeout_s=10, clock=lambda: now[0])
    assert breaker.allow() is True
    breaker.record_failure()
    assert breaker.state is CircuitState.CLOSED
    breaker.record_failure()
    assert breaker.state is CircuitState.OPEN
    assert breaker.allow() is False
    now[0] = 11.0
    assert breaker.state is CircuitState.HALF_OPEN
    assert breaker.allow() is True
    breaker.record_success()
    assert breaker.state is CircuitState.CLOSED
    assert breaker.snapshot().failures == 0


def test_circuit_breaker_half_open_failure_reopens():
    now = [0.0]
    breaker = CircuitBreaker("tts", failure_threshold=1, reset_timeout_s=5, clock=lambda: now[0])
    breaker.record_failure()
    assert breaker.state is CircuitState.OPEN
    now[0] = 6.0
    assert breaker.allow() is True
    breaker.record_failure()
    assert breaker.state is CircuitState.OPEN


# ------------------------------------------------------------------- chunker

def test_chunker_splits_sentences_and_merges_short_ones():
    chunker = SentenceChunker(min_chars=20)
    out = []
    out += chunker.push("Hi. ")
    out += chunker.push("This is a much longer sentence about caching. ")
    out += chunker.push("And another one that is also fairly long.")
    tail = chunker.flush()
    if tail:
        out.append(tail)
    assert out == [
        "Hi. This is a much longer sentence about caching.",
        "And another one that is also fairly long.",
    ]


def test_chunker_skips_code_fences():
    chunker = SentenceChunker(min_chars=5)
    out = chunker.push("Here is the fix: ```python\nprint('secret')\n``` and the rest is prose.")
    assert all("secret" not in chunk for chunk in out)
    remainder = chunker.flush()
    assert remainder is None or "secret" not in remainder


def test_chunker_hard_splits_long_text():
    chunker = SentenceChunker(min_chars=10, max_chars=40)
    text = "word " * 30
    chunks = chunker.push(text)
    remainder = chunker.flush()
    if remainder:
        chunks.append(remainder)
    assert len(chunks) > 1
    assert all(len(chunk) <= 40 for chunk in chunks)
    assert "".join(chunks).replace(" ", "") == text.replace(" ", "")


# --------------------------------------------------------------- partial JSON

def test_extract_string_field_complete_and_partial():
    buffer = '{"notes": "ok", "interviewer_line": "Nice, the cache '
    assert extract_string_field(buffer, "interviewer_line") == "Nice, the cache "
    assert extract_string_field(buffer, "interviewer_line", require_complete=True) is None
    complete = '{"interviewer_line": "Nice, the cache was a good call."}'
    assert extract_string_field(complete, "interviewer_line", require_complete=True) == "Nice, the cache was a good call."
    assert extract_string_field(complete, "missing") is None


def test_extract_string_field_escapes():
    buffer = '{"say": "He said \\"hi\\" and left\\nnext line"}'
    assert extract_string_field(buffer, "say") == 'He said "hi" and left\nnext line'
    assert extract_string_field('{"say": "\\u0041', "say") == "A"


# ------------------------------------------------------------------- metrics

def test_percentile_and_summary():
    assert percentile([], 50) is None
    assert percentile([4, 1, 3, 2], 50) == 2 or percentile([4, 1, 3, 2], 50) == 3
    assert percentile([1, 2, 3, 4, 5], 100) == 5
    samples = [
        {"e2e_ms": 100, "stt_final_ms": 50},
        {"e2e_ms": 300, "stt_final_ms": 70},
    ]
    result = summarize(samples)
    assert result["samples"] == 2
    assert result["e2e_ms"]["p50"] in (100, 300)
    assert result["e2e_ms"]["p95"] == 300


def test_turn_metrics_marks_first_occurrence_and_deltas():
    metrics = TurnMetrics(turn_id=1, started_ms=0)
    metrics.mark("speech_end", 100)
    metrics.mark("speech_end", 999)  # ignored
    metrics.mark("stt_final", 400)
    metrics.mark("llm_request", 410)
    metrics.mark("llm_first_token", 800)
    metrics.mark("tts_request", 810)
    metrics.mark("tts_first_byte", 1100)
    metrics.count("barge_ins")
    summary = metrics.summary()
    assert summary["stt_final_ms"] == 300
    assert summary["llm_ttft_ms"] == 390
    assert summary["tts_ttfb_ms"] == 290
    assert summary["e2e_ms"] == 1000
    assert summary["count_barge_ins"] == 1
