"""Server-side voice activity detection.

Two engines behind one interface:

* ``SileroVad`` - ONNX Silero (needs ``onnxruntime`` + the model file, which is
  downloaded by ``backend/scripts/fetch_silero_vad.py``, never committed).
  Falls back to the energy detector when either is missing, so the voice loop
  always runs.
* ``EnergyVad`` - frame RMS with onset/hangover hysteresis, mirroring the
  browser defaults in the users web app's media module.

Frames are 20 ms PCM16 mono 16 kHz (320 samples / 640 bytes).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any


def _env_ms(name: str, default: int) -> int:
    import os

    try:
        return max(0, int(os.environ.get(name, default) or default))
    except (TypeError, ValueError):
        return default

try:
    import numpy as _np  # type: ignore
except ImportError:
    _np = None


class VadEventType(str, Enum):
    SPEECH_START = "speech_start"
    SPEECH_END = "speech_end"


@dataclass(frozen=True)
class VadEvent:
    type: VadEventType
    ts_ms: int


def frame_rms(pcm: bytes) -> float:
    """Root-mean-square of a PCM16 frame, normalised to 0..1."""
    count = len(pcm) // 2
    if count <= 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm[: count * 2])
    mean_square = sum(sample * sample for sample in samples) / count
    return (mean_square ** 0.5) / 32768.0


@dataclass(frozen=True)
class EnergyVadConfig:
    # Absolute bounds. speech_start_rms is the lower bound of the start
    # threshold; speech_end_rms is used verbatim when adapt_enabled is False.
    speech_start_rms: float = 0.015
    speech_end_rms: float = 0.008
    onset_ms: int = 120
    hangover_ms: int = 800
    frame_ms: int = 20
    # Adaptive thresholds: the end threshold follows the tracked ambient noise
    # floor so quiet, low-volume speech is not cut off mid-answer, while a
    # noisy room still raises the bar. The start threshold only ever moves UP
    # from speech_start_rms, so sensitivity never exceeds the legacy default.
    adapt_enabled: bool = True
    noise_start_factor: float = 5.0
    noise_end_factor: float = 2.5
    min_end_rms: float = 0.0025
    noise_floor_init: float = 0.0005
    noise_down_alpha: float = 0.25    # adapt down fast (silence is the floor)
    noise_up_alpha: float = 0.0005    # adapt up very slowly (speech is not noise)


class EnergyVad:
    engine = "energy"

    def __init__(self, config: EnergyVadConfig | None = None) -> None:
        self.config = config or EnergyVadConfig()
        self.in_speech = False
        self._voiced_ms = 0
        self._silence_ms = 0
        self._noise_floor = self.config.noise_floor_init

    @property
    def noise_floor(self) -> float:
        return self._noise_floor

    def _track_noise(self, rms: float) -> None:
        """Asymmetric EMA: fast down, very slow up, and no upward drift while
        the candidate is speaking (their voice is not ambient noise)."""
        cfg = self.config
        if rms < self._noise_floor:
            self._noise_floor += cfg.noise_down_alpha * (rms - self._noise_floor)
        elif not self.in_speech:
            self._noise_floor += cfg.noise_up_alpha * (rms - self._noise_floor)
        self._noise_floor = max(self._noise_floor, 1e-5)

    def _thresholds(self) -> tuple[float, float]:
        cfg = self.config
        if not cfg.adapt_enabled:
            return cfg.speech_start_rms, cfg.speech_end_rms
        return (
            max(cfg.speech_start_rms, self._noise_floor * cfg.noise_start_factor),
            max(cfg.min_end_rms, self._noise_floor * cfg.noise_end_factor),
        )

    def process(self, pcm: bytes, ts_ms: int) -> VadEvent | None:
        rms = frame_rms(pcm)
        self._track_noise(rms)
        start_rms, end_rms = self._thresholds()
        cfg = self.config
        if not self.in_speech:
            if rms >= start_rms:
                self._voiced_ms += cfg.frame_ms
                if self._voiced_ms >= cfg.onset_ms:
                    self.in_speech = True
                    self._silence_ms = 0
                    return VadEvent(VadEventType.SPEECH_START, ts_ms)
            else:
                self._voiced_ms = 0
        else:
            if rms >= end_rms:
                self._silence_ms = 0
            else:
                self._silence_ms += cfg.frame_ms
                if self._silence_ms >= cfg.hangover_ms:
                    self.in_speech = False
                    self._voiced_ms = 0
                    return VadEvent(VadEventType.SPEECH_END, ts_ms)
        return None

    def reset(self) -> None:
        """Reset per-turn speech state; the learned room noise floor survives -
        the room does not change between questions."""
        self.in_speech = False
        self._voiced_ms = 0
        self._silence_ms = 0


class SileroVad:
    """Silero VAD v5 ONNX wrapper with an energy fallback.

    v5 is stateful and expects exactly 512 new samples plus the previous 64
    samples as context (576 total). Incoming 20 ms frames (320 samples) are
    therefore buffered into 512-sample windows; feeding a padded 320-sample
    frame without context makes the model output ~0.03 on clear speech.

    The inference graph is deliberately thin and injectable: tests pass a fake
    ``session`` object, production passes the real ONNX session.
    """

    engine = "silero"
    WINDOW_SAMPLES = 512
    CONTEXT_SAMPLES = 64
    _WINDOW_BYTES = WINDOW_SAMPLES * 2
    WINDOW_MS = 32  # 512 samples at 16 kHz

    def __init__(
        self,
        model_path: str | Path | None = None,
        *,
        threshold: float | None = None,
        fallback: EnergyVad | None = None,
        session: Any | None = None,
    ) -> None:
        import os

        if threshold is None:
            try:
                threshold = float(os.environ.get("AGENT_VAD_THRESHOLD", "0.5") or 0.5)
            except (TypeError, ValueError):
                threshold = 0.5
        self.threshold = threshold
        # Hysteresis: a single noisy window must not open a turn, and a breath
        # must not end it. Silero itself is stateless per window.
        self._onset_ms = _env_ms("AGENT_VAD_ONSET_MS", 150)
        self._hangover_ms = _env_ms("AGENT_VAD_HANGOVER_MS", 600)
        self._voiced_ms = 0
        self._silence_ms = 0
        self._fallback = fallback or EnergyVad()
        self._session = session
        self._sr = 16_000
        self._state: Any = None
        self._pending = b""
        self._context: Any = None
        if self._session is None and model_path:
            self._session = self._load_session(model_path)

    @staticmethod
    def _load_session(model_path: str | Path) -> Any | None:
        try:
            import onnxruntime as ort  # type: ignore

            return ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        except Exception:
            return None

    @property
    def using_silero(self) -> bool:
        return self._session is not None

    def _infer(self, samples: Any) -> float:
        if _np is None:
            raise RuntimeError("numpy is required for SileroVad inference")
        if self._state is None:
            self._state = _np.zeros((2, 1, 128), dtype="float32")
        audio = samples.astype("float32").reshape(1, -1)
        sr = _np.array(self._sr, dtype="int64")
        out, self._state = self._session.run(None, {"input": audio, "state": self._state, "sr": sr})
        return float(out[0][0])

    def _consume_window(self, chunk: bytes, ts_ms: int) -> VadEvent | None:
        if _np is None:
            raise RuntimeError("numpy is required for SileroVad inference")
        if self._context is None:
            self._context = _np.zeros(self.CONTEXT_SAMPLES, dtype="float32")
        samples = _np.frombuffer(chunk, dtype="<i2").astype("float32") / 32768.0
        probability = self._infer(_np.concatenate([self._context, samples]))
        self._context = samples[-self.CONTEXT_SAMPLES:]
        speaking = probability >= self.threshold

        if speaking:
            self._voiced_ms += self.WINDOW_MS
            self._silence_ms = 0
        else:
            self._silence_ms += self.WINDOW_MS
            self._voiced_ms = 0

        was_speaking = self._fallback.in_speech
        if not was_speaking and self._voiced_ms >= self._onset_ms:
            self._fallback.in_speech = True
            return VadEvent(VadEventType.SPEECH_START, ts_ms)
        if was_speaking and self._silence_ms >= self._hangover_ms:
            self._fallback.in_speech = False
            return VadEvent(VadEventType.SPEECH_END, ts_ms)
        return None

    def process(self, pcm: bytes, ts_ms: int) -> VadEvent | None:
        if self._session is None:
            return self._fallback.process(pcm, ts_ms)
        try:
            self._pending += pcm
            event = None
            while len(self._pending) >= self._WINDOW_BYTES:
                chunk, self._pending = self._pending[: self._WINDOW_BYTES], self._pending[self._WINDOW_BYTES:]
                event = self._consume_window(chunk, ts_ms) or event
            return event
        except Exception:
            self._pending = b""
            return self._fallback.process(pcm, ts_ms)

    @property
    def in_speech(self) -> bool:
        return self._fallback.in_speech

    def reset(self) -> None:
        self._fallback.reset()
        self._state = None
        self._pending = b""
        self._context = None
        self._voiced_ms = 0
        self._silence_ms = 0


def create_vad(
    engine: str = "energy",
    *,
    model_path: str | Path | None = None,
    strict: bool = False,
) -> EnergyVad | SileroVad:
    """Factory used by the runtime: unknown/unavailable engines degrade to energy.

    When ``strict`` is set and Silero was explicitly requested but its ONNX
    model/runtime is unavailable, raise instead of silently falling back to the
    energy detector - the energy detector misjudges low-volume speech and must
    never silently grade a production candidate.
    """
    if str(engine or "").strip().lower() == "silero":
        vad = SileroVad(model_path=model_path)
        if strict and not vad.using_silero:
            raise RuntimeError(
                "AGENT_VAD_ENGINE=silero but the Silero ONNX model/runtime is "
                "unavailable; refusing to fall back to the energy detector "
                "(set AGENT_VAD_STRICT=0 to allow the fallback)"
            )
        return vad
    return EnergyVad()
