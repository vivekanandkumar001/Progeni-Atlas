"""Regression tests for the adaptive energy VAD.

The bug: low-volume speech has peaks loud enough to start a turn but valleys
below the fixed 0.008 end threshold, so the 800 ms hangover expired mid-answer
and the interviewer replied prematurely. The adaptive end threshold follows
the ambient noise floor instead of a fixed value.
"""
import math
import struct

from agent_runtime.vad import EnergyVad, EnergyVadConfig, VadEventType

RATE = 16000
FRAME_SAMPLES = 320  # 20 ms PCM16 mono
FRAME_BYTES = FRAME_SAMPLES * 2


def _tone(rms: float, ms: int, freq: float = 220.0) -> bytes:
    """PCM16 mono tone whose root-mean-square equals ``rms`` (0..1)."""
    total = int(RATE * ms / 1000)
    amplitude = rms * math.sqrt(2) * 32767
    out = bytearray()
    for start in range(0, total, FRAME_SAMPLES):
        count = min(FRAME_SAMPLES, total - start)
        samples = [
            int(amplitude * math.sin(2 * math.pi * freq * (start + i) / RATE))
            for i in range(count)
        ]
        out += struct.pack(f"<{count}h", *samples)
    return bytes(out)


def _feed(vad, pcm: bytes) -> list:
    events = []
    for index, offset in enumerate(range(0, len(pcm), FRAME_BYTES)):
        event = vad.process(pcm[offset:offset + FRAME_BYTES], index * 20)
        if event:
            events.append(event)
    return events


def _ends(events) -> list:
    return [event for event in events if event.type is VadEventType.SPEECH_END]


def _low_volume_speech() -> bytes:
    """Louder onset (starts the turn), then a quiet speaker sustained at
    0.004 RMS - below the legacy fixed end threshold of 0.008."""
    return _tone(0.02, 120) + _tone(0.004, 3000)


def test_low_volume_valleys_do_not_end_speech_early():
    pcm = _tone(0.0002, 200) + _low_volume_speech() + _tone(0.0002, 1200)
    speech_end_ms = 200 + 120 + 3000

    events = _feed(EnergyVad(), pcm)
    ends = _ends(events)
    assert len(ends) == 1
    assert ends[0].ts_ms >= speech_end_ms, "SPEECH_END fired while the candidate was still talking"

    # The legacy fixed thresholds reproduce the bug this test guards against.
    legacy = EnergyVad(EnergyVadConfig(adapt_enabled=False))
    legacy_ends = _ends(_feed(legacy, pcm))
    assert len(legacy_ends) == 1
    assert legacy_ends[0].ts_ms < speech_end_ms


def test_steady_ambient_noise_does_not_start_speech():
    events = _feed(EnergyVad(), _tone(0.006, 5000))
    assert not [e for e in events if e.type is VadEventType.SPEECH_START]


def test_reset_keeps_learned_noise_floor():
    vad = EnergyVad()
    _feed(vad, _tone(0.0002, 200))
    floor = vad.noise_floor
    assert floor < EnergyVadConfig().noise_floor_init
    vad.reset()
    assert vad.noise_floor == floor
    assert vad.in_speech is False
