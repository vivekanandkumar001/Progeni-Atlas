"""Premium speech-to-speech (S2S) contract, entitlement gate and cost cap.

S2S is never the default: the cascade voice loop is cheaper, controllable and
already measured. This module provides the provider protocol, a deterministic
entitlement check, and per-session/per-org minute metering with a hard cap.

Provider adapters (Gemini Live / OpenAI Realtime) stay thin and require
credentials; without them the cascade loop is used. A failed or capped S2S
stream must always fall back to the cascade.
"""
from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass, field
from typing import AsyncIterator, Protocol

USD_TO_INR = 92.5


def _flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class S2SConfig:
    enabled: bool = False
    # Provider list price per minute; verify on the provider page before enabling.
    usd_per_minute: float = 0.10
    max_minutes_per_session: float = 15.0
    max_minutes_per_org_month: float = 1000.0


def config_from_env() -> S2SConfig:
    return S2SConfig(
        enabled=_flag("AGENT_S2S_ENABLED", False),
        usd_per_minute=_float("AGENT_S2S_USD_PER_MINUTE", 0.10),
        max_minutes_per_session=_float("AGENT_S2S_MAX_MINUTES", 15.0),
        max_minutes_per_org_month=_float("AGENT_S2S_MAX_ORG_MINUTES", 1000.0),
    )


@dataclass
class S2SMeter:
    """Usage guard: cap first, bill after. Never lets a session overspend."""

    config: S2SConfig
    used_minutes: float = 0.0
    org_used_minutes: float = 0.0
    usd_to_inr: float = USD_TO_INR

    def can_start(self, *, org_entitled: bool) -> tuple[bool, str]:
        if not self.config.enabled:
            return False, "disabled"
        if not org_entitled:
            return False, "not_entitled"
        if self.used_minutes >= self.config.max_minutes_per_session:
            return False, "session_cap"
        if self.org_used_minutes >= self.config.max_minutes_per_org_month:
            return False, "org_cap"
        return True, "ok"

    def add_audio_ms(self, audio_ms: int) -> bool:
        """Meter audio; False means the cap is hit and the caller must fall back."""
        minutes = max(0, int(audio_ms)) / 60_000
        if self.used_minutes + minutes > self.config.max_minutes_per_session:
            self.used_minutes = self.config.max_minutes_per_session
            return False
        if self.org_used_minutes + minutes > self.config.max_minutes_per_org_month:
            self.org_used_minutes = self.config.max_minutes_per_org_month
            return False
        self.used_minutes += minutes
        self.org_used_minutes += minutes
        return True

    def cost_inr(self) -> float:
        return round(self.used_minutes * self.config.usd_per_minute * self.usd_to_inr, 4)

    def snapshot(self) -> dict:
        return {
            "used_minutes": round(self.used_minutes, 3),
            "org_used_minutes": round(self.org_used_minutes, 3),
            "cost_inr": self.cost_inr(),
            "session_cap_minutes": self.config.max_minutes_per_session,
        }


class S2SAdapter(Protocol):
    name: str

    def stream(self, pcm: bytes) -> AsyncIterator[dict]: ...

    async def cancel(self) -> None: ...


class FakeS2SAdapter:
    """Deterministic adapter used by tests and local smoke runs."""

    name = "fake"

    def __init__(self) -> None:
        self.bytes_sent = 0
        self.cancelled = False

    async def stream(self, pcm: bytes) -> AsyncIterator[dict]:
        self.bytes_sent += len(pcm)
        yield {"type": "audio_out", "pcm": b"\x00\x01" * 320}
        yield {"type": "transcript", "text": "hello"}

    async def cancel(self) -> None:
        self.cancelled = True


# --------------------------------------------------------------------------- #
# Realtime transport + provider codecs
# --------------------------------------------------------------------------- #

class S2SConnection(Protocol):
    async def send_text(self, text: str) -> None: ...

    async def recv(self) -> str | bytes: ...

    async def close(self) -> None: ...


class S2STransport(Protocol):
    async def connect(self, url: str, headers: dict[str, str]) -> S2SConnection: ...


def gemini_setup_message(*, model: str, system_instruction: str | None = None, voice: str | None = None) -> dict:
    setup: dict = {
        "model": model if str(model).startswith("models/") else f"models/{model}",
        "generationConfig": {"responseModalities": ["AUDIO"]},
        "inputAudioTranscription": {},
        "outputAudioTranscription": {},
    }
    if voice:
        setup["generationConfig"]["speechConfig"] = {
            "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}
        }
    if system_instruction:
        setup["systemInstruction"] = {"parts": [{"text": system_instruction}]}
    return {"setup": setup}


def gemini_audio_message(pcm: bytes, *, sample_rate: int = 16_000) -> dict:
    """Current Live API shape: realtimeInput.audio (not mediaChunks)."""
    return {
        "realtimeInput": {
            "audio": {
                "mimeType": f"audio/pcm;rate={sample_rate}",
                "data": base64.b64encode(pcm).decode("ascii"),
            }
        }
    }


def gemini_text_message(text: str) -> dict:
    return {"realtimeInput": {"text": str(text)}}


