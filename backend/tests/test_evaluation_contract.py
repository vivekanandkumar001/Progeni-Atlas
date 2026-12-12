"""Cross-surface evaluation contract regression tests.

The 23-Nov audit found that one session could produce different role, date,
duration, score and recommendation from /session, /scorecard, /report and the
candidate lists. These tests exercise the exact pure helpers and the report
route with a mocked database so every surface must agree.

No network, LLM, MongoDB or real credentials are used.
"""
import os
import sys
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import Flask  # noqa: E402

from core import scoring_contract  # noqa: E402
from routes import candidate_routes  # noqa: E402
from app.interview import routes as interview_routes  # noqa: E402


def _fixture_session(**overrides):
    """One stored session with deliberately conflicting legacy AI verdict."""
    session = {
        "id": "sess-contract",
        "candidate_id": "cand-1",
        "candidate_email": "candidate@example.com",
        "candidate_name": "Test Candidate",
        "job_title": "Backend Engineer",
        "company_name": "Acme Labs",
        "duration_minutes": 45,
        "started_at": "2026-11-18T10:00:00Z",
        "finished_at": "2026-11-18T10:45:00Z",
        "answered_turns": 1,
        "total_score": 90,
        "overall_score": 90,
        "final_recommendation": "REJECT",
        "history": [{
            "turn_index": 1,
            "question": "How would you speed up time-range queries?",
            "answer": "I used BRIN indexes and tenant partitioning.",
            "scores": {"relevance": 9, "depth": 9, "correctness": 9},
        }],
        "config": {"is_demo": True, "demo_number": 1},
    }
    session.update(overrides)
    return session


def test_job_context_is_identical_across_session_summary_list_and_report_derivation():
    session = _fixture_session()
    context = interview_routes.derive_job_context(session)
    summary = interview_routes._candidate_session_summary(session)
    item = candidate_routes._candidate_session_item(session, [], completed=True)

    assert context == {
        "roleTitle": "Backend Engineer",
        "companyName": "Acme Labs",
        "interviewDate": "2026-11-18T10:00:00+00:00",
        "durationMinutes": 45,
    }
    for surface in (summary, item):
        assert surface["roleTitle"] == context["roleTitle"]
        assert surface["job_title"] == context["roleTitle"]
        assert surface["companyName"] == context["companyName"]
        assert surface["company_name"] == context["companyName"]
        assert surface["interviewDate"] == context["interviewDate"]
        assert surface["durationMinutes"] == context["durationMinutes"]
    assert item["duration"] == "45 min"


def test_score_and_recommendation_agree_across_every_surface():
    session = _fixture_session()
    expected = scoring_contract.resolve_recommendation(90, source=session)
    assert expected == "STRONG_HIRE"  # legacy REJECT is not a human override

    summary = interview_routes._candidate_session_summary(session)
    item = candidate_routes._candidate_session_item(session, [], completed=True)

    assert summary["overall_score"] == summary["total_score"] == 90
    assert summary["final_recommendation"] == summary["recommendation"] == expected
    assert item["score"] == 90
    assert item["recommendation"] == expected


def test_report_route_uses_the_same_context_score_and_decision(monkeypatch):
    session = _fixture_session()
    db = MagicMock()
    db.interview_sessions.find_one.return_value = session
    db.proctoring_events.find.return_value.sort.return_value = []

    monkeypatch.setattr(interview_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(
        interview_routes, "get_current_candidate",
        lambda _req: ({"full_name": "Test Candidate", "email": "candidate@example.com"}, {}, []),
    )
    monkeypatch.setattr(
        interview_routes, "_authenticate_request",
        lambda: ({"sub": "cand-1", "role": "candidate", "email": "candidate@example.com"}, None),
    )

    app = Flask(__name__)
    with app.test_request_context("/api/v1/interview-sessions/sess-contract/report"):
        response, code = interview_routes.get_candidate_evaluation_report("sess-contract")

    assert code == 200
    payload = response.get_json()
    assert payload["jobContext"] == interview_routes.derive_job_context(session)
    assert payload["overallScore"] == 90
    assert payload["hiringRecommendation"] == "STRONG_HIRE"
    assert payload["reportStatus"] == "completed"
    assert payload["transcriptStatus"] == "available"
    # Candidate surfaces must not leak internal references or raw proctoring data.
    for internal_key in ("sessionId", "proctoringIntegritySummary", "verificationDossierId"):
        assert internal_key not in payload


def test_report_route_fails_closed_for_zero_answer_session(monkeypatch):
    session = _fixture_session(
        history=[],
        answered_turns=0,
        total_score=13,
        overall_score=13,
        final_recommendation="HIRE",
    )
    db = MagicMock()
    db.interview_sessions.find_one.return_value = session
    db.proctoring_events.find.return_value.sort.return_value = []

    monkeypatch.setattr(interview_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(
        interview_routes, "get_current_candidate",
        lambda _req: ({"full_name": "Test Candidate", "email": "candidate@example.com"}, {}, []),
    )
    monkeypatch.setattr(
        interview_routes, "_authenticate_request",
        lambda: ({"sub": "cand-1", "role": "candidate", "email": "candidate@example.com"}, None),
    )

    app = Flask(__name__)
    with app.test_request_context("/api/v1/interview-sessions/sess-contract/report"):
        response, code = interview_routes.get_candidate_evaluation_report("sess-contract")

    assert code == 200
    payload = response.get_json()
    assert payload["overallScore"] is None
    assert payload["hiringRecommendation"] is None
    assert payload["verifiedStrengths"] == []
    assert payload["reportStatus"] == "pending"
    assert payload["transcriptStatus"] == "pending"
    assert candidate_routes._candidate_session_item(session, [], completed=True) is None
