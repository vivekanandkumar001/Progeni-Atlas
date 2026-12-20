"""
Progeni Atlas — Interview TTS Synthesis & Thread-Safe Audio Cache
=================================================================
Multi-tier neural TTS synthesis (Edge-TTS -> Gemini TTS -> OpenAI TTS) with
bounded LRU RAM caching protected by a threading.Lock for multi-threaded
gunicorn workers (`--threads 8`), plus pooled HTTP/OpenAI clients.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import os
import re
import threading
import time
import wave
from collections import OrderedDict

import httpx

logger = logging.getLogger("progeni_atlas.interview_tts")

# Thread-safe LRU cache for synthesized TTS audio (bounded by entries AND total bytes)
_TTS_CACHE_LOCK = threading.Lock()
_TTS_AUDIO_CACHE: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
_TTS_CACHE_MAX_ENTRIES = 256
_TTS_CACHE_MAX_BYTES = 100 * 1024 * 1024
_TTS_CACHE_BYTES = 0

_CLIENT_LOCK = threading.Lock()
_GEMINI_HTTP_CLIENT: httpx.Client | None = None
_OPENAI_TTS_CLIENTS: dict[str, object] = {}


def _get_gemini_client() -> httpx.Client:
    global _GEMINI_HTTP_CLIENT
    if _GEMINI_HTTP_CLIENT is not None and not _GEMINI_HTTP_CLIENT.is_closed:
        return _GEMINI_HTTP_CLIENT
    with _CLIENT_LOCK:
        if _GEMINI_HTTP_CLIENT is None or _GEMINI_HTTP_CLIENT.is_closed:
            _GEMINI_HTTP_CLIENT = httpx.Client(
                timeout=8.0,
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
            )
        return _GEMINI_HTTP_CLIENT


def _get_openai_tts_client(api_key: str):
    cached = _OPENAI_TTS_CLIENTS.get(api_key)
    if cached is not None:
        return cached
    with _CLIENT_LOCK:
        cached = _OPENAI_TTS_CLIENTS.get(api_key)
        if cached is None:
            from openai import OpenAI

            cached = OpenAI(api_key=api_key, timeout=30.0)
            _OPENAI_TTS_CLIENTS[api_key] = cached
        return cached


def _tts_cache_key(text: str, voice: str) -> str:
    """Authoritative cache key for both buffered and streaming TTS routes."""
    v = (voice or "default").strip().lower()
    if v not in ("default", "en", "hinglish"):
        v = "default"
    return hashlib.md5(f"{_sanitize_text_for_speech(text)}:{v}".encode("utf-8")).hexdigest()


def _sanitize_text_for_speech(text: str) -> str:
    """Strip markdown, backticks, bullets, and symbols so spoken audio sounds natural."""
    t = re.sub(r"```[\s\S]*?```", " the following code snippet, ", text)
    t = re.sub(r"`([^`]+)`", r"\1", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"\*([^*]+)\*", r"\1", t)
    t = re.sub(r"__([^_]+)__", r"\1", t)
    t = re.sub(r"^\s*[-*•]\s+", "", t, flags=re.MULTILINE)
    t = re.sub(r"^\s*\d+\.\s+", "", t, flags=re.MULTILINE)
    t = re.sub(r"^\s*#+\s+", "", t, flags=re.MULTILINE)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _generate_edge_tts_sync(
    text: str, voice: str = "en-US-AvaNeural", rate: str = "-2%", pitch: str = "+0Hz"
) -> bytes:
    """Synchronously stream Azure Neural audio via edge-tts (6s hard timeout)."""
    import edge_tts

    sanitized = _sanitize_text_for_speech(text)

    async def _runner() -> bytes:
        comm = edge_tts.Communicate(sanitized, voice, rate=rate, pitch=pitch)
        buf = io.BytesIO()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf.write(chunk["data"])
        return buf.getvalue()

    return asyncio.run(asyncio.wait_for(_runner(), timeout=6.0))


def _tts_cache_get(cache_key: str):
    """Thread-safe LRU cache lookup."""
    with _TTS_CACHE_LOCK:
        cached = _TTS_AUDIO_CACHE.get(cache_key)
        if cached is not None and isinstance(_TTS_AUDIO_CACHE, OrderedDict):
            _TTS_AUDIO_CACHE.move_to_end(cache_key)
        return cached


def _cache_tts_audio(cache_key: str, audio_bytes: bytes, mimetype: str) -> None:
    """Thread-safe bounded LRU cache insertion."""
    global _TTS_CACHE_BYTES
    if not isinstance(audio_bytes, (bytes, bytearray)) or not audio_bytes:
        return
    audio = bytes(audio_bytes)
    with _TTS_CACHE_LOCK:
        previous = _TTS_AUDIO_CACHE.pop(cache_key, None)
        if previous is not None:
            _TTS_CACHE_BYTES = max(0, _TTS_CACHE_BYTES - len(previous[0]))

        if not isinstance(_TTS_AUDIO_CACHE, OrderedDict):
            if len(_TTS_AUDIO_CACHE) >= _TTS_CACHE_MAX_ENTRIES:
                _TTS_AUDIO_CACHE.clear()
            _TTS_AUDIO_CACHE[cache_key] = (audio, mimetype)
            return

        while _TTS_AUDIO_CACHE and (
            len(_TTS_AUDIO_CACHE) >= _TTS_CACHE_MAX_ENTRIES
            or _TTS_CACHE_BYTES + len(audio) > _TTS_CACHE_MAX_BYTES
        ):
            _, evicted = _TTS_AUDIO_CACHE.popitem(last=False)
            _TTS_CACHE_BYTES = max(0, _TTS_CACHE_BYTES - len(evicted[0]))
        _TTS_AUDIO_CACHE[cache_key] = (audio, mimetype)
        _TTS_CACHE_BYTES += len(audio)


def _generate_gemini_tts(clean_text: str, meter: dict | None = None) -> tuple[bytes, str] | None:
    """Tier 2 TTS: Gemini 2.5 Flash Studio Neural Voice (Aoede 24kHz WAV)."""
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GEMINI_API", "").strip()
    if not gemini_key:
        return None
    try:
        gem_url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-2.5-flash-preview-tts:generateContent?key={gemini_key}"
        )
        gem_payload = {
            "contents": [{"parts": [{"text": clean_text[:4096]}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Aoede"}}
                },
            },
        }
        resp = _get_gemini_client().post(gem_url, json=gem_payload, timeout=7.0)
        if resp.status_code == 200:
            res_data = resp.json()
            cands = res_data.get("candidates", [])
            if cands and "content" in cands[0]:
                for p in cands[0]["content"].get("parts", []):
                    if "inlineData" in p and "data" in p["inlineData"]:
                        pcm_raw = base64.b64decode(p["inlineData"]["data"])
                        if not pcm_raw:
                            continue
                        wav_buf = io.BytesIO()
                        with wave.open(wav_buf, "wb") as wf:
                            wf.setnchannels(1)
                            wf.setsampwidth(2)
                            wf.setframerate(24000)
                            wf.writeframes(pcm_raw)
                        if meter is not None:
                            meter["provider"] = "gemini"
                            meter["model"] = "gemini-2.5-flash-preview-tts"
                        return wav_buf.getvalue(), "audio/wav"
    except Exception as gem_err:
        logger.warning("[TTS Gemini Fallback] %s -> Switching to OpenAI TTS", type(gem_err).__name__)
    return None


def _generate_openai_tts(clean_text: str, meter: dict | None = None) -> tuple[bytes, str] | None:
    """Tier 3 TTS: OpenAI TTS (audio/mpeg)."""
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not (openai_key and not openai_key.startswith("sk-proj-your-openai") and len(openai_key) > 20):
        return None
    try:
        client = _get_openai_tts_client(openai_key)
        tt_voice = os.environ.get("TTS_VOICE", "nova").strip() or "nova"
        model = os.environ.get("TTS_MODEL", "tts-1").strip() or "tts-1"
        response = client.audio.speech.create(
            model=model,
            voice=tt_voice,
            input=clean_text[:4096],
        )
        audio_bytes = response.read()
        if audio_bytes:
            if meter is not None:
                meter["provider"] = "openai"
                meter["model"] = model
            return audio_bytes, "audio/mpeg"
    except Exception as oai_err:
        logger.warning("[TTS OpenAI Fallback] %s", type(oai_err).__name__)
    return None


def _generate_speech_audio_impl(text: str, voice: str, meter: dict) -> tuple[bytes, str]:
    clean_text = _sanitize_text_for_speech(text)
    v = (voice or "default").strip().lower()
    if v not in ("default", "en", "hinglish"):
        v = "default"

    cache_key = _tts_cache_key(text, v)
    cached = _tts_cache_get(cache_key)
    if cached is not None:
        meter["provider"] = "memory-cache"
        meter["model"] = "in-memory"
        if isinstance(cached, tuple):
            return cached
        return cached, "audio/mpeg"

    try:
        edge_voice = (
            os.environ.get("EDGE_TTS_HINGLISH_VOICE", "en-IN-NeerjaNeural")
            if v == "hinglish"
            else os.environ.get("EDGE_TTS_VOICE", "en-US-AvaNeural")
        )
        audio_bytes = _generate_edge_tts_sync(clean_text[:4096], voice=edge_voice)
        if audio_bytes and len(audio_bytes) > 500:
            _cache_tts_audio(cache_key, audio_bytes, "audio/mpeg")
            meter["provider"] = "edge-tts"
            meter["model"] = edge_voice
            return audio_bytes, "audio/mpeg"
    except Exception as edge_err:
        logger.warning("[TTS Azure Neural Fallback] %s -> Gemini Studio", type(edge_err).__name__)

    for tier_fn in (_generate_gemini_tts, _generate_openai_tts):
        result = tier_fn(clean_text, meter)
        if result:
            fb_bytes, fb_mime = result
            _cache_tts_audio(cache_key, fb_bytes, fb_mime)
            return fb_bytes, fb_mime

    meter["provider"] = "none"
    meter["model"] = "no-provider-available"
    raise RuntimeError("No neural voice provider available.")


def generate_speech_audio(
    text: str,
    voice: str = "default",
    *,
    session_id: str | None = None,
    organization_id: str | None = None,
    user_id: str | None = None,
) -> tuple[bytes, str]:
    """Synthesize speech audio with multi-tier fallback and shadow metering."""
    started = time.perf_counter()
    meter = {
        "provider": "studio-cache",
        "model": "in-memory",
        "characters": len(_sanitize_text_for_speech(text)),
        "status": "success",
    }
    try:
        result = _generate_speech_audio_impl(text, voice, meter)
        meter["status"] = "success"
        return result
    except Exception:
        meter["status"] = "error"
        raise
    finally:
        try:
            from core.voice_metering import emit_tts_event

            emit_tts_event(
                provider=meter["provider"],
                model=meter["model"],
                status=meter["status"],
                duration_ms=int((time.perf_counter() - started) * 1000),
                characters=meter["characters"],
                session_id=session_id,
                organization_id=organization_id,
                user_id=user_id,
            )
        except Exception as exc:
            logger.debug("generate_speech_audio: emit_tts_event failed: %s", exc)
