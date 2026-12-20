"""Hinglish routing and prosody profiles are pure and deterministic."""

from agent_runtime.tts import prosody_for, split_code_mixed


def test_pure_english_is_one_segment():
    assert split_code_mixed("Let us discuss your project") == [("Let us discuss your project", "en")]


def test_hinglish_lexicon_routes_to_hindi_voice():
    segments = split_code_mixed("So matlab the queue is bounded")
    assert [lang for _, lang in segments] == ["en", "hi", "en"]
    assert segments[1][0] == "मतलब"


def test_devanagari_routes_to_hindi_voice():
    segments = split_code_mixed("Great answer. मैं ठीक हूँ")
    assert segments[-1][1] == "hi"
    assert "मैं" in segments[-1][0]


def test_punctuation_only_spans_never_stand_alone():
    segments = split_code_mixed("Great answer. मैं ठीक हूँ.")
    assert segments
    assert all(any(ch.isalnum() for ch in span) for span, _ in segments)


def test_adjacent_hindi_spans_merge():
    segments = split_code_mixed("haan bilkul")
    assert len(segments) == 1
    assert segments[0][1] == "hi"


def test_empty_text_has_no_segments():
    assert split_code_mixed("") == []


def test_prosody_profiles():
    assert prosody_for("Why did you choose Kafka?")["rate"] == "-2%"
    assert prosody_for("Nice work!")["rate"] == "-4%"
    assert prosody_for("x" * 120)["rate"] == "-3%"