def parse_gemini_message(payload: dict) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    events: list[dict] = []
    # setupComplete is an empty object `{}` on the wire, so test for the key.
    if "setupComplete" in payload:
        events.append({"type": "setup_complete"})
    server = payload.get("serverContent") or {}
    if not isinstance(server, dict):
        return events
    candidate = (server.get("inputTranscription") or {}).get("text")
    if candidate:
        events.append({"type": "transcript", "role": "candidate", "text": str(candidate)})
    interviewer = (server.get("outputTranscription") or {}).get("text")
    if interviewer:
        events.append({"type": "transcript", "role": "interviewer", "text": str(interviewer)})
    for part in ((server.get("modelTurn") or {}).get("parts") or []):
        inline = (part or {}).get("inlineData") or {}
        data = inline.get("data")
        if data:
            events.append({
                "type": "audio_out",
                "pcm": base64.b64decode(data),
                "mime": str(inline.get("mimeType") or ""),
            })
    if server.get("interrupted"):
        events.append({"type": "interrupted"})
    if server.get("turnComplete"):
        events.append({"type": "turn_complete"})
    return events


def openai_session_update(
    *,
    model: str | None = None,
    instructions: str | None = None,
    voice: str = "alloy",
) -> dict:
    session: dict = {
        "modalities": ["audio", "text"],
        "input_audio_format": "pcm16",
        "output_audio_format": "pcm16",
        "voice": voice,
        "turn_detection": {"type": "server_vad"},
    }
    if model:
        session["model"] = model
    if instructions:
        session["instructions"] = instructions
    return {"type": "session.update", "session": session}


def openai_audio_append(pcm: bytes) -> dict:
    return {
        "type": "input_audio_buffer.append",
        "audio": base64.b64encode(pcm).decode("ascii"),
    }


def parse_openai_message(payload: dict) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    kind = str(payload.get("type") or "")
    if kind == "response.audio.delta":
        return [{"type": "audio_out", "pcm": base64.b64decode(payload.get("delta") or "")}]
    if kind == "response.audio_transcript.delta":
        return [{"type": "transcript", "role": "interviewer", "text": str(payload.get("delta") or "")}]
    if kind == "conversation.item.input_audio_transcription.completed":
        return [{"type": "transcript", "role": "candidate", "text": str(payload.get("transcript") or "")}]
    if kind == "input_audio_buffer.speech_started":
        return [{"type": "speech_started"}]
    if kind == "response.done":
        return [{"type": "turn_complete"}]
    if kind == "error":
        detail = payload.get("error") or {}
        return [{"type": "error", "message": str(detail.get("message") or detail or "provider error")}]
    return []


class GeminiLiveCodec:
    name = "gemini_live"
    URL = (
        "wss://generativelanguage.googleapis.com/ws/"
        "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
    )

    def __init__(self, *, model: str = "gemini-4-live", voice: str = "Aoede") -> None:
        self.model = model
        self.voice = voice

    def connect_url(self, api_key: str) -> str:
        return f"{self.URL}?key={api_key}"

    def headers(self, api_key: str) -> dict[str, str]:
        return {}

    def setup_messages(self, *, instructions: str | None = None) -> list[dict]:
        return [gemini_setup_message(model=self.model, system_instruction=instructions, voice=self.voice)]

    def audio_message(self, pcm: bytes) -> dict:
        return gemini_audio_message(pcm)

    def parse(self, payload: dict) -> list[dict]:
        return parse_gemini_message(payload)


class OpenAIRealtimeCodec:
    name = "openai_realtime"
    URL = "wss://api.openai.com/v1/realtime"

    def __init__(self, *, model: str = "gpt-4o-realtime-preview", voice: str = "alloy") -> None:
        self.model = model
        self.voice = voice

    def connect_url(self, api_key: str) -> str:
        return f"{self.URL}?model={self.model}"

    def headers(self, api_key: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {api_key}",
            "OpenAI-Beta": "realtime=v1",
        }

    def setup_messages(self, *, instructions: str | None = None) -> list[dict]:
        return [openai_session_update(model=self.model, instructions=instructions, voice=self.voice)]

    def audio_message(self, pcm: bytes) -> dict:
        return openai_audio_append(pcm)

    def parse(self, payload: dict) -> list[dict]:
        return parse_openai_message(payload)


class RealtimeS2SSession:
    """Thin session over an injectable transport; no network code in tests."""

    def __init__(self, codec, connection: S2SConnection) -> None:
        self.codec = codec
        self.connection = connection

    async def start(self, instructions: str | None = None) -> None:
        for message in self.codec.setup_messages(instructions=instructions):
            await self.connection.send_text(json.dumps(message))

    async def send_audio(self, pcm: bytes) -> None:
        await self.connection.send_text(json.dumps(self.codec.audio_message(pcm)))

    async def receive(self) -> list[dict]:
        raw = await self.connection.recv()
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return []
        if not isinstance(payload, dict):
            return []
        return self.codec.parse(payload)

    async def close(self) -> None:
        await self.connection.close()


async def open_realtime_session(
    codec,
    api_key: str,
    transport: S2STransport,
    *,
    instructions: str | None = None,
) -> RealtimeS2SSession:
    connection = await transport.connect(codec.connect_url(api_key), codec.headers(api_key))
    session = RealtimeS2SSession(codec, connection)
    await session.start(instructions)
    return session
