"""Offline unit tests for the evaluation harness itself (no providers, no cost)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.common import Budget, normalize_words, percentile, summarize, word_error_rate

EVAL_DIR = Path(__file__).resolve().parent


def test_word_error_rate_basic_cases():
    assert word_error_rate("hello world", "hello world") == 0.0
    assert word_error_rate("hello world", "hello word") == 0.5
    assert word_error_rate("hello world", "") == 1.0
    assert word_error_rate("", "anything") is None
    # punctuation and case are normalised away
    assert word_error_rate("Please call Stella.", "please call stella") == 0.0


def test_normalize_words():
    assert normalize_words("It's a 16kHz mic, right?") == ["it's", "a", "16khz", "mic", "right"]


def test_percentile_and_summarize():
    values = [10.0, 20.0, 30.0, 40.0]
    assert percentile(values, 0) == 10.0
    assert percentile(values, 50) == 30.0  # nearest rank: index round(0.5 * 3) = 2
    assert percentile(values, 100) == 40.0
    assert percentile([], 50) is None
    summary = summarize(values)
    assert summary["n"] == 4
    assert summary["min"] == 10.0 and summary["max"] == 40.0


def test_budget_charges_and_raises():
    budget = Budget(limit_inr=1.0)
    budget.charge(0.4, "a")
    budget.charge(0.5, "b")
    assert budget.spent_inr == 0.9
    with pytest.raises(SystemExit):
        budget.charge(0.2, "c")


def test_fixture_manifest_is_complete_and_real_audio_only():
    spec = json.loads((EVAL_DIR / "fixtures.json").read_text(encoding="utf-8"))
    assert len(spec["speech"]) >= 14
    indian = [item for item in spec["speech"] if item["category"] == "indian_english"]
    assert len(indian) >= 8
    assert len(spec["noise"]) >= 3
    derived_types = {item["type"] for item in spec["derived"]}
    assert {"mix", "attenuate", "overlap"} <= derived_types
    total = len(spec["speech"]) + len(spec["noise"]) + len(spec["derived"])
    assert total >= 20
    # Every speech source is a real human recording, never a TTS fixture.
    assert all("speaker" in item for item in spec["speech"])
    assert "CC BY-NC-SA" in spec["license_notes"]["speech"]
    assert "MIT" in spec["license_notes"]["noise"]


def test_real_silero_detects_cached_speech():
    """Regression for the missing 64-sample context: real model, real speech.

    Skipped when the gitignored model or the downloaded fixture is absent.
    """
    from eval.common import CACHE_DIR, read_wav
    from eval.common import frames as frame_iter

    model = EVAL_DIR.parent / "models" / "silero_vad.onnx"
    fixture = CACHE_DIR / "wav" / "in_en_hindi_m_nagpur.wav"
    if not model.exists() or not fixture.exists():
        pytest.skip("real Silero model or fixture not cached in this checkout")

    from agent_runtime.vad import SileroVad

    vad = SileroVad(model_path=model)
    assert vad.using_silero is True
    pcm, _ = read_wav(fixture)
    detected = 0
    for index, frame in enumerate(frame_iter(pcm)):
        event = vad.process(frame, index * 20)
        if event is not None:
            detected += 1
    assert detected >= 1, "real Silero wrapper never detected speech in a real speech clip"
    assert vad.in_speech in (True, False)  # state is a real bool, not a crash


def test_quality_subset_is_separate_and_large_enough():
    subset = json.loads((EVAL_DIR / "quality" / "human_labeled_subset.json").read_text(encoding="utf-8"))
    assert len(subset["turns"]) >= 30
    assert "NOT FOUND" in subset["meta"]["label_provenance"]
    assert "UNVERIFIED" in subset["meta"]["human_authorship"]
    assert all(turn["label_source"].startswith("inherited") for turn in subset["turns"])
