"""VAD factory contract: degrade by default, fail loudly in strict mode.

The energy fallback misjudges low-volume speech (premature SPEECH_END), so a
production deployment that asked for Silero must not silently get energy VAD.
"""
import pytest

from agent_runtime.vad import EnergyVad, SileroVad, create_vad


class _FakeSession:
    """Only ``is not None`` matters for the ``using_silero`` property."""

    def run(self, *_args, **_kwargs):  # pragma: no cover - never called here
        raise AssertionError("inference must not run in this test")


def test_energy_engine_returns_energy_vad():
    assert isinstance(create_vad("energy"), EnergyVad)


def test_unknown_engine_degrades_to_energy():
    assert isinstance(create_vad("banana"), EnergyVad)


def test_silero_without_model_degrades_when_not_strict():
    vad = create_vad("silero", model_path=None)
    assert isinstance(vad, SileroVad)
    assert vad.using_silero is False


def test_silero_without_model_raises_when_strict():
    with pytest.raises(RuntimeError, match="refusing to fall back"):
        create_vad("silero", model_path=None, strict=True)


def test_silero_with_session_passes_strict(monkeypatch):
    monkeypatch.setattr(SileroVad, "_load_session", staticmethod(lambda _path: _FakeSession()))
    vad = create_vad("silero", model_path="fake.onnx", strict=True)
    assert isinstance(vad, SileroVad)
    assert vad.using_silero is True
