"""
STT (speech-to-text) abstraction — cheapest enterprise-grade provider first.

Provider order (configurable via STT_PROVIDER: auto|groq|openai):
  1. Groq — Whisper Large V3 Turbo ($0.04 / hour = ₹0.055/min at ₹83/$).
     Same open-source Whisper model, SOC 2 Type II, ~216x real-time.
     Free tier: 28,800 audio-seconds/day; paid tier uncapped at 400 RPM.
  2. OpenAI — whisper-1 (~₹0.5/min). Final-choice fallback so existing
     deployments keep working when Groq is not configured.

A single call returns (transcript, provider). Empty transcript + provider=''
is the "nothing recognizable" signal the caller maps to the user-facing
"no clear speech" message, identical to the previous behaviour.
"""

from __future__ import annotations

import os
import threading

import httpx

_GROQ_URL = os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
_GROQ_MODEL = os.environ.get("GROQ_STT_MODEL", "whisper-large-v3-turbo").strip()
_FALLBACK_MODEL = os.environ.get("STT_MODEL", "whisper-1").strip() or "whisper-1"

_HTTP_CLIENT: httpx.Client | None = None
_OPENAI_CLIENTS: dict[str, object] = {}
_CLIENT_LOCK = threading.Lock()


def _get_http_client() -> httpx.Client:
    global _HTTP_CLIENT
    if _HTTP_CLIENT is not None and not _HTTP_CLIENT.is_closed:
        return _HTTP_CLIENT
    with _CLIENT_LOCK:
        if _HTTP_CLIENT is None or _HTTP_CLIENT.is_closed:
            _HTTP_CLIENT = httpx.Client(
                timeout=60.0,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return _HTTP_CLIENT


def _get_openai_client(api_key: str):
    cached = _OPENAI_CLIENTS.get(api_key)
    if cached is not None:
        return cached
    with _CLIENT_LOCK:
        cached = _OPENAI_CLIENTS.get(api_key)
        if cached is None:
            from openai import OpenAI

            cached = OpenAI(api_key=api_key, timeout=30.0)
            _OPENAI_CLIENTS[api_key] = cached
        return cached


def transcribe_file(
    audio_path: str,
    language: str = "en",
    *,
    prompt: str | None = None,
    session_id: str | None = None,
    organization_id: str | None = None,
    user_id: str | None = None,
) -> tuple[str, str]:
    import time

    started = time.time()
    try:
        audio_bytes = os.path.getsize(audio_path)
    except Exception:
        audio_bytes = None

    provider = (os.environ.get("STT_PROVIDER") or "auto").strip().lower()

    provider_used = ""
    if provider in ("auto", "groq"):
        groq_key = (os.environ.get("GROQ_API_KEY") or "").strip()
        if groq_key:
            text = _transcribe_groq(audio_path, groq_key, language, prompt=prompt)
            if text is not None:
                provider_used = "groq"
                _meter(provider_used, "success", started, audio_bytes, session_id, organization_id, user_id)
                return (text, "groq")

    if provider in ("auto", "openai"):
        openai_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
        if openai_key and not openai_key.startswith("sk-proj-your-openai"):
            text = _transcribe_openai(audio_path, openai_key, language, prompt=prompt)
            if text is not None:
                provider_used = "openai"
                _meter(provider_used, "success", started, audio_bytes, session_id, organization_id, user_id)
                return (text, "openai")

    _meter(provider_used or provider or "none", "error", started, audio_bytes, session_id, organization_id, user_id,
           error_code="no_stt_provider")
    return ("", "")


def _meter(provider: str, status: str, started: float, audio_bytes, session_id, organization_id, user_id, error_code: str | None = None) -> None:
    """Emit one STT shadow event; best-effort, never raises."""
    try:
        import time

        from core.voice_metering import emit_stt_event

        emit_stt_event(
            provider=provider,
            status=status,
            duration_ms=int((time.time() - started) * 1000),
            audio_bytes=audio_bytes,
            session_id=session_id,
            organization_id=organization_id,
            user_id=user_id,
            error_code=error_code,
        )
    except Exception:
        pass


def _transcribe_groq(
    audio_path: str,
    api_key: str,
    language: str,
    *,
    prompt: str | None = None,
) -> str | None:
    try:
        with open(audio_path, "rb") as f:
            audio_bytes = f.read()
        ext = os.path.splitext(audio_path)[1].lower().lstrip(".")
        mime_map = {
            "webm": "audio/webm",
            "wav": "audio/wav",
            "mp3": "audio/mpeg",
            "mp4": "audio/mp4",
            "m4a": "audio/m4a",
            "ogg": "audio/ogg",
        }
        mime = mime_map.get(ext, "audio/webm")
        files = {
            "file": (os.path.basename(audio_path), audio_bytes, mime),
        }
        data = {
            "model": _GROQ_MODEL,
            "language": language,
            "response_format": "text",
        }
        clean_prompt = str(prompt or "").strip()
        if clean_prompt:
            data["prompt"] = clean_prompt[:900]
        resp = _get_http_client().post(
            f"{_GROQ_URL}/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            files=files,
            data=data,
            timeout=60.0,
        )
        if resp.status_code == 200:
            return (resp.text or "").strip()
        print(f"[Groq STT] HTTP {resp.status_code}: {resp.text[:200]}")
    except Exception as w_err:
        print(f"[Groq STT Error] {w_err}")
    return None


def _transcribe_openai(
    audio_path: str,
    api_key: str,
    language: str,
    *,
    prompt: str | None = None,
) -> str | None:
    try:
        client = _get_openai_client(api_key)
        with open(audio_path, "rb") as af:
            kwargs = {"model": _FALLBACK_MODEL, "file": af, "language": language}
            if str(prompt or "").strip():
                kwargs["prompt"] = str(prompt).strip()[:900]
            transcription = client.audio.transcriptions.create(**kwargs)
        return (transcription.text or "").strip()
    except Exception as w_err:
        print(f"[OpenAI Whisper Error] {w_err}")
    return None
