"""Server-side voice activity detection.

Two engines behind one interface:

* ``SileroVad`` - ONNX Silero (needs ``onnxruntime`` + the model file, which is
  downloaded by ``backend/scripts/fetch_silero_vad.py``, never committed).
  Falls back to the energy detector when either is missing, so the voice loop
  always runs.
* ``EnergyVad`` - frame RMS with onset/hangover hysteresis, mirroring the
  browser defaults in ``frontend/web/src/lib/media/vad.ts``.

Frames are 20 ms PCM16 mono 16 kHz (320 samples / 640 bytes).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any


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
    speech_start_rms: float = 0.015
    speech_end_rms: float = 0.008
    onset_ms: int = 120
    hangover_ms: int = 800
    frame_ms: int = 20


class EnergyVad:
    engine = "energy"

    def __init__(self, config: EnergyVadConfig | None = None) -> None:
        self.config = config or EnergyVadConfig()
        self.in_speech = False
        self._voiced_ms = 0
        self._silence_ms = 0

    def process(self, pcm: bytes, ts_ms: int) -> VadEvent | None:
        rms = frame_rms(pcm)
        cfg = self.config
        if not self.in_speech:
            if rms >= cfg.speech_start_rms:
                self._voiced_ms += cfg.frame_ms
                if self._voiced_ms >= cfg.onset_ms:
                    self.in_speech = True
                    self._silence_ms = 0
                    return VadEvent(VadEventType.SPEECH_START, ts_ms)
            else:
                self._voiced_ms = 0
        else:
            if rms >= cfg.speech_end_rms:
                self._silence_ms = 0
            else:
                self._silence_ms += cfg.frame_ms
                if self._silence_ms >= cfg.hangover_ms:
                    self.in_speech = False
                    self._voiced_ms = 0
                    return VadEvent(VadEventType.SPEECH_END, ts_ms)
        return None

    def reset(self) -> None:
        self.in_speech = False
        self._voiced_ms = 0
        self._silence_ms = 0


class SileroVad:
    """Silero VAD v5 ONNX wrapper with an energy fallback.

    The inference graph is deliberately thin and injectable: tests pass a fake
    ``session`` object, production passes the real ONNX session.
    """

    engine = "silero"
    WINDOW_SAMPLES = 512

    def __init__(
        self,
        model_path: str | Path | None = None,
        *,
        threshold: float = 0.5,
        fallback: EnergyVad | None = None,
        session: Any | None = None,
    ) -> None:
        self.threshold = threshold
        self._fallback = fallback or EnergyVad()
        self._session = session
        self._sr = 16_000
        self._state: Any = None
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
        if self._state is None:
            import numpy as np  # type: ignore

            self._state = np.zeros((2, 1, 128), dtype="float32")
        import numpy as np  # type: ignore

        audio = samples.astype("float32").reshape(1, -1)
        sr = np.array(self._sr, dtype="int64")
        out, self._state = self._session.run(None, {"input": audio, "state": self._state, "sr": sr})
        return float(out[0][0])

    def process(self, pcm: bytes, ts_ms: int) -> VadEvent | None:
        if self._session is None:
            return self._fallback.process(pcm, ts_ms)
        try:
            import numpy as np  # type: ignore

            samples = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
            if samples.size < self.WINDOW_SAMPLES:
                samples = np.pad(samples, (0, self.WINDOW_SAMPLES - samples.size))
            probability = self._infer(samples[: self.WINDOW_SAMPLES])
        except Exception:
            return self._fallback.process(pcm, ts_ms)
        speaking = probability >= self.threshold
        was_speaking = self._fallback.in_speech
        if speaking and not was_speaking:
            self._fallback.in_speech = True
            return VadEvent(VadEventType.SPEECH_START, ts_ms)
        if not speaking and was_speaking:
            self._fallback.in_speech = False
            return VadEvent(VadEventType.SPEECH_END, ts_ms)
        return None

    @property
    def in_speech(self) -> bool:
        return self._fallback.in_speech

    def reset(self) -> None:
        self._fallback.reset()
        self._state = None


def create_vad(engine: str = "energy", *, model_path: str | Path | None = None) -> EnergyVad | SileroVad:
    """Factory used by the runtime: unknown/unavailable engines degrade to energy."""
    if str(engine or "").strip().lower() == "silero":
        return SileroVad(model_path=model_path)
    return EnergyVad()
