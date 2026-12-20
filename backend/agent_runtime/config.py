"""Environment-driven configuration for the agent runtime.

Everything has a safe local default so importing/starting the service never
requires Mongo or a provider key. Production must set
``AGENT_AUDIO_TOKEN_SECRET``; otherwise the WS endpoint refuses connections.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class AgentConfig:
    env: str
    audio_token_secret: str
    audio_token_ttl_seconds: int
    ws_url: str
    echo_audio: bool
    max_frame_bytes: int
    heartbeat_seconds: int
    reorder_window: int
    resume_token_ttl_seconds: int
    allow_insecure: bool
    require_mongo: bool
    force_memory: bool
    voice_loop: bool
    require_voice_loop: bool
    vad_engine: str
    silero_model_path: str
    vad_strict: bool
    max_frame_rate: int
    model_policy: str
    routing_ab_percent: int
    model_routine: str
    model_escalate: str
    session_budget_inr: float
    wrapup_seconds: float = 600.0
    hard_disconnect_seconds: float = 630.0

    @property
    def is_configured(self) -> bool:
        """True when the audio channel can be authenticated."""
        return bool(self.audio_token_secret) or self.allow_insecure

    def validate(self) -> None:
        """Fail fast on unsafe production combinations (called at startup).

        Dev keeps every lenient default; ``AGENT_ENV=prod`` requires the
        settings that make the interviewer real, authenticated and observable.
        """
        if self.env != "prod":
            return
        problems = []
        if not self.is_configured:
            problems.append("AGENT_AUDIO_TOKEN_SECRET must be set")
        if not self.voice_loop:
            problems.append("AGENT_VOICE_LOOP must be enabled")
        if not self.require_voice_loop:
            problems.append("AGENT_REQUIRE_VOICE_LOOP must be enabled")
        if str(self.vad_engine).strip().lower() == "silero" and not self.vad_strict:
            problems.append("AGENT_VAD_STRICT must be enabled when AGENT_VAD_ENGINE=silero")
        if problems:
            raise RuntimeError("Unsafe production agent config: " + "; ".join(problems))


def _default_silero_path() -> str:
    """Explicit AGENT_SILERO_MODEL_PATH, else the checked-out model if present."""
    explicit = (os.environ.get("AGENT_SILERO_MODEL_PATH") or "").strip()
    if explicit:
        return explicit
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidate = os.path.join(backend_dir, "models", "silero_vad.onnx")
    return candidate if os.path.exists(candidate) else ""


def load_config() -> AgentConfig:
    return AgentConfig(
        env=(os.environ.get("AGENT_ENV") or "dev").strip().lower(),
        audio_token_secret=(os.environ.get("AGENT_AUDIO_TOKEN_SECRET") or "").strip(),
        audio_token_ttl_seconds=_int("AGENT_AUDIO_TOKEN_TTL_SECONDS", 60),
        ws_url=(os.environ.get("AGENT_WS_URL") or "").strip(),
        echo_audio=_bool("AGENT_ECHO", True),
        max_frame_bytes=_int("AGENT_MAX_FRAME_BYTES", 2048),
        heartbeat_seconds=_int("AGENT_HEARTBEAT_SECONDS", 30),
        reorder_window=_int("AGENT_REORDER_WINDOW", 64),
        resume_token_ttl_seconds=_int("AGENT_RESUME_TOKEN_TTL_SECONDS", 3600),
        allow_insecure=_bool("AGENT_ALLOW_INSECURE", False),
        require_mongo=_bool("AGENT_REQUIRE_MONGO", False),
        force_memory=_bool("AGENT_FORCE_MEMORY", False),
        voice_loop=_bool("AGENT_VOICE_LOOP", False),
        # Fail startup instead of silently running echo-only in production.
        require_voice_loop=_bool("AGENT_REQUIRE_VOICE_LOOP", False),
        # Silero by default (P0); create_vad() falls back to energy with a
        # warning + metric if the ONNX model is missing.
        vad_engine=(os.environ.get("AGENT_VAD_ENGINE") or "silero").strip(),
        silero_model_path=_default_silero_path(),
        # Strict: fail loudly instead of silently falling back to energy VAD.
        vad_strict=_bool("AGENT_VAD_STRICT", False),
        max_frame_rate=_int("AGENT_MAX_FRAME_RATE", 100),
        model_policy=(os.environ.get("AGENT_MODEL_POLICY") or "static").strip().lower(),
        routing_ab_percent=_int("AGENT_ROUTING_AB_PERCENT", 0),
        model_routine=(
            os.environ.get("AGENT_MODEL_ROUTINE")
            or os.environ.get("GEMINI_MODEL")
            or "gemini-2.0-flash"
        ).strip(),
        model_escalate=(
            os.environ.get("AGENT_MODEL_ESCALATE")
            or os.environ.get("GEMINI_MODEL")
            or "gemini-2.5-flash"
        ).strip(),
        session_budget_inr=max(0.0, _float("AGENT_SESSION_BUDGET_INR", 3.50)),
        wrapup_seconds=max(0.0, _float("AGENT_WRAPUP_SECONDS", 600.0)),
        hard_disconnect_seconds=max(0.0, _float("AGENT_HARD_DISCONNECT_SECONDS", 630.0)),
    )
