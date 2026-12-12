"""Phase 1 - server-authoritative turn guards.

Pure-helper tests only: no Mongo, no LLM, no network.

Covers:
  * terminal sessions are never re-entered (completed/expired/cancelled)
  * the per-question deadline is enforced with a grace window
  * an answer for a stale question_id is rejected
"""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.interview import routes as interview_routes  # noqa: E402


def _session(**overrides):
    doc = {"id": "s1", "status": "in_progress", "state": "QUESTION_READY"}
    doc.update(overrides)
    return doc


# ------------------------------------------------------------- terminal sessions

def test_terminal_error_for_completed_expired_and_cancelled():
    assert interview_routes.terminal_session_error(_session(status="completed")) is not None
    assert interview_routes.terminal_session_error(_session(status="expired")) is not None
    assert interview_routes.terminal_session_error(_session(state="COMPLETED")) is not None
    assert interview_routes.terminal_session_error(_session(state="CANCELLED")) is not None
    assert interview_routes.terminal_session_error(_session()) is None
    assert interview_routes.terminal_session_error(None) is None


def test_terminal_error_payload_shape():
    payload = interview_routes.terminal_session_error(_session(status="completed"))
    assert payload["error_code"] == "SESSION_TERMINAL"
    assert payload["status"] == "expired"
    assert payload["sessionId"] == "s1"


# ------------------------------------------------------------------- deadline

def test_deadline_not_exceeded_without_turn_start():
    assert interview_routes._turn_deadline_exceeded(_session()) is False
    assert interview_routes._turn_deadline_exceeded(None) is False


def test_deadline_exceeded_after_duration_plus_grace():
    old = (datetime.now(timezone.utc) - timedelta(seconds=200)).isoformat()
    doc = _session(turn_started_at=old, question_duration_seconds=120)
    assert interview_routes._turn_deadline_exceeded(doc) is True


def test_deadline_grace_window_still_accepts():
    recent = (datetime.now(timezone.utc) - timedelta(seconds=125)).isoformat()
    doc = _session(turn_started_at=recent, question_duration_seconds=120)
    assert interview_routes._turn_deadline_exceeded(doc) is False


def test_deadline_handles_z_suffix_and_naive_timestamps():
    z_old = (datetime.now(timezone.utc) - timedelta(seconds=300)).strftime("%Y-%m-%dT%H:%M:%SZ")
    naive_old = (datetime.now(timezone.utc) - timedelta(seconds=300)).replace(tzinfo=None).isoformat()
    doc_z = _session(turn_started_at=z_old, question_duration_seconds=120)
    doc_naive = _session(turn_started_at=naive_old, question_duration_seconds=120)
    assert interview_routes._turn_deadline_exceeded(doc_z) is True
    assert interview_routes._turn_deadline_exceeded(doc_naive) is True


def test_deadline_defaults_to_120s_and_ignores_garbage():
    assert interview_routes._turn_deadline_exceeded(_session(turn_started_at="not-a-date")) is False


# ---------------------------------------------------------------- question id

def test_requested_question_mismatch():
    active = {"id": "q3", "prompt_text": "Explain X"}
    assert interview_routes._requested_question_mismatch(active, "q3") is False
    assert interview_routes._requested_question_mismatch(active, "q2") is True


def test_requested_question_legacy_clients():
    active = {"id": "q3"}
    assert interview_routes._requested_question_mismatch(active, None) is False
    assert interview_routes._requested_question_mismatch(active, "  ") is False
    # No active id: cannot prove a mismatch, keep legacy behaviour.
    assert interview_routes._requested_question_mismatch({"prompt_text": "x"}, "q1") is False


# --------------------------------------------------- timeout bypass marker

def test_timeout_route_marks_bypass_and_delegates(monkeypatch):
    from flask import Flask, g

    app = Flask(__name__)
    captured = {}

    def fake_answer(session_id):
        captured["session_id"] = session_id
        captured["bypass"] = getattr(g, "timeout_submission", False)
        return "delegated", 200

    monkeypatch.setattr(interview_routes, "interview_answer_route", fake_answer)
    # Bypass the auth decorator: call the wrapped view directly.
    inner = getattr(
        interview_routes.interview_question_timeout_route,
        "__wrapped__",
        interview_routes.interview_question_timeout_route,
    )
    with app.test_request_context(
        "/api/interview/s1/question-timeout",
        method="POST",
        json={"partial_answer": "partial words"},
    ):
        out = inner("s1")

    assert out == ("delegated", 200)
    assert captured == {"session_id": "s1", "bypass": True}
