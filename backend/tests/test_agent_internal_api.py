"""Phase 4 - internal agent API (service token, turn commit, guards)."""
import copy
import os
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest
from flask import Flask

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.interview import agent_routes  # noqa: E402

SERVICE_TOKEN = "test-service-token"


class FakeCollection:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    def find_one(self, query=None, *args, **kwargs):
        return copy.deepcopy(self.docs[0]) if self.docs else None

    def insert_one(self, doc):
        self.docs.append(copy.deepcopy(doc))
        return types.SimpleNamespace(inserted_id="fake")

    def update_one(self, query, update, upsert=False):
        doc = self.docs[0] if self.docs else {}
        for key, value in (update or {}).get("$set", {}).items():
            doc[key] = value
        for key, value in (update or {}).get("$push", {}).items():
            doc.setdefault(key, []).append(copy.deepcopy(value))
        if not self.docs:
            self.docs.append(doc)
        return types.SimpleNamespace(modified_count=1)

    def count_documents(self, query):
        if "event_type" not in query:
            return len(self.docs)
        allowed = set((query.get("event_type") or {}).get("$in") or [])
        return sum(1 for doc in self.docs if doc.get("event_type") in allowed)


class FakeDB:
    def __init__(self, session):
        self.interview_sessions = FakeCollection([session])
        self.proctoring_events = FakeCollection()


def _session(**overrides):
    doc = {
        "id": "s1",
        "session_id": "s1",
        "status": "in_progress",
        "state": "QUESTION_READY",
        "turn_index": 1,
        "turn_started_at": datetime.now(timezone.utc).isoformat(),
        "question_duration_seconds": 120,
        "answered_turns": 0,
        "probe_counts": {},
        "pending_probe": None,
        "history": [],
        "config": {"is_practice": True},
        "questions": [
            {"id": "q1", "prompt_text": "Question one", "stage": "technical_core"},
            {"id": "q2", "prompt_text": "Question two", "stage": "behavioral"},
        ],
    }
    doc.update(overrides)
    return doc


@pytest.fixture()
def setup(monkeypatch):
    monkeypatch.setenv("AGENT_SERVICE_TOKEN", SERVICE_TOKEN)
    db = FakeDB(_session())
    calls = {"scorecard": []}
    monkeypatch.setattr(agent_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(
        agent_routes,
        "build_interview_contract",
        lambda sid, doc=None, turn=1, state="QUESTION_READY": {
            "state": state,
            "turn_index": turn,
            "mode": "practice",
            "question_id": ((doc or {}).get("questions") or [{}])[max(0, turn - 1)].get("id"),
        },
    )
    monkeypatch.setattr(
        agent_routes,
        "generate_dynamic_scorecard",
        lambda sid, doc=None, req=None: calls["scorecard"].append(sid),
    )
    app = Flask(__name__)
    app.register_blueprint(agent_routes.agent_bp)
    return app.test_client(), db, calls


def _headers(token=SERVICE_TOKEN):
    return {"X-Agent-Service-Token": token}


def test_service_token_required(setup, monkeypatch):
    client, _db, _calls = setup
    assert client.get("/api/internal/agent/session/s1").status_code == 401
    assert client.get("/api/internal/agent/session/s1", headers=_headers("wrong")).status_code == 401
    monkeypatch.delenv("AGENT_SERVICE_TOKEN")
    assert client.get("/api/internal/agent/session/s1", headers=_headers()).status_code == 503


def test_session_context_and_terminal_guard(setup):
    client, db, _calls = setup
    response = client.get("/api/internal/agent/session/s1", headers=_headers())
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["mode"] == "practice"
    assert payload["contract"]["question_id"] == "q1"

    db.interview_sessions.docs[0]["status"] = "completed"
    assert client.get("/api/internal/agent/session/s1", headers=_headers()).status_code == 409


def test_turn_commit_advances_and_is_idempotent(setup):
    client, db, _calls = setup
    body = {
        "question_id": "q1",
        "answer": "I would use a token bucket.",
        "idempotency_key": "answer:s1:turn-1:q-q1",
        "scores": {"relevance": 7, "depth": 6, "correctness": 8},
        "decision": "PASS",
        "interviewer_line": "Makes sense.",
    }
    response = client.post("/api/internal/agent/turn/s1", json=body, headers=_headers())
    assert response.status_code == 200
    assert response.get_json()["finished"] is False
    assert db.interview_sessions.docs[0]["turn_index"] == 2
    assert len(db.interview_sessions.docs[0]["history"]) == 1

    replay = client.post("/api/internal/agent/turn/s1", json=body, headers=_headers())
    assert replay.status_code == 200
    assert replay.get_json()["idempotent_replay"] is True
    assert len(db.interview_sessions.docs[0]["history"]) == 1


def test_turn_commit_rejects_stale_question_and_deadline(setup):
    client, db, _calls = setup
    body = {"question_id": "q2", "answer": "x", "idempotency_key": "k1"}
    response = client.post("/api/internal/agent/turn/s1", json=body, headers=_headers())
    assert response.status_code == 409
    assert response.get_json()["error_code"] == "QUESTION_STALE"

    db.interview_sessions.docs[0]["turn_started_at"] = (
        datetime.now(timezone.utc) - timedelta(seconds=300)
    ).isoformat()
    body = {"question_id": "q1", "answer": "x", "idempotency_key": "k2"}
    response = client.post("/api/internal/agent/turn/s1", json=body, headers=_headers())
    assert response.status_code == 409
    assert response.get_json()["error_code"] == "question_expired"


def test_probe_turn_keeps_turn_index(setup):
    client, db, _calls = setup
    body = {
        "question_id": "q1",
        "answer": "I used a queue.",
        "idempotency_key": "k-probe",
        "decision": "PROBE_FURTHER",
        "probe": {"question": "How does the queue drain on consumer failure?", "dimension": "depth"},
    }
    response = client.post("/api/internal/agent/turn/s1", json=body, headers=_headers())
    assert response.status_code == 200
    session = db.interview_sessions.docs[0]
    assert session["turn_index"] == 1
    assert session["pending_probe"]["text"].startswith("How does the queue")


def test_proctoring_counts_and_end_session(setup):
    client, db, calls = setup
    for _ in range(2):
        response = client.post(
            "/api/internal/agent/proctoring/s1",
            json={"event_type": "tab_switch", "detail": "blur"},
            headers=_headers(),
        )
        assert response.status_code == 200
    assert response.get_json()["warningCount"] == 2
    assert response.get_json()["terminated"] is False

    response = client.post("/api/internal/agent/end/s1", headers=_headers())
    assert response.status_code == 200
    assert response.get_json()["finished"] is True
    assert calls["scorecard"] == ["s1"]
    again = client.post("/api/internal/agent/end/s1", headers=_headers())
    assert again.get_json()["already_terminal"] is True


def test_final_turn_ends_session_and_generates_scorecard(setup):
    client, db, calls = setup
    db.interview_sessions.docs[0]["turn_index"] = 2
    body = {
        "question_id": "q2",
        "answer": "We disagreed about the schema.",
        "idempotency_key": "k-final",
        "scores": {"relevance": 8, "depth": 7, "correctness": 7},
        "decision": "PASS",
        "finished": True,
    }
    response = client.post("/api/internal/agent/turn/s1", json=body, headers=_headers())
    assert response.status_code == 200
    assert response.get_json()["finished"] is True
    assert db.interview_sessions.docs[0]["status"] == "completed"
    assert calls["scorecard"] == ["s1"]
