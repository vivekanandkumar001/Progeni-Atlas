"""Turn data model, parsing and guard rails for interviewer output.

Moved verbatim from `app.services.interviewer_policy` so both the Flask route
and the realtime agent runtime validate model output with the same code.

Contains:
  * FollowUpProbe / TurnAssessment dataclasses
  * spoken-line cleaning (hint leak, repetition, restatement)
  * follow-up probe validation (anchoring, duplicates, hint leak)
  * JSON payload parsing into TurnAssessment
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

# --------------------------------------------------------------------------- #
# Contract constants
# --------------------------------------------------------------------------- #

FOLLOW_UP_DIMENSIONS = ("depth", "accuracy", "reasoning", "experience")

VALID_INTENTS = ("answer", "clarification", "off_topic", "insufficient")
VALID_DECISIONS = ("PASS", "PROBE_FURTHER", "SWITCH_TOPIC", "CLARIFY")

MAX_INTERVIEWER_LINE_CHARS = 320
MAX_FOLLOW_UP_WORDS = 55
MIN_FOLLOW_UP_WORDS = 5


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #


@dataclass
class FollowUpProbe:
    """A single investigative follow-up anchored on the candidate's answer."""

    question: str
    dimension: str = "depth"
    anchored_on: str = ""
    rationale: str = ""


@dataclass
class TurnAssessment:
    """Structured result of assessing one candidate turn."""

    intent: str = "answer"
    relevance: float = 0.0
    depth: float = 0.0
    correctness: float = 0.0
    notes: str = ""
    missing_concepts: list[str] = field(default_factory=list)
    red_flags: list[str] = field(default_factory=list)
    decision: str = "PASS"
    interviewer_line: str = ""
    follow_up: FollowUpProbe | None = None
    model_used: str = ""
    degraded: bool = False
    unscored: bool = False
    bridged_next_question: str = ""


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #

_STOPWORDS = frozenset(
    """
    a an and are as at be been but by can could did do does for from had has have how
    i if in into is it its just like me my not of on or our so than that the their
    them then there these they this to was we were what when where which who why will
    with would you your
    """.split()
)

_HINT_PATTERNS = (
    r"\bthe answer is\b",
    r"\bthe correct (?:answer|approach|design) is\b",
    r"\byou should (?:use|say|mention|have used)\b",
    r"\byou (?:need|ought) to (?:use|mention)\b",
    r"\bfor example,? (?:you could|you can|use|try)\b",
    r"\bwhat i(?:'m| am) looking for\b",
    r"\bwhat we(?:'re| are) looking for\b",
    r"\byou mean\b",
    r"\bthat means\b",
    r"\bin other words,? (?:use|it is|you)\b",
    r"\bthe key (?:concept|idea) is\b",
    r"\bconsider using\b",
    r"\bhave you tried\b",
    r"\byou missed\b",
    r"\bthe missing piece\b",
)

_CLARIFICATION_PATTERNS = (
    r"\bwhat do you mean\b",
    r"\bwhat exactly (?:are you asking|do you mean|is the question)\b",
    r"\bwhat exactly\??$",
    r"\bcan you (?:repeat|rephrase|reword|clarify|explain) (?:the|that) question\b",
    r"\bcould you (?:repeat|rephrase|reword|clarify|explain) (?:the|that) question\b",
    r"\bcan you (?:repeat|rephrase|reword|clarify) (?:it|that)\b",
    r"\b(?:could|would) you (?:repeat|rephrase|reword|clarify) (?:it|that)\b",
    r"\b(?:could|would) you (?:repeat|rephrase|reword|clarify) (?:the|that) question\b",
    r"\b(?:can|could|would) you clarify(?: that)?\??$",
    r"\b(?:can|could) you repeat that\??$",
    r"\bsay that again\??$",
    r"\bplease clarify(?: that)?\??$",
    r"\bnot sure what you(?:'re| are) asking\b",
    r"\bi (?:didn't|did not) (?:understand|catch|follow) the question\b",
    r"\b(?:which|what) (?:part|aspect|one|interpretation)\b",
    r"\bclarify the question\b",
    r"\bdo you mean\b",
    r"\bare you asking (?:me )?(?:to|about)\b",
)

_CLARIFICATION_MAX_WORDS = 45

