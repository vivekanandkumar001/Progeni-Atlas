"""Wire protocol v1 for the interviewer agent.

Control plane: JSON text messages.
Media plane: binary frames with a fixed 10-byte header::

    kind(1) | version(1) | seq(uint32) | ts_ms(uint32) | PCM16 payload

``kind`` is 1 for candidate audio (client -> server) and 2 for agent audio
(server -> client). PCM is mono 16 kHz little-endian signed 16-bit; a 20 ms
frame is 320 samples = 640 bytes.
"""
from __future__ import annotations

import json
import struct
import time
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

PROTOCOL_VERSION = 1

KIND_AUDIO_IN = 1
KIND_AUDIO_OUT = 2
_VALID_KINDS = (KIND_AUDIO_IN, KIND_AUDIO_OUT)

HEADER = struct.Struct(">BBII")  # kind, version, seq, ts_ms
HEADER_BYTES = HEADER.size
PCM_SAMPLE_RATE = 16_000
FRAME_MS = 20
FRAME_SAMPLES = PCM_SAMPLE_RATE * FRAME_MS // 1000  # 320
FRAME_BYTES = FRAME_SAMPLES * 2  # 640
MAX_FRAME_BYTES = 2048


class ProtocolError(Exception):
    """Malformed or unsupported wire data."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class AudioFrame:
    kind: int
    seq: int
    ts_ms: int
    pcm: bytes

    @property
    def samples(self) -> int:
        return len(self.pcm) // 2


def encode_audio_frame(kind: int, seq: int, pcm: bytes, *, ts_ms: int | None = None) -> bytes:
    if kind not in _VALID_KINDS:
        raise ProtocolError("BAD_KIND", f"unknown audio kind: {kind}")
    if not pcm:
        raise ProtocolError("EMPTY_FRAME", "audio frame has no payload")
    if len(pcm) % 2:
        raise ProtocolError("ODD_PAYLOAD", "PCM16 payload must be an even number of bytes")
    if len(pcm) > MAX_FRAME_BYTES:
        raise ProtocolError("FRAME_TOO_LARGE", f"audio frame exceeds {MAX_FRAME_BYTES} bytes")
    if seq < 0 or seq > 0xFFFFFFFF:
        raise ProtocolError("BAD_SEQ", "seq must be a uint32")
    ts = int(ts_ms if ts_ms is not None else time.time() * 1000) & 0xFFFFFFFF
    return HEADER.pack(kind, PROTOCOL_VERSION, seq, ts) + pcm


def decode_audio_frame(raw: bytes) -> AudioFrame:
    if len(raw) <= HEADER_BYTES:
        raise ProtocolError("SHORT_FRAME", "binary frame is shorter than the header")
    if len(raw) > HEADER_BYTES + MAX_FRAME_BYTES:
        raise ProtocolError("FRAME_TOO_LARGE", f"audio frame exceeds {MAX_FRAME_BYTES} bytes")
    kind, version, seq, ts_ms = HEADER.unpack_from(raw)
    if version != PROTOCOL_VERSION:
        raise ProtocolError("BAD_VERSION", f"unsupported protocol version: {version}")
    if kind not in _VALID_KINDS:
        raise ProtocolError("BAD_KIND", f"unknown audio kind: {kind}")
    pcm = raw[HEADER_BYTES:]
    if not pcm or len(pcm) % 2:
        raise ProtocolError("BAD_PAYLOAD", "PCM16 payload must be non-empty and even")
    return AudioFrame(kind=kind, seq=seq, ts_ms=ts_ms, pcm=pcm)


# --------------------------------------------------------------------------- #
# Control messages
# --------------------------------------------------------------------------- #

class Hello(BaseModel):
    type: Literal["hello"] = "hello"
    protocol_version: int = PROTOCOL_VERSION
    session_id: str
    last_ack_seq: int = 0
    resume_token: str | None = None


class HelloAck(BaseModel):
    type: Literal["hello_ack"] = "hello_ack"
    session_id: str
    protocol_version: int = PROTOCOL_VERSION
    server_time_ms: int
    state: str
    resumed: bool = False
    replayed_until: int = 0
    # Next inbound audio seq the server will accept. The client aligns its
    # seq counter to this after a refresh/reconnect instead of restarting at 0.
    next_expected: int = 0


class Ack(BaseModel):
    type: Literal["ack"] = "ack"
    seq: int
    duplicates: int = 0
    gaps: int = 0


class StateMsg(BaseModel):
    type: Literal["state"] = "state"
    session_id: str
    state: str
    turn_index: int = 1
    question_id: str | None = None
    question: str | None = None
    updated_at_ms: int


class PlaybackAck(BaseModel):
    type: Literal["playback_ack"] = "playback_ack"
    utterance_id: int
    seq: int


class StartTurn(BaseModel):
    """Open a voice-loop turn with the question the candidate must answer."""

    type: Literal["start_turn"] = "start_turn"
    question_id: str
    question: str
    context: dict[str, Any] = Field(default_factory=dict)


class MemoryMsg(BaseModel):
    """Reconnect hydration: recent turns, asked questions and language.

    Sent without starting a turn, so a resumed session keeps its context even
    when the question is already in flight or the pod changed.
    """

    type: Literal["memory"] = "memory"
    memory: dict[str, Any] = Field(default_factory=dict)


class ProctoringEventMsg(BaseModel):
    """One disclosed proctoring signal forwarded by the room."""

    type: Literal["proctoring_event"] = "proctoring_event"
    event_type: str
    detail: str = ""
    severity: str = "low"
    ts_ms: int = 0


class PingMsg(BaseModel):
    type: Literal["ping"] = "ping"
    ts_ms: int


class PongMsg(BaseModel):
    type: Literal["pong"] = "pong"
    ts_ms: int


class ErrorMsg(BaseModel):
    type: Literal["error"] = "error"
    code: str
    message: str
    retryable: bool = False


CONTROL_MODELS: dict[str, type[BaseModel]] = {
    "hello": Hello,
    "ack": Ack,
    "playback_ack": PlaybackAck,
    "start_turn": StartTurn,
    "memory": MemoryMsg,
    "proctoring_event": ProctoringEventMsg,
    "ping": PingMsg,
    "pong": PongMsg,
}


def parse_control(raw: str | bytes) -> BaseModel:
    """Parse one JSON control message into its typed model."""
    try:
        data: Any = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ProtocolError("BAD_JSON", f"control message is not JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("type"), str):
        raise ProtocolError("BAD_CONTROL", "control message must be an object with a type")
    model = CONTROL_MODELS.get(data["type"])
    if model is None:
        raise ProtocolError("UNKNOWN_TYPE", f"unknown control type: {data['type']}")
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ProtocolError("BAD_CONTROL", f"invalid {data['type']} message: {exc.errors()[0]['msg']}") from exc


def dump_control(model: BaseModel) -> str:
    return model.model_dump_json(exclude_none=True)


def now_ms() -> int:
    return int(time.time() * 1000)
