"""Integrity regression tests for the aptitude backend.

Covers the zero-leak report guard, submit idempotency, template-driven
proctoring limits, answer validation, start throttling and honest history.

Pure unit tests: no network and no real database. The Mongo collection is a
MagicMock (or a tiny side-effect shim) so every test stays deterministic.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import Flask  # noqa: E402

from core.aptitude_bank import STANDARD_TEST_TEMPLATES  # noqa: E402
from app.aptitude import routes as aptitude_routes  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

def _question(question_id="q1"):
    return {
        "id": question_id,
        "index": 1,
        "section": "Quantitative",
        "topic": "Arithmetic",
        "difficulty": "easy",
        "prompt": "What is 2 + 2?",
        "options": ["1", "2", "3", "4"],
        "timeRecommendedSeconds": 30,
    }


def _secret(correct_index=3):
    return {
        "correctIndex": correct_index,
        "explanation": "Four is the correct sum.",
        "formula": "2 + 2 = 4",
        "section": "Quantitative",
        "topic": "Arithmetic",
        "difficulty": "easy",
    }


def _session(**overrides):
    now = datetime.now(timezone.utc)
    doc = {
        "sessionId": "apt-integrity",
        "candidateId": "cand-1",
        "candidateName": "Integrity Candidate",
        "templateId": "template-campus-general",
        "templateTitle": "Campus General",
        "status": "in_progress",
        "durationMinutes": 10,
        "durationSeconds": 600,
        "startedAt": (now - timedelta(minutes=1)).isoformat(),
        "expiresAt": (now + timedelta(minutes=10)).isoformat(),
        "questions": [_question("q1")],
        "serverSecretAnswers": {"q1": _secret()},
        "answers": {},
        "telemetry": {
            "tabSwitchCount": 0,
            "fullscreenExitCount": 0,
            "devtoolsOpenedCount": 0,
            "copyPasteAttempts": 0,
            "unfocusedSeconds": 0,
            "violations": [],
        },
        "scorecard": None,
    }
    doc.update(overrides)
    return doc


def _get_path(doc, path, default=None):
    """Read a dotted path out of a nested dict."""
    current = doc
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return default
        current = current[part]
    return current


def _set_path(doc, path, value):
    """Write a dotted path into a nested dict, creating intermediate dicts."""
    parts = path.split(".")
    current = doc
    for part in parts[:-1]:
        child = current.get(part)
        if not isinstance(child, dict):
            child = {}
            current[part] = child
        current = child
    current[parts[-1]] = value


def _patch_session(monkeypatch, doc, db=None):
    """Patch auth/DB resolution so a route works on one in-memory document."""
    db = db or MagicMock()

    def _update_one(_query, update, *_args, **_kwargs):
        for key, value in (update.get("$set") or {}).items():
            _set_path(doc, key, value)
        for key, amount in (update.get("$inc") or {}).items():
            _set_path(doc, key, _get_path(doc, key, 0) + amount)
        for key, value in (update.get("$push") or {}).items():
            existing = _get_path(doc, key)
            if not isinstance(existing, list):
                existing = []
            existing.append(value)
            _set_path(doc, key, existing)
        return MagicMock()

    db.aptitude_sessions.update_one.side_effect = _update_one
    monkeypatch.setattr(aptitude_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(
        aptitude_routes,
        "_get_owned_aptitude_session",
        lambda _session_id: (doc, {"id": "cand-1"}, None),
    )
    return db


def _route_call(func, path, payload=None):
    app = Flask(__name__)
    with app.test_request_context(path, json=payload):
        return func()


# ---------------------------------------------------------------------------
# 1. Zero-leak: no scorecard derivation before completion
# ---------------------------------------------------------------------------

def test_published_scorecard_returns_none_for_in_progress_and_terminated():
    leaky_scorecard = {
        "overallScore": 100,
        "review": [{"correctIndex": 3, "explanation": "leak"}],
    }
    for status in ("in_progress", "terminated"):
        doc = _session(status=status, scorecard=leaky_scorecard)
        assert aptitude_routes._published_scorecard(doc, None) is None


# ---------------------------------------------------------------------------
# 2. Report / PDF routes fail closed with no answers in the 409 body
# ---------------------------------------------------------------------------

def _assert_no_answer_leak(body):
    rendered = json.dumps(body)
    assert "correctIndex" not in rendered
    assert "explanation" not in rendered
    assert "formula" not in rendered
    assert "review" not in body
    assert "serverSecretAnswers" not in body


def test_report_and_pdf_reject_unfinished_sessions(monkeypatch):
    leaky_scorecard = {
        "overallScore": 99,
        "review": [{"correctIndex": 3, "explanation": "leak"}],
    }
    cases = (
        ("in_progress", "APTITUDE_REPORT_NOT_READY"),
        ("terminated", "APTITUDE_SESSION_TERMINATED"),
    )
    for status, expected_code in cases:
        doc = _session(status=status, scorecard=leaky_scorecard)
        _patch_session(monkeypatch, doc)
        app = Flask(__name__)

        with app.test_request_context(
            f"/api/aptitude/sessions/{doc['sessionId']}/report"
        ):
            response, code = aptitude_routes.get_aptitude_session_report(
                doc["sessionId"]
            )
        assert code == 409
        body = response.get_json()
        assert body["code"] == expected_code
        assert body["status"] == status
        _assert_no_answer_leak(body)

        with app.test_request_context(
            f"/api/aptitude/sessions/{doc['sessionId']}/report/pdf"
        ):
            pdf_response, pdf_code = aptitude_routes.get_aptitude_report_pdf(
                doc["sessionId"]
            )
        assert pdf_code == 409
        pdf_body = pdf_response.get_json()
        assert pdf_body["code"] == expected_code
        assert pdf_body["status"] == status
        _assert_no_answer_leak(pdf_body)


# ---------------------------------------------------------------------------
# 2b. Session state contract + leak surface
# ---------------------------------------------------------------------------

def test_session_state_returns_public_template_and_no_scorecard(monkeypatch):
    leaky_scorecard = {
        "overallScore": 100,
        "review": [{"correctIndex": 3, "explanation": "leak"}],
    }
    doc = _session(scorecard=leaky_scorecard)
    _patch_session(monkeypatch, doc)

    response, code = _route_call(
        lambda: aptitude_routes.get_aptitude_session_state(doc["sessionId"]),
        f"/api/aptitude/sessions/{doc['sessionId']}",
    )
    assert code == 200
    body = response.get_json()

    assert body["template"]["violationLimits"] == {
        "tabSwitch": 3, "fullscreenExit": 2, "devtools": 1
    }
    assert body["template"]["timeEnforcement"] == "overall"
    assert body["durationSeconds"] == doc["durationSeconds"]
    assert body["startedAt"] == doc["startedAt"]
    assert body["expiresAt"] == doc["expiresAt"]

    assert "scorecard" not in body
    rendered = json.dumps(body)
    for forbidden in ("correctIndex", "review", "serverSecretAnswers"):
        assert forbidden not in rendered


def test_session_state_terminated_has_no_scorecard(monkeypatch):
    leaky_scorecard = {
        "overallScore": 100,
        "review": [{"correctIndex": 3, "explanation": "leak"}],
    }
    reason = "Assessment terminated: integrity limit reached — tab switches (3/3)."
    doc = _session(
        status="terminated",
        terminatedReason=reason,
        scorecard=leaky_scorecard,
    )
    _patch_session(monkeypatch, doc)

    response, code = _route_call(
        lambda: aptitude_routes.get_aptitude_session_state(doc["sessionId"]),
        f"/api/aptitude/sessions/{doc['sessionId']}",
    )
    assert code == 200
    body = response.get_json()
    assert body["status"] == "terminated"
    assert body["terminatedReason"] == reason
    assert "scorecard" not in body
    rendered = json.dumps(body)
    for forbidden in ("correctIndex", "review", "serverSecretAnswers"):
        assert forbidden not in rendered


# ---------------------------------------------------------------------------
# 3. Submit is idempotent for completed and blocked for terminated
# ---------------------------------------------------------------------------

def test_submit_is_idempotent_when_completed(monkeypatch):
    stored = {"overallScore": 72.5, "review": []}
    doc = _session(status="completed", scorecard=stored)
    _patch_session(monkeypatch, doc)

    response, code = _route_call(
        lambda: aptitude_routes.submit_aptitude_session(doc["sessionId"]),
        f"/api/aptitude/sessions/{doc['sessionId']}/submit",
    )
    assert code == 200
    body = response.get_json()
    assert body["idempotent"] is True
    assert body["status"] == "completed"
    assert body["scorecard"] == stored


def test_submit_rejects_terminated_session(monkeypatch):
    doc = _session(
        status="terminated",
        terminatedReason="Assessment terminated: integrity limit reached.",
    )
    _patch_session(monkeypatch, doc)

    response, code = _route_call(
        lambda: aptitude_routes.submit_aptitude_session(doc["sessionId"]),
        f"/api/aptitude/sessions/{doc['sessionId']}/submit",
    )
    assert code == 409
    body = response.get_json()
    assert body["code"] == "APTITUDE_SESSION_TERMINATED"
    assert body["status"] == "terminated"
    assert body["terminatedReason"] == doc["terminatedReason"]


# ---------------------------------------------------------------------------
# 4. Strictness -> violation limits
# ---------------------------------------------------------------------------

def test_violation_limits_map_strict_standard_and_default():
    assert aptitude_routes._violation_limits(
        {"proctoringStrictness": "STRICT"}
    ) == {"tabSwitch": 3, "fullscreenExit": 2, "devtools": 1}
    assert aptitude_routes._violation_limits(
        {"proctoringStrictness": "STANDARD"}
    ) == {"tabSwitch": 5, "fullscreenExit": 3, "devtools": 2}
    assert aptitude_routes._violation_limits(None) == aptitude_routes.DEFAULT_VIOLATION_LIMITS
    assert aptitude_routes._violation_limits({}) == aptitude_routes.DEFAULT_VIOLATION_LIMITS
    assert aptitude_routes._violation_limits(
        {"violationLimits": {"tabSwitch": 1, "fullscreenExit": 1, "devtools": 0}}
    ) == {"tabSwitch": 1, "fullscreenExit": 1, "devtools": 0}


# ---------------------------------------------------------------------------
# 5 / 6. Violation termination at the template limit and idempotency
# ---------------------------------------------------------------------------

def _log_violation(session_id, violation_type="TAB_SWITCH"):
    return _route_call(
        lambda: aptitude_routes.log_aptitude_violation(session_id),
        f"/api/aptitude/sessions/{session_id}/violation",
        {"type": violation_type},
    )


def test_violation_terminates_exactly_at_strict_template_limit(monkeypatch):
    doc = _session()  # template-campus-general => STRICT 3 tab switches
    _patch_session(monkeypatch, doc)

    first, first_code = _log_violation(doc["sessionId"])
    assert first_code == 200
    assert first.get_json()["isTerminated"] is False
    assert first.get_json()["totalTabSwitches"] == 1
    assert first.get_json()["remaining"]["tabSwitch"] == 2

    # Space the events beyond the server-side debounce window.
    doc["telemetry"]["violations"][-1]["timestamp"] = (
        datetime.now(timezone.utc) - timedelta(seconds=5)
    ).isoformat()
    second, second_code = _log_violation(doc["sessionId"])
    assert second_code == 200
    assert second.get_json()["isTerminated"] is False
    assert second.get_json()["totalTabSwitches"] == 2
    assert second.get_json()["remaining"]["tabSwitch"] == 1
    assert doc["status"] == "in_progress"

    doc["telemetry"]["violations"][-1]["timestamp"] = (
        datetime.now(timezone.utc) - timedelta(seconds=5)
    ).isoformat()
    third, third_code = _log_violation(doc["sessionId"])
    assert third_code == 200
    body = third.get_json()
    assert body["isTerminated"] is True
    assert body["status"] == "terminated"
    assert body["totalTabSwitches"] == 3
    assert body["remaining"]["tabSwitch"] == 0
    assert body["limits"] == {"tabSwitch": 3, "fullscreenExit": 2, "devtools": 1}
    assert doc["status"] == "terminated"
    assert doc["scorecard"] is None
    assert "tab switch" in doc["terminatedReason"].lower()


def test_violation_after_termination_does_not_increment(monkeypatch):
    doc = _session(
        status="terminated",
        terminatedReason="Assessment terminated: integrity limit reached.",
        telemetry={
            "tabSwitchCount": 3,
            "fullscreenExitCount": 0,
            "devtoolsOpenedCount": 0,
            "copyPasteAttempts": 0,
            "unfocusedSeconds": 0,
            "violations": [],
        },
    )
    _patch_session(monkeypatch, doc)

    response, code = _log_violation(doc["sessionId"])
    assert code == 200
    body = response.get_json()
    assert body["isTerminated"] is True
    assert body["status"] == "terminated"
    assert body["totalTabSwitches"] == 3
    assert body["remaining"]["tabSwitch"] == 0
    assert doc["telemetry"]["tabSwitchCount"] == 3
    assert len(doc["telemetry"]["violations"]) == 0


def test_violation_dedupes_same_counter_within_window(monkeypatch):
    """TAB_SWITCH and BLUR describe one action; the server debounces by counter."""
    now = datetime.now(timezone.utc)
    doc = _session(telemetry={
        "tabSwitchCount": 1,
        "fullscreenExitCount": 0,
        "devtoolsOpenedCount": 0,
        "copyPasteAttempts": 0,
        "unfocusedSeconds": 0,
        "violations": [{"type": "TAB_SWITCH", "details": "hidden", "timestamp": now.isoformat()}],
    })
    _patch_session(monkeypatch, doc)

    response, code = _log_violation(doc["sessionId"], "BLUR")
    assert code == 200
    assert response.get_json()["totalTabSwitches"] == 1  # debounced, not incremented


def test_violation_termination_is_conditional_on_stored_counter(monkeypatch):
    """The terminate update must re-check the stored counter (concurrency guard)."""
    doc = _session(telemetry={
        "tabSwitchCount": 2,
        "fullscreenExitCount": 0,
        "devtoolsOpenedCount": 0,
        "copyPasteAttempts": 0,
        "unfocusedSeconds": 0,
        "violations": [],
    })
    db = _patch_session(monkeypatch, doc)

    response, code = _log_violation(doc["sessionId"])
    assert code == 200
    assert response.get_json()["isTerminated"] is True

    queries = [call.args[0] for call in db.aptitude_sessions.update_one.call_args_list]
    termination_query = queries[-1]
    assert termination_query["status"] == "in_progress"
    assert {"telemetry.tabSwitchCount": {"$gte": 3}} in termination_query["$or"]


# ---------------------------------------------------------------------------
# 7. Answer validation
# ---------------------------------------------------------------------------

def test_answer_route_rejects_unknown_question(monkeypatch):
    doc = _session()
    _patch_session(monkeypatch, doc)

    response, code = _route_call(
        lambda: aptitude_routes.submit_aptitude_answer(doc["sessionId"]),
        f"/api/aptitude/sessions/{doc['sessionId']}/answer",
        {"questionId": "does-not-exist", "selectedOptionIndex": 0},
    )
    assert code == 400
    assert response.get_json()["code"] == "APTITUDE_UNKNOWN_QUESTION"


def test_answer_route_rejects_out_of_range_and_non_integer_index(monkeypatch):
    doc = _session()
    _patch_session(monkeypatch, doc)

    response, code = _route_call(
        lambda: aptitude_routes.submit_aptitude_answer(doc["sessionId"]),
        f"/api/aptitude/sessions/{doc['sessionId']}/answer",
        {"questionId": "q1", "selectedOptionIndex": 99},
    )
    assert code == 400
    assert response.get_json()["code"] == "APTITUDE_INVALID_ANSWER"

    response, code = _route_call(
        lambda: aptitude_routes.submit_aptitude_answer(doc["sessionId"]),
        f"/api/aptitude/sessions/{doc['sessionId']}/answer",
        {"questionId": "q1", "selectedOptionIndex": True},
    )
    assert code == 400
    assert response.get_json()["code"] == "APTITUDE_INVALID_ANSWER"


def test_answer_route_rejects_terminated_session(monkeypatch):
    doc = _session(status="terminated")
    _patch_session(monkeypatch, doc)

    response, code = _route_call(
        lambda: aptitude_routes.submit_aptitude_answer(doc["sessionId"]),
        f"/api/aptitude/sessions/{doc['sessionId']}/answer",
        {"questionId": "q1", "selectedOptionIndex": 0},
    )
    assert code == 409
    assert response.get_json()["code"] == "APTITUDE_SESSION_TERMINATED"


# ---------------------------------------------------------------------------
# 8. Public template shape
# ---------------------------------------------------------------------------

def test_public_template_exposes_safe_contract_only():
    for template in STANDARD_TEST_TEMPLATES:
        public = aptitude_routes._public_template(template)
        assert public["timeEnforcement"] == "overall"
        assert set(public["violationLimits"]) == {
            "tabSwitch", "fullscreenExit", "devtools"
        }
        assert "timeMinutes" not in public
        for section in public["sections"]:
            assert set(section) == {"name", "questionCount", "suggestedMinutes"}
            assert "timeMinutes" not in section
        # Deep copy: mutating the public payload cannot touch the source bank.
        public["sections"][0]["name"] = "Mutated"
        public["violationLimits"]["tabSwitch"] = -1

    assert STANDARD_TEST_TEMPLATES[0]["sections"][0]["name"] == "Quantitative"
    assert STANDARD_TEST_TEMPLATES[0]["violationLimits"]["tabSwitch"] == 3


# ---------------------------------------------------------------------------
# 9. Start throttling
# ---------------------------------------------------------------------------

def _start_template():
    return {
        "id": "template-campus-general",
        "title": "Campus General",
        "description": "test",
        "durationMinutes": 10,
        "totalQuestions": 1,
        "sections": [
            {"name": "Quantitative", "questionCount": 1, "suggestedMinutes": 10}
        ],
        "negativeMarking": False,
        "proctoringStrictness": "STRICT",
        "timeEnforcement": "overall",
        "violationLimits": {"tabSwitch": 3, "fullscreenExit": 2, "devtools": 1},
    }


def _patch_start_route(monkeypatch, db):
    monkeypatch.setattr(
        aptitude_routes, "get_template_by_id", lambda *_a, **_k: _start_template()
    )
    monkeypatch.setattr(
        aptitude_routes,
        "get_current_candidate",
        lambda _req: ({"id": "cand-1", "full_name": "Candidate"}, None, []),
    )
    monkeypatch.setattr(aptitude_routes, "get_mongo_db", lambda: db)
    monkeypatch.setenv("APTITUDE_MAX_ACTIVE_SESSIONS", "2")
    monkeypatch.setenv("APTITUDE_MAX_STARTS_PER_24H", "20")


def test_start_route_enforces_active_session_cap(monkeypatch):
    db = MagicMock()
    db.aptitude_sessions.count_documents.return_value = 2
    db.aptitude_sessions.find_one.return_value = {"sessionId": "apt-oldest"}
    _patch_start_route(monkeypatch, db)

    response, code = _route_call(
        lambda: aptitude_routes.start_aptitude_session(),
        "/api/aptitude/sessions/start",
        {"templateId": "template-campus-general"},
    )
    assert code == 409
    body = response.get_json()
    assert body["code"] == "APTITUDE_ACTIVE_SESSION_LIMIT"
    assert body["activeSessionId"] == "apt-oldest"

    active_query = db.aptitude_sessions.count_documents.call_args.args[0]
    assert active_query["candidateId"] == "cand-1"
    assert active_query["status"] == "in_progress"
    assert "$gt" in active_query["expiresAt"]


def test_start_route_enforces_daily_start_cap(monkeypatch):
    db = MagicMock()

    def _count(query, *_args, **_kwargs):
        if query.get("status") == "in_progress":
            return 0
        if "startedAt" in query:
            return 20
        return 0

    db.aptitude_sessions.count_documents.side_effect = _count
    _patch_start_route(monkeypatch, db)

    response, code = _route_call(
        lambda: aptitude_routes.start_aptitude_session(),
        "/api/aptitude/sessions/start",
        {"templateId": "template-campus-general"},
    )
    assert code == 429
    assert response.get_json()["code"] == "APTITUDE_DAILY_LIMIT"

    daily_queries = [
        call.args[0] for call in db.aptitude_sessions.count_documents.call_args_list
        if "startedAt" in call.args[0]
    ]
    assert daily_queries
    assert "$gte" in daily_queries[0]["startedAt"]


# ---------------------------------------------------------------------------
# 10. Scoring must not crash when persistence is requested without a DB
# ---------------------------------------------------------------------------

def test_finalize_scoring_with_persist_and_no_db_does_not_crash():
    doc = _session(
        status="in_progress",
        answers={"q1": {"selectedOptionIndex": 3, "timeSpentSeconds": 12}},
    )
    scorecard = aptitude_routes._finalize_aptitude_scoring(
        doc, None, persist=True
    )
    assert isinstance(scorecard, dict)
    assert scorecard["correct"] == 1
    assert scorecard["attempted"] == 1
    assert scorecard["overallScore"] == 100.0
    assert "review" in scorecard
