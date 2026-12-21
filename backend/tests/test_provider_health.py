"""Provider health reports presence, never secrets, and never masks a gap."""

import json

from core import provider_health

_SECRET_KEYS = (
    "GEMINI_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY",
    "DEEPGRAM_API_KEY", "AZURE_SPEECH_KEY", "JUDGE0_URL", "JUDGE0_API_KEY",
    "WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_FROM",
)


def test_provider_health_never_leaks_secrets(monkeypatch):
    monkeypatch.setattr(provider_health, "_redis_check", lambda: (True, "Redis reachable"))
    monkeypatch.setattr(provider_health, "_agent_check", lambda: (True, "Agent reachable"))
    for key in _SECRET_KEYS:
        monkeypatch.setenv(key, f"secret-{key.lower()}")

    items = provider_health.collect_provider_health()
    blob = json.dumps(items)
    assert "secret-" not in blob
    keys = {item["key"] for item in items}
    assert {"redis", "agent_runtime", "email", "whatsapp", "llm", "stt", "tts", "code_execution"} <= keys
    assert all(item["status"] in ("operational", "degraded") for item in items)


def test_unconfigured_providers_are_degraded_not_masked(monkeypatch):
    monkeypatch.setattr(provider_health, "_redis_check", lambda: (False, "Redis not configured"))
    monkeypatch.setattr(provider_health, "_agent_check", lambda: (False, "Agent WS URL not configured"))
    for key in _SECRET_KEYS:
        monkeypatch.delenv(key, raising=False)

    items = {item["key"]: item for item in provider_health.collect_provider_health()}
    assert items["redis"]["status"] == "degraded"
    assert items["agent_runtime"]["status"] == "degraded"
    assert items["llm"]["status"] == "degraded"
    assert items["stt"]["status"] == "degraded"
    assert items["code_execution"]["status"] == "degraded"
    assert items["whatsapp"]["status"] == "degraded"
