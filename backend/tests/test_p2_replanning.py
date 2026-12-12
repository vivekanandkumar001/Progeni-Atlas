"""P2 bounded re-planning: pure guards, parsing, safety and orchestration."""
import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.interview.core import replan  # noqa: E402


def _doc():
    return {
        "id": "s1",
        "job_title": "Backend Engineer",
        "turn_index": 4,
        "answered_turns": 2,
        "replan_count": 0,
        "questions": [
            {
                "id": f"q{i}",
                "turn_index": i,
                "prompt_text": f"Original question {i}",
                "stage": "Technical Core" if i in (3, 4) else "Intro",
                "phase": "technical_core" if i in (3, 4) else "warm_open",
            }
            for i in range(1, 7)
        ],
        "history": [
            {"turn_index": 1, "question": "Original question 1", "answer": "A1", "action_decision": "PASS"},
            {"turn_index": 2, "question": "Original question 2", "answer": "A2",
             "missing_concepts": ["backpressure"], "red_flags": ["vague"], "action_decision": "PROBE_FURTHER"},
        ],
    }


class FakeCollection:
    def __init__(self, doc):
        self.doc = doc

    def find_one(self, query):
        return self.doc

    def update_one(self, query, update):
        self.doc.update(update.get("$set") or {})
        return SimpleNamespace(modified_count=1)


class FakeDB:
    def __init__(self, doc):
        self.interview_sessions = FakeCollection(doc)


def test_should_replan_is_periodic_capped_and_requires_remaining_turns():
    common = dict(turn_index=4, replans_used=0, remaining=2, every=2, maximum=2)
    assert replan.should_replan(answered_turns=1, **common) is False
    assert replan.should_replan(answered_turns=2, **common) is True
    assert replan.should_replan(answered_turns=3, **common) is False
    assert replan.should_replan(answered_turns=4, **common) is True
    assert replan.should_replan(answered_turns=4, replans_used=2, turn_index=4, remaining=2, every=2, maximum=2) is False
    assert replan.should_replan(answered_turns=4, replans_used=0, turn_index=6, remaining=0, every=2, maximum=2) is False


def test_parse_updates_accepts_wrapped_and_fenced_json_and_filters_junk():
    payload = [
        {"turn_index": 4, "prompt_text": "A" * 700, "expected_concepts": ["x"] * 9},
        {"turn_index": 0, "prompt_text": "too early"},
        {"turn_index": 5, "prompt_text": "short"},
        {"turn_index": "6", "question": "A valid question about the trade-off?"},
        "junk",
    ]
    parsed = replan.parse_updates(json.dumps({"updates": payload}))
    assert len(parsed) == 2
    assert parsed[0]["turn_index"] == 4
    assert len(parsed[0]["prompt_text"]) == replan.MAX_PROMPT_CHARS
    assert len(parsed[0]["expected_concepts"]) == 6
    assert parsed[1]["turn_index"] == 6

    fenced = "```json\n" + json.dumps(payload) + "\n```"
    assert len(replan.parse_updates(fenced)) == 2
    assert replan.parse_updates("not json") == []


def test_apply_updates_only_touches_future_turns_and_never_duplicates():
    questions = _doc()["questions"]
    updates = [
        {"turn_index": 2, "prompt_text": "Rewrite a past question"},        # past
        {"turn_index": 4, "prompt_text": "New question four?", "expected_concepts": ["backpressure"]},
        {"turn_index": 5, "prompt_text": "new question four?"},               # duplicate
        {"turn_index": 5, "prompt_text": "Original question 1"},              # repeats asked
        {"turn_index": 9, "prompt_text": "Out of range question?"},           # out of range
    ]
    updated, applied = replan.apply_updates(questions, updates, current_turn=4)

    assert applied == 1
    assert updated[1]["prompt_text"] == "Original question 2"
    assert updated[3]["prompt_text"] == "New question four?"
    assert updated[3]["expected_concepts"] == ["backpressure"]
    assert updated[3]["replanned"] is True
    assert updated[4]["prompt_text"] == "Original question 5"
    assert len(updated) == len(questions)
    assert [q["phase"] for q in updated] == [q["phase"] for q in questions]


def test_replan_session_disabled_and_not_due():
    doc = _doc()
    db = FakeDB(doc)
    assert replan.replan_session(db, "s1", config={"enabled": False})["reason"] == "disabled"

    doc["answered_turns"] = 1
    result = replan.replan_session(db, "s1", config={"enabled": True, "every": 2, "max": 2})
    assert result["reason"] == "not_due"


def test_replan_session_applies_once_then_is_idempotent():
    doc = _doc()
    db = FakeDB(doc)
    calls = []

    def generate(system, user):
        calls.append((system, user))
        return json.dumps([
            {"turn_index": 4, "prompt_text": "How would backpressure behave at 10x traffic?"},
            {"turn_index": 5, "prompt_text": "Which metric would you alert on first?"},
        ])

    result = replan.replan_session(db, "s1", generate=generate, config={"enabled": True, "every": 2, "max": 2})
    assert result["applied"] == 2
    assert doc["questions"][3]["prompt_text"] == "How would backpressure behave at 10x traffic?"
    assert doc["questions"][4]["prompt_text"] == "Which metric would you alert on first?"
    assert doc["replan_count"] == 1
    assert doc["last_replan_key"] == "replan:s1:4:0"
    assert len(calls) == 1
    assert "backpressure" in calls[0][1]  # missing concept reached the prompt

    # Cap: two re-plans per session is the maximum.
    doc["replan_count"] = 2
    assert replan.replan_session(
        db, "s1", generate=generate, config={"enabled": True, "every": 2, "max": 2}
    )["reason"] == "not_due"

    # Same (session, turn, replan_count) is idempotent even below the cap.
    doc["replan_count"] = 0
    assert replan.replan_session(
        db, "s1", generate=generate, config={"enabled": True, "every": 2, "max": 2}
    )["reason"] == "idempotent"


def test_replan_session_failure_is_a_noop():
    doc = _doc()
    db = FakeDB(doc)
    before = json.dumps(doc["questions"], sort_keys=True)

    def broken(system, user):
        raise RuntimeError("provider down")

    result = replan.replan_session(db, "s1", generate=broken, config={"enabled": True, "every": 2, "max": 2})
    assert result["applied"] == 0 and result["reason"] == "error"
    assert json.dumps(doc["questions"], sort_keys=True) == before
    assert doc["replan_count"] == 0
