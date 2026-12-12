"""Phase 4 - practice-only voice agent rollout switch."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.interview.routes import _voice_agent_enabled  # noqa: E402


def test_rollout_disabled_by_default(monkeypatch):
    monkeypatch.delenv("AGENT_VOICE_LOOP", raising=False)
    monkeypatch.delenv("AGENT_PRACTICE_ROLLOUT_PERCENT", raising=False)
    assert _voice_agent_enabled("s1", {}, "practice") is False


def test_rollout_full_percentage_practice_only(monkeypatch):
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_PRACTICE_ROLLOUT_PERCENT", "100")
    monkeypatch.delenv("AGENT_REAL_ROLLOUT_PERCENT", raising=False)
    assert _voice_agent_enabled("s1", {}, "practice") is True
    assert _voice_agent_enabled("s1", {}, "real") is False


def test_real_rollout_is_separately_gated(monkeypatch):
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_REAL_ROLLOUT_PERCENT", "100")
    monkeypatch.setenv("AGENT_PRACTICE_ROLLOUT_PERCENT", "0")
    assert _voice_agent_enabled("s1", {}, "real") is True
    assert _voice_agent_enabled("s1", {}, "practice") is False


def test_rollout_zero_percent(monkeypatch):
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_PRACTICE_ROLLOUT_PERCENT", "0")
    assert _voice_agent_enabled("s1", {}, "practice") is False


def test_rollout_is_deterministic_and_bucketed(monkeypatch):
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_PRACTICE_ROLLOUT_PERCENT", "50")
    first = _voice_agent_enabled("session-abc", {}, "practice")
    assert first == _voice_agent_enabled("session-abc", {}, "practice")
    results = {_voice_agent_enabled(f"session-{i}", {}, "practice") for i in range(40)}
    assert results == {True, False}  # both buckets represented at 50%


def test_explicit_session_config_overrides_env(monkeypatch):
    monkeypatch.delenv("AGENT_VOICE_LOOP", raising=False)
    session = {"config": {"voice_agent": True}}
    assert _voice_agent_enabled("s1", session, "real") is True
    session = {"config": {"voice_agent": False}}
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_PRACTICE_ROLLOUT_PERCENT", "100")
    assert _voice_agent_enabled("s1", session, "practice") is False
