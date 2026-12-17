"""B14: interviewer_line first in the schema -> TTS can start earlier.

The fixture fields are one recorded model output row
(``audit2_data/full_corpus_probe.json``); the payload is re-serialized in the
old and new key order. "Chars until line" is a deterministic proxy for TTFT
(no live LLM call is made in this test).

Measured on this fixture: old order 488 chars, new order 120 chars, 368 chars
saved (~92 output tokens, ~0.9 s at 100 tokens/s).
"""
import json

from agent_runtime.partial_json import extract_string_field
from app.interview.core.rules import interviewer_system_prompt
from app.interview.core.schemas import _parse_assessment

LINE = "I like that you brought up handling Redis failures and concurrency right away with the Lua script."
FIELDS = {
    "intent": "answer",
    "relevance": 7,
    "depth": 6,
    "correctness": 8,
    "notes": (
        "Candidate covered failure handling and concurrency; missed eviction policy "
        "details and the trade-off between sliding window and token bucket."
    ),
    "missing_concepts": ["eviction policy", "token bucket trade-off"],
    "red_flags": ["no mention of observability"],
    "decision": "PROBE_FURTHER",
    "interviewer_line": LINE,
    "bridged_next_question": "Let us move to how you would observe that cache in production.",
    "follow_up": {
        "question": "What happens to the Lua script when Redis is partitioned?",
        "dimension": "depth",
        "anchored_on": "Redis failures and concurrency",
        "rationale": "checks failure reasoning",
    },
}
OLD_ORDER = [
    "intent", "relevance", "depth", "correctness", "notes", "missing_concepts",
    "red_flags", "decision", "interviewer_line", "bridged_next_question", "follow_up",
]
NEW_ORDER = ["interviewer_line"] + [key for key in OLD_ORDER if key != "interviewer_line"]


def _payload(order: list[str]) -> str:
    return json.dumps({key: FIELDS[key] for key in order}, ensure_ascii=False)


def _chars_until_line(payload: str, step: int = 8) -> int:
    for end in range(step, len(payload) + 1, step):
        if extract_string_field(payload[:end], "interviewer_line") == LINE:
            return end
    raise AssertionError("interviewer_line never completed")


def test_schema_puts_interviewer_line_first():
    prompt = interviewer_system_prompt()
    assert prompt.index('"interviewer_line"') < prompt.index('"intent"')
    assert prompt.index('"interviewer_line"') < prompt.index('"relevance"')
    assert prompt.index('"interviewer_line"') < prompt.index('"decision"')


def test_line_is_extractable_earlier_in_the_new_order():
    old_chars = _chars_until_line(_payload(OLD_ORDER))
    new_chars = _chars_until_line(_payload(NEW_ORDER))
    assert new_chars < old_chars
    # At ~100 output tokens/s (4 chars/token) the saved prefix is ~(old-new)/400 s.
    assert old_chars - new_chars > 300


def test_flask_parser_accepts_the_reordered_payload():
    payload = json.loads(_payload(NEW_ORDER))
    assessment = _parse_assessment(
        payload,
        question="Tell me about your Redis cache.",
        answer=LINE,
        asked_questions=[],
        recent_lines=[],
        follow_up_allowed=True,
        expected_concepts=[],
    )
    assert assessment.intent == "answer"
    assert assessment.relevance == 7
    assert assessment.depth == 6
    assert assessment.correctness == 8
    assert assessment.decision == "PROBE_FURTHER"
    assert assessment.follow_up is not None
    assert assessment.interviewer_line == LINE