_FALLBACK_LINES = (
    "Got it, that makes a lot of sense. Thanks for walking me through the reasoning there.",
    "Makes sense. I see where you're coming from with that architectural approach.",
    "Understood. That's a very practical way to balance those constraints.",
    "Fair point, appreciate you clarifying how that was structured under the hood.",
    "Got it, that gives really helpful context on how you approach that layer.",
    "Right on, breaking down those latency and reliability constraints is key.",
    "That makes total sense, especially keeping operational overhead low.",
    "Understood. Having that clear separation of concerns definitely pays off.",
)


def _clean_text(value: Any) -> str:
    text = str(value or "").strip().strip('"').strip("'").strip()
    return re.sub(r"\s+", " ", text)


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(text or "").lower())
        if token not in _STOPWORDS and len(token) > 2
    }


def _jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _contains_hint(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(re.search(pattern, lowered) for pattern in _HINT_PATTERNS)


def _reveals_unanswered_concept(
    text: str,
    *,
    answer: str,
    expected_concepts: list[str],
) -> bool:
    """Reject spoken text that supplies a rubric concept the candidate omitted."""
    text_tokens = _tokens(text)
    answer_tokens = _tokens(answer)
    for concept in expected_concepts:
        concept_tokens = _tokens(concept)
        if not concept_tokens:
            continue
        mentioned = concept_tokens & text_tokens
        supplied_by_candidate = concept_tokens & answer_tokens
        if mentioned and not supplied_by_candidate:
            return True
    return False


def is_clarification_request(text: str) -> bool:
    """Deterministic clarification detector (used by the no-LLM fallback)."""
    cleaned = _clean_text(text).lower()
    if not cleaned or len(cleaned.split()) > _CLARIFICATION_MAX_WORDS:
        return False
    return any(re.search(pattern, cleaned) for pattern in _CLARIFICATION_PATTERNS)


def _clean_interviewer_line(
    line: Any,
    *,
    question: str,
    recent_lines: list[str],
    allow_question: bool = False,
    answer: str = "",
    expected_concepts: list[str] | None = None,
) -> str:
    """Keep one or two natural sentences; drop hints / repetitions / restatements."""
    text = _clean_text(line)
    if not text:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    if not allow_question:
        statement_sentences = [sentence for sentence in sentences if "?" not in sentence]
        if statement_sentences:
            sentences = statement_sentences
        else:
            # If all sentences ended in '?', convert rhetorical question into an acknowledgment statement
            first_s = sentences[0].rstrip("?").strip()
            if first_s.lower().startswith(("did ", "how ", "was ", "is ", "could ")):
                sentences = [f"I see: {first_s}."]
            else:
                sentences = [f"{first_s}."]
    text = " ".join(sentences[:2]).strip()
    if len(text) > MAX_INTERVIEWER_LINE_CHARS:
        text = text[: MAX_INTERVIEWER_LINE_CHARS - 3].rstrip() + "..."
    if _contains_hint(text):
        return ""
    if _reveals_unanswered_concept(
        text, answer=answer, expected_concepts=expected_concepts or []
    ):
        return ""
    if _tokens(text) == _tokens(question):
        return ""
    if _jaccard(text, question) >= 0.8:
        return ""
    normalized = _clean_text(text).lower()
    if normalized in {_clean_text(item).lower() for item in recent_lines if item}:
        return ""
    return text


def _validate_follow_up(
    probe: Any,
    *,
    base_question: str,
    asked_questions: list[str],
    answer: str,
    expected_concepts: list[str],
) -> FollowUpProbe | None:
    """Reject probes that are unanchored, repetitive, or leak hints."""
    if not isinstance(probe, dict):
        return None

    question = _clean_text(probe.get("question"))
    if not question:
        return None
    if not question.endswith("?"):
        question = question.rstrip(".") + "?"
    if question.count("?") != 1:
        return None

    words = question.split()
    if len(words) < MIN_FOLLOW_UP_WORDS or len(words) > MAX_FOLLOW_UP_WORDS:
        return None
    if _contains_hint(question):
        return None
    if _reveals_unanswered_concept(
        question, answer=answer, expected_concepts=expected_concepts
    ):
        return None
    anchored_on = _clean_text(probe.get("anchored_on"))[:240]
    answer_tokens = _tokens(answer)
    anchor_tokens = _tokens(anchored_on)
    if not anchor_tokens or not answer_tokens:
        return None

    # Use stem / prefix matching and relaxed overlap so natural paraphrasing isn't rejected
    def _stem(w):
        return w[:4] if len(w) >= 4 else w

    sta = {_stem(w) for w in answer_tokens}
    stk = {_stem(w) for w in anchor_tokens}
    stem_overlap = len(sta & stk) / len(stk) if stk else 0.0
    raw_overlap = len(answer_tokens & anchor_tokens) / len(anchor_tokens) if anchor_tokens else 0.0
    common_tokens = len(answer_tokens & anchor_tokens)

    if stem_overlap < 0.4 and raw_overlap < 0.35 and common_tokens < 2:
        return None
    if not (answer_tokens & _tokens(question)) and not (sta & {_stem(w) for w in _tokens(question)}):
        return None
    if _jaccard(question, base_question) >= 0.6:
        return None
    for previous in asked_questions:
        if previous and _jaccard(question, previous) >= 0.7:
            return None

    dimension = _clean_text(probe.get("dimension")).lower()
    if dimension not in FOLLOW_UP_DIMENSIONS:
        dimension = "depth"

    return FollowUpProbe(
        question=question,
        dimension=dimension,
        anchored_on=anchored_on,
        rationale=_clean_text(probe.get("rationale"))[:240],
    )


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return max(0.0, min(10.0, float(value)))
    except (TypeError, ValueError):
        return default


def _string_list(value: Any, limit: int = 8) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_clean_text(item) for item in value if _clean_text(item)][:limit]


