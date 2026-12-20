"""AGENT_VOICE_LOOP must be observable and must fail loudly when required."""
import asyncio

import pytest

from agent_runtime.main import app, build_services, healthz
from agent_runtime.telemetry import METRICS


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch):
    for name in (
        "AGENT_ENV",
        "AGENT_AUDIO_TOKEN_SECRET",
        "AGENT_VOICE_LOOP",
        "AGENT_REQUIRE_VOICE_LOOP",
        "AGENT_VAD_ENGINE",
        "AGENT_VAD_STRICT",
        "AGENT_SILERO_MODEL_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AGENT_FORCE_MEMORY", "1")


def test_require_voice_loop_fails_startup_when_disabled(monkeypatch):
    monkeypatch.setenv("AGENT_REQUIRE_VOICE_LOOP", "1")
    with pytest.raises(RuntimeError, match="echo-only"):
        build_services()


def test_require_voice_loop_satisfied_when_enabled(monkeypatch):
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_REQUIRE_VOICE_LOOP", "1")
    services = build_services()
    assert services.config.voice_loop is True


def test_strict_silero_missing_model_fails_startup(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_VAD_ENGINE", "silero")
    monkeypatch.setenv("AGENT_VAD_STRICT", "1")
    monkeypatch.setenv("AGENT_SILERO_MODEL_PATH", str(tmp_path / "missing.onnx"))
    with pytest.raises(RuntimeError, match="Silero model is missing"):
        build_services()


def test_strict_silero_with_model_file_starts(monkeypatch, tmp_path):
    model = tmp_path / "silero_vad.onnx"
    model.write_bytes(b"not-a-real-model")  # startup checks existence only
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_VAD_ENGINE", "silero")
    monkeypatch.setenv("AGENT_VAD_STRICT", "1")
    monkeypatch.setenv("AGENT_SILERO_MODEL_PATH", str(model))
    services = build_services()
    assert services.config.vad_strict is True


def test_healthz_reports_voice_loop_and_vad_mode(monkeypatch, tmp_path):
    model = tmp_path / "silero_vad.onnx"
    model.write_bytes(b"x")
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_VAD_ENGINE", "silero")
    monkeypatch.setenv("AGENT_SILERO_MODEL_PATH", str(model))
    app.state.services = build_services()
    payload = asyncio.run(healthz())
    assert payload["voice_loop"] is True
    assert payload["mode"] == "voice_loop"
    assert payload["vad_engine"] == "silero"
    assert payload["silero_model_present"] is True
    assert METRICS.value("agent_voice_loop_enabled") == 1


def test_echo_only_mode_is_visible():
    app.state.services = build_services()
    payload = asyncio.run(healthz())
    assert payload["voice_loop"] is False
    assert payload["mode"] == "echo_only"
    assert payload["env"] == "dev"
    assert METRICS.value("agent_voice_loop_enabled") == 0


def test_prod_profile_requires_safe_configuration(monkeypatch):
    monkeypatch.setenv("AGENT_ENV", "prod")
    with pytest.raises(RuntimeError, match="Unsafe production agent config"):
        build_services()


def test_prod_profile_starts_when_fully_configured(monkeypatch, tmp_path):
    model = tmp_path / "silero_vad.onnx"
    model.write_bytes(b"x")
    monkeypatch.setenv("AGENT_ENV", "prod")
    monkeypatch.setenv("AGENT_AUDIO_TOKEN_SECRET", "test-secret")
    monkeypatch.setenv("AGENT_VOICE_LOOP", "true")
    monkeypatch.setenv("AGENT_REQUIRE_VOICE_LOOP", "1")
    monkeypatch.setenv("AGENT_VAD_STRICT", "1")
    monkeypatch.setenv("AGENT_VAD_ENGINE", "silero")
    monkeypatch.setenv("AGENT_SILERO_MODEL_PATH", str(model))
    services = build_services()
    assert services.config.env == "prod"
