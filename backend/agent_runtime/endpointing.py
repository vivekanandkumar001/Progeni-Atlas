"""Semantic endpointing: decide when a candidate actually finished a thought.

VAD only knows "silence"; this module adds cheap transcript-aware rules so a
pause for breath (or a filler) does not cut the answer while a half sentence
("... and then the queue") does not end the turn.

No extra LLM call: deterministic, testable, and fast enough for the 2.5 s cap.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

FILLER_WORDS = frozenset({"um", "uh", "erm", "hmm", "mm", "like", "basically", "actually", "so", "matlab", "yaar"})

# A turn that ends on one of these is almost certainly unfinished.
TRAILING_INCOMPLETE = frozenset({
    "and", "but", "because", "so", "or", "with", "for", "to", "the", "a", "an",
    "of", "in", "on", "that", "which", "if", "then", "while", "whereas", "plus",
    "is", "was", "are", "were", "my", "our", "this", "these", "those",
})

MIN_WORDS = 3


class EndpointDecision(str, Enum):
    WAIT = "wait"
    FINALIZE = "finalize"
    RESUME = "resume"


def normalize_for_endpoint(text: str) -> str:
    cleaned = " ".join(str(text or "").lower().split())
    return cleaned.strip(" .,!?;:-")


def is_likely_complete(text: str) -> bool:
    """Heuristic: does this transcript look like a finished thought?"""
    normalized = normalize_for_endpoint(text)
    if not normalized:
        return False
    words = [word for word in normalized.split() if word not in FILLER_WORDS]
    if len(words) < MIN_WORDS:
        return False
    raw = str(text or "").rstrip()
    if raw.endswith((",", "-", "...")):
        return False
    if words[-1] in TRAILING_INCOMPLETE:
        return False
    return True


@dataclass(frozen=True)
class EndpointPolicy:
    min_wait_ms: int = 300
    max_wait_ms: int = 2500

    def decide(
        self,
        *,
        now_ms: int,
        speech_end_ms: int | None,
        transcript: str,
        vad_speaking: bool,
        max_wait_ms: int | None = None,
    ) -> EndpointDecision:
        if vad_speaking:
            return EndpointDecision.RESUME
        if speech_end_ms is None:
            return EndpointDecision.WAIT
        elapsed = max(0, int(now_ms) - int(speech_end_ms))
        # A caller can tighten the cap for providers that emit no partials:
        # semantic completion cannot be judged without a transcript, so
        # waiting the full budget buys nothing.
        cap = self.max_wait_ms if max_wait_ms is None else max(self.min_wait_ms, int(max_wait_ms))
        if elapsed >= cap:
            return EndpointDecision.FINALIZE
        if elapsed < self.min_wait_ms:
            return EndpointDecision.WAIT
        return EndpointDecision.FINALIZE if is_likely_complete(transcript) else EndpointDecision.WAIT