# --------------------------------------------------------------------------- #
# Deterministic defaults
# --------------------------------------------------------------------------- #

def default_clarification_line(question: str) -> str:
    return f"Sure — I'm asking: {_clean_text(question)}"


def default_acknowledgement(answer: str, recent_lines: list[str] | None = None) -> str:
    """Vary the neutral acknowledgement so the same sentence never repeats."""
    seed = hashlib.sha1(_clean_text(answer).lower().encode("utf-8")).hexdigest()
    used = {_clean_text(line).lower() for line in (recent_lines or []) if line}
    for offset in range(len(_FALLBACK_LINES)):
        candidate = _FALLBACK_LINES[(int(seed[:4], 16) + offset) % len(_FALLBACK_LINES)]
        if candidate.lower() not in used:
            return candidate
    return _FALLBACK_LINES[0]


# --------------------------------------------------------------------------- #
# Model output parsing
# --------------------------------------------------------------------------- #

def _parse_assessment(
    payload: dict[str, Any],
    *,
    question: str,
    answer: str,
    asked_questions: list[str],
    recent_lines: list[str],
    follow_up_allowed: bool,
    expected_concepts: list[str],
    model_used: str = "",
) -> TurnAssessment:
    intent = _clean_text(payload.get("intent")).lower()
    if intent not in VALID_INTENTS:
        intent = "answer"

    assessment = TurnAssessment(
        intent=intent,
        relevance=_to_float(payload.get("relevance")),
        depth=_to_float(payload.get("depth")),
        correctness=_to_float(payload.get("correctness")),
        notes=_clean_text(payload.get("notes"))[:1200],
        missing_concepts=_string_list(payload.get("missing_concepts")),
        red_flags=_string_list(payload.get("red_flags")),
        model_used=model_used,
        bridged_next_question=_clean_text(payload.get("bridged_next_question"))[:300],
    )

    decision = _clean_text(payload.get("decision")).upper()
    if decision not in VALID_DECISIONS:
        decision = "PASS"

    line = _clean_interviewer_line(
        payload.get("interviewer_line"),
        question=question,
        recent_lines=recent_lines,
        allow_question=intent == "clarification",
        answer=answer,
        expected_concepts=expected_concepts,
    )

    if intent == "clarification":
        assessment.decision = "CLARIFY"
        assessment.relevance = 0.0
        assessment.depth = 0.0
        assessment.correctness = 0.0
        assessment.follow_up = None
        assessment.interviewer_line = line or default_clarification_line(question)
        return assessment

    if decision == "CLARIFY":
        # A non-clarification intent must never be treated as a clarification.
        decision = "PASS"

    if decision == "PROBE_FURTHER":
        probe = _validate_follow_up(
            payload.get("follow_up"),
            base_question=question,
            asked_questions=asked_questions,
            answer=answer,
            expected_concepts=expected_concepts,
        )
        if probe is None or not follow_up_allowed:
            # No usable probe: move on rather than inventing a weak one.
            decision = "PASS"
            probe = None
        assessment.follow_up = probe

    assessment.decision = decision
    assessment.interviewer_line = line or default_acknowledgement(answer, recent_lines)
    return assessment

