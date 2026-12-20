"""Cheap sanity checks for STT output.

Ambient noise makes batch STT emit long, repetitive nonsense. Scoring that as
an answer pollutes the dossier and the calibration set, so clearly degenerate
transcripts are rejected (the turn then asks the candidate to repeat).
"""
from __future__ import annotations

import re
from collections import Counter

_WORD = re.compile(r"[a-z']+")

# STT writes bracketed/musical markers for non-speech audio (a ringtone, TV,
# music). A transcript made only of those is not an answer.
_NON_SPEECH_MARKERS = re.compile(
    r"\[(?:music|applause|laughter|noise|silence|inaudible|background noise|phone ringing|ringing)\]"
    r"|\((?:music|applause|laughter|phone ringing|ringing|upbeat music)[^)]*\)"
    r"|[♪♫]+",
    re.IGNORECASE,
)


# Whisper emits these from a short noise blip. They are never a real answer to
# an interview question, so the turn should ask again instead of advancing.
_NON_ANSWER_BLIPS = frozenset({"okay", "ok", "hmm", "um", "uh", "thank you", "thanks", "hello", "hi"})


def is_non_answer_blip(text: str) -> bool:
    normalized = " ".join(str(text or "").lower().strip(" .,!?;:").split())
    return normalized in _NON_ANSWER_BLIPS


def is_low_quality_transcript(
    text: str,
    *,
    min_words: int = 15,
    min_unique_ratio: float = 0.30,
    max_bigram_repeat: int = 4,
) -> bool:
    """True when the transcript is degenerate (noise hallucination).

    Conservative on purpose: short answers are never rejected, and only
    non-speech-only output or extreme repetition / vocabulary collapse trips
    the guard.
    """
    raw = str(text or "")
    stripped = _NON_SPEECH_MARKERS.sub(" ", raw).strip(" .,!-")
    if raw.strip() and not stripped:
        return True
    words = _WORD.findall(stripped.lower())
    if len(words) < min_words:
        return False
    if len(set(words)) / len(words) < min_unique_ratio:
        return True
    bigrams = Counter(zip(words, words[1:]))
    if bigrams and bigrams.most_common(1)[0][1] > max_bigram_repeat:
        return True
    return False
