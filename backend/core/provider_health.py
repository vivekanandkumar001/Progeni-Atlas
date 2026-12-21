"""Non-secret provider health for the super-admin System Health surface.

Every check reports only presence/reachability - never a key, token or
password. A provider that is not configured is ``degraded``, never masked as
operational.
"""
from __future__ import annotations

import importlib.util
import os
import socket
from urllib.parse import urlparse


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _redis_check() -> tuple[bool, str]:
    url = _env("RATE_LIMIT_STORAGE_URI")
    if not url.startswith(("redis://", "rediss://", "valkey://")):
        return False, "Redis not configured"
    try:
        import redis

        client = redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        return True, "Redis reachable (rate limits & quota cache)"
    except Exception as exc:  # noqa: BLE001
        return False, f"Redis unreachable ({type(exc).__name__})"


def _agent_check() -> tuple[bool, str]:
    url = _env("AGENT_WS_URL")
    if not url:
        return False, "Agent WS URL not configured"
    parsed = urlparse(url)
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme in ("wss", "https") else 80)
    if not host:
        return False, "Agent WS URL is invalid"
    try:
        with socket.create_connection((host, port), timeout=2):
            pass
        return True, f"Agent runtime reachable at {host}:{port}"
    except Exception as exc:  # noqa: BLE001
        return False, f"Agent runtime unreachable ({type(exc).__name__})"


def _email_check() -> tuple[bool, str]:
    try:
        from core.email import email_provider_status

        status = email_provider_status()
        return bool(status.get("configured")), f"Email provider: {status.get('provider') or 'not configured'}"
    except Exception:  # noqa: BLE001
        return False, "Email status unavailable"


def _whatsapp_check() -> tuple[bool, str]:
    try:
        from core.whatsapp import whatsapp_provider_status

        status = whatsapp_provider_status()
        return bool(status.get("configured")), f"WhatsApp provider: {status.get('provider') or 'not configured'}"
    except Exception:  # noqa: BLE001
        return False, "WhatsApp status unavailable"


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def collect_provider_health() -> list[dict]:
    """One row per integration, with the same shape as system-health services."""
    rows: list[tuple[str, str, bool, str]] = []

    ok, detail = _redis_check()
    rows.append(("redis", "Redis (rate limits & quota cache)", ok, detail))

    ok, detail = _agent_check()
    rows.append(("agent_runtime", "Realtime Agent Runtime", ok, detail))

    ok, detail = _email_check()
    rows.append(("email", "Transactional Email", ok, detail))

    ok, detail = _whatsapp_check()
    rows.append(("whatsapp", "WhatsApp Notifications", ok, detail))

    llm_ok = bool(_env("GEMINI_API_KEY") or _env("OPENROUTER_API_KEY") or _env("OPENAI_API_KEY"))
    rows.append((
        "llm", "LLM Providers",
        llm_ok, "LLM credentials configured" if llm_ok else "No LLM provider configured",
    ))

    stt_ok = bool(_env("GROQ_API_KEY") or _env("DEEPGRAM_API_KEY") or _env("OPENAI_API_KEY"))
    rows.append((
        "stt", "Speech-to-Text (STT)",
        stt_ok, "STT provider configured" if stt_ok else "No STT provider configured",
    ))

    tts_ok = _module_available("edge_tts") or bool(_env("AZURE_SPEECH_KEY") or _env("GEMINI_API_KEY"))
    rows.append((
        "tts", "Text-to-Speech (TTS)",
        tts_ok, "TTS provider available" if tts_ok else "No TTS provider available",
    ))

    code_ok = bool(_env("JUDGE0_URL") and _env("JUDGE0_API_KEY"))
    rows.append((
        "code_execution", "Code Execution Sandbox",
        code_ok, "Judge0 configured" if code_ok else "Judge0 not configured",
    ))

    return [
        {
            "key": key,
            "label": label,
            "status": "operational" if ok else "degraded",
            "detail": detail,
        }
        for key, label, ok, detail in rows
    ]
