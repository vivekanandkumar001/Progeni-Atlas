"""Turn-latency regression tests for the spoken interview pipeline.

These lock the safe optimizations that remove dead air between turns without
changing transcript authority or provider fallback behavior:

- both idempotency key names resolve to the same replay key;
- buffered and streaming TTS share one cache key;
- cached TTS is served from RAM and reported honestly.

No network, MongoDB or real credentials are used.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import voice_metering  # noqa: E402
from app.interview import routes as interview_routes  # noqa: E402


def test_answer_idempotency_accepts_request_id_and_legacy_key():
    key = "answer:session-1:turn-2:q-7"

    assert interview_routes._resolve_answer_idempotency_key({"request_id": key}) == key
    assert interview_routes._resolve_answer_idempotency_key({"idempotencyKey": key}) == key
    # Legacy key wins when both are present, so existing callers keep their key.
    assert interview_routes._resolve_answer_idempotency_key({
        "request_id": "other",
        "idempotencyKey": key,
    }) == key
    assert interview_routes._resolve_answer_idempotency_key(None) == ""
    assert interview_routes._resolve_answer_idempotency_key({"request_id": "  "}) == ""


def test_tts_cache_key_is_stable_and_voice_scoped():
    key = interview_routes._tts_cache_key("**Hello** `team`", "default")

    assert key == interview_routes._tts_cache_key("Hello team", "en-US-AvaNeural")
    assert key == interview_routes._tts_cache_key("Hello team", None)
    assert key != interview_routes._tts_cache_key("Hello team", "hinglish")
    assert key != interview_routes._tts_cache_key("Goodbye team", "default")


def test_buffered_tts_serves_cached_audio_without_a_provider_call(monkeypatch):
    key = interview_routes._tts_cache_key("Cached studio line", "default")
    monkeypatch.setitem(interview_routes._TTS_AUDIO_CACHE, key, (b"cached-audio", "audio/mpeg"))

    events = []
    monkeypatch.setattr(
        voice_metering,
        "emit_tts_event",
        lambda **kwargs: events.append(kwargs),
    )

    audio, mimetype = interview_routes.generate_speech_audio("Cached studio line", voice="default")

    assert audio == b"cached-audio"
    assert mimetype == "audio/mpeg"
    assert len(events) == 1
    assert events[0]["provider"] == "memory-cache"
    assert events[0]["status"] == "success"
