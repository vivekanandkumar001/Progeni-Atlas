"""P0 agent quality/cost guardrails.

Locks the two-week P0 changes so they cannot silently regress:

- trimmed (but complete) interviewer prompt and shorter LLM input/output cap;
- per-stage turn metrics including client-confirmed voice-to-voice latency;
- Prometheus-style latency histograms;
- bounded LRU TTS caches in both the Flask product and the agent runtime;
- p50/p95 aggregation used by the latency report.
"""
import asyncio
import os
import re
import sys
from collections import OrderedDict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.interview import policy  # noqa: E402
from app.interview import routes as interview_routes  # noqa: E402
from app.interview.core import rules  # noqa: E402
from agent_runtime import llm as agent_llm  # noqa: E402
from agent_runtime import metrics as agent_metrics  # noqa: E402
from agent_runtime import telemetry  # noqa: E402
from agent_runtime import tts as agent_tts  # noqa: E402
from agent_runtime import turn as agent_turn  # noqa: E402


# --------------------------------------------------------------------------- #
# Prompt + token budget
# --------------------------------------------------------------------------- #

def test_system_prompt_is_trimmed_but_keeps_every_rule_and_the_schema():
    prompt = rules.interviewer_system_prompt(
        job_title="Backend Engineer", candidate_name="Ravi", include_bridge=True
    )

    assert len(prompt) <= 4200
    assert "json" in prompt.lower()
    numbered = {int(n) for n in re.findall(r"^(\d+)\.", rules._RULES_BLOCK, flags=re.MULTILINE)}
    assert numbered == set(range(1, 14)), "all 13 interviewer rules must survive the trim"
    for phrase in ("PROMPT INJECTION", "SOCRATIC NUDGING", "LIVE CODE", "A FOLLOW-UP IS NOT ANOTHER QUESTION"):
        assert phrase in rules._RULES_BLOCK
    assert "bridged_next_question" in prompt
    assert "bridged_next_question" not in rules.interviewer_system_prompt(
        job_title="Backend Engineer", include_bridge=False
    )


def test_agent_vad_engine_defaults_to_silero(monkeypatch):
    from agent_runtime.config import load_config

    monkeypatch.delenv("AGENT_VAD_ENGINE", raising=False)
    assert load_config().vad_engine == "silero"
    monkeypatch.setenv("AGENT_VAD_ENGINE", "energy")
    assert load_config().vad_engine == "energy"


def test_agent_llm_output_cap_is_600_tokens():
    llm = agent_llm.GeminiStreamingLLM("test-key")
    assert llm._max_output_tokens == 600


def test_user_message_truncates_a_long_answer_to_2000_chars():
    message = policy._build_user_message(
        question="Q",
        expected_concepts=[],
        answer="A" * 5000,
        job_title="Backend Engineer",
        job_description=None,
        candidate_name="Ravi",
        stage="technical_core",
        turn_index=1,
        is_follow_up=False,
        follow_up_allowed=True,
        asked_questions=[],
        recent_turns=[],
        clarifications_used=0,
    )
    assert "A" * 2000 in message
    assert "A" * 2001 not in message


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #

def test_turn_metrics_include_vad_stt_llm_tts_and_voice_to_voice():
    manager = agent_turn.TurnManager(clock=lambda: 0)
    manager.start_turn(question_id="q1", question="Q", now_ms=0)
    manager.on_speech_start(now_ms=100)
    manager.on_speech_end(now_ms=1000)
    manager.on_stt_final("my answer", now_ms=1200)
    manager.on_llm_first_token(now_ms=1500)
    manager.on_tts_request(now_ms=1600)
    manager.on_tts_chunk(now_ms=1700)
    manager.on_playback_ack(ack_seq=3, last_sent_seq=10, now_ms=2000)
    manager.on_playback_ack(ack_seq=10, last_sent_seq=10, now_ms=2600)

    summary = manager.metrics.summary()
    assert summary["vad_end_ms"] == 1000           # turn start -> VAD end
    assert summary["stt_final_ms"] == 200          # VAD end -> final transcript
    assert summary["llm_ttft_ms"] == 300
    assert summary["tts_ttfb_ms"] == 100
    assert summary["voice_to_voice_ms"] == 1000    # VAD end -> first playback ack
    assert summary["playback_end_ms"] == 600       # first ack -> all frames acked


def test_telemetry_histogram_renders_cumulative_buckets():
    registry = telemetry.CounterRegistry()
    registry.observe("agent_e2e_ms", 100)
    registry.observe("agent_e2e_ms", 300)
    text = registry.render()

    assert 'progeni_agent_e2e_ms_bucket{le="100"} 1' in text
    assert 'progeni_agent_e2e_ms_bucket{le="200"} 1' in text
    assert 'progeni_agent_e2e_ms_bucket{le="300"} 2' in text
    assert 'progeni_agent_e2e_ms_bucket{le="+Inf"} 2' in text
    assert "progeni_agent_e2e_ms_sum 400" in text
    assert "progeni_agent_e2e_ms_count 2" in text


def test_summarize_reports_p50_and_p95():
    summary = agent_metrics.summarize([
        {"voice_to_voice_ms": 1000},
        {"voice_to_voice_ms": 2000},
        {"voice_to_voice_ms": 3000},
    ])
    assert summary["voice_to_voice_ms"]["p50"] == 2000
    assert summary["voice_to_voice_ms"]["p95"] == 3000


# --------------------------------------------------------------------------- #
# TTS caches
# --------------------------------------------------------------------------- #

def test_main_tts_cache_is_lru_bounded_by_entries(monkeypatch):
    monkeypatch.setattr(interview_routes, "_TTS_AUDIO_CACHE", OrderedDict())
    monkeypatch.setattr(interview_routes, "_TTS_CACHE_MAX_ENTRIES", 2)
    monkeypatch.setattr(interview_routes, "_TTS_CACHE_BYTES", 0)

    interview_routes._cache_tts_audio("a", b"a", "audio/mpeg")
    interview_routes._cache_tts_audio("b", b"b", "audio/mpeg")
    assert interview_routes._tts_cache_get("a") is not None  # a becomes MRU
    interview_routes._cache_tts_audio("c", b"c", "audio/mpeg")

    assert interview_routes._tts_cache_get("b") is None  # LRU evicted
    assert interview_routes._tts_cache_get("a") is not None


class _FakeTTS:
    name = "fake"

    def __init__(self):
        self.calls = 0

    async def stream(self, text, *, cancel):
        self.calls += 1
        yield b"a" * 640
        yield b"b" * 640


def test_agent_tts_cache_hit_skips_the_provider():
    async def run():
        inner = _FakeTTS()
        cache = agent_tts.CachedTTSAdapter(inner, max_entries=2, max_bytes=4096)
        cancel = asyncio.Event()
        first = b"".join([chunk async for chunk in cache.stream("hello", cancel=cancel)])
        second = b"".join([chunk async for chunk in cache.stream("hello", cancel=cancel)])
        assert first == second == b"a" * 640 + b"b" * 640
        assert inner.calls == 1
        assert cache.hits == 1 and cache.misses == 1

    asyncio.run(run())


def test_legacy_room_flag_defaults_on_and_can_be_retired(monkeypatch):
    monkeypatch.delenv("LEGACY_INTERVIEW_ROOM_ENABLED", raising=False)
    assert interview_routes.legacy_room_enabled() is True
    for value in ("false", "0", "no", "off"):
        monkeypatch.setenv("LEGACY_INTERVIEW_ROOM_ENABLED", value)
        assert interview_routes.legacy_room_enabled() is False
    monkeypatch.setenv("LEGACY_INTERVIEW_ROOM_ENABLED", "true")
    assert interview_routes.legacy_room_enabled() is True


def test_practice_rollout_is_deterministic_and_about_ten_percent(monkeypatch):
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_PRACTICE_ROLLOUT_PERCENT", "10")
    monkeypatch.setenv("AGENT_REAL_ROLLOUT_PERCENT", "0")
    doc = {"config": {"is_practice": True}}

    enabled = sum(
        interview_routes._voice_agent_enabled(f"session-{i}", doc, "practice")
        for i in range(10_000)
    )
    assert 850 <= enabled <= 1150, enabled
    # Deterministic: same session id always lands in the same bucket.
    assert interview_routes._voice_agent_enabled("session-1", doc, "practice") == \
        interview_routes._voice_agent_enabled("session-1", doc, "practice")
    # Real interviews stay off; an explicit per-session override still wins.
    assert interview_routes._voice_agent_enabled("session-1", doc, "real") is False
    assert interview_routes._voice_agent_enabled("x", {"config": {"voice_agent": True}}, "real") is True


def test_agent_tts_cache_evicts_the_oldest_entry():
    async def run():
        inner = _FakeTTS()
        cache = agent_tts.CachedTTSAdapter(inner, max_entries=1, max_bytes=4096)
        cancel = asyncio.Event()
        for text in ("one", "two", "one"):
            _ = b"".join([chunk async for chunk in cache.stream(text, cancel=cancel)])
        assert inner.calls == 3  # "one" was evicted by "two"

    asyncio.run(run())
