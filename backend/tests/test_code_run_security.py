"""Code-run hardening: no fake passes, no host sandbox outside development."""
from types import SimpleNamespace

import pytest
from flask import Flask, g

from app.interview import routes as interview_routes
from app.services import code_execution_service
from sandbox import judge0_client


class _FakeCollection:
    def __init__(self):
        self.docs = []

    def insert_one(self, doc):
        self.docs.append(doc)

    def find_one(self, query, *a, **k):
        return self.docs[0] if self.docs else None

    def update_one(self, *a, **k):
        return SimpleNamespace(modified_count=1)


class _FakeDB:
    def __init__(self):
        self.interview_sessions = _FakeCollection()


def _patch_session(monkeypatch):
    db = _FakeDB()
    db.interview_sessions.insert_one({"id": "sess-1", "candidate_id": "cand-1"})
    monkeypatch.setattr(code_execution_service, "get_mongo_db", lambda: db)
    monkeypatch.setattr(code_execution_service, "_authenticate_request", lambda: (None, None))
    return db


def test_harness_is_always_appended_even_if_candidate_pastes_it():
    harness = "print('PASSED' if True else 'FAILED')"
    exec_code, marker = code_execution_service._build_marked_exec_code(
        f"# candidate pasted the harness\n{harness}",
        {"testHarness": {"python": harness}},
        "python",
    )
    # The pasted copy stays as-is, and the marked harness is appended anyway.
    assert exec_code.count(harness) == 1
    assert f"{marker}_PASS" in exec_code
    assert exec_code.index(f"{marker}_PASS") > exec_code.index(harness)


def test_judge0_accepted_without_markers_is_not_a_pass(monkeypatch):
    _patch_session(monkeypatch)
    monkeypatch.setattr(judge0_client, "BASE_URL", "http://judge0.local")
    monkeypatch.setattr(
        judge0_client,
        "execute",
        lambda **kwargs: judge0_client.Judge0Result(
            stdout="hello\n", stderr="", status_id=judge0_client.STATUS_ACCEPTED,
            time_s="0.01", memory_kb=1024, raw={},
        ),
    )
    app = Flask(__name__)
    with app.test_request_context(json={"code": "print('hello')", "language": "python"}):
        from flask import request as flask_req
        resp, code = code_execution_service.execute_sandbox_code(
            "sess-1", flask_req, lambda *a: {"testHarness": {"python": "print('PASSED')"}}
        )
        payload = resp.get_json()
    assert code == 200
    assert payload["success"] is False
    assert payload["status"] == "NO_TESTS_RAN"
    assert payload["passedCount"] == 0


def test_host_run_without_markers_is_not_a_pass(monkeypatch):
    _patch_session(monkeypatch)
    monkeypatch.setattr(judge0_client, "BASE_URL", "")
    monkeypatch.delenv("APP_ENV", raising=False)
    app = Flask(__name__)
    with app.test_request_context(json={"code": "print('hello')", "language": "python"}):
        from flask import request as flask_req
        resp, code = code_execution_service.execute_sandbox_code(
            "sess-1", flask_req, lambda *a: {"testHarness": {}}
        )
        payload = resp.get_json()
    assert code == 200
    assert payload["success"] is False
    assert payload["status"] == "NO_TESTS_RAN"


def test_judge0_is_required_outside_development(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(judge0_client, "BASE_URL", "")
    with pytest.raises(RuntimeError):
        code_execution_service._require_judge0_outside_development()

    monkeypatch.setenv("APP_ENV", "development")
    code_execution_service._require_judge0_outside_development()  # no raise


def test_route_rate_limit_and_language_gate(monkeypatch):
    calls = []
    monkeypatch.setattr(
        interview_routes, "execute_sandbox_code",
        lambda *a: (calls.append(a) or ({"delegated": True}, 200)),
    )
    app = Flask(__name__)

    # Rate limited -> 429, no execution.
    monkeypatch.setattr("core.simple_limiter.allow", lambda *a, **k: False)
    with app.test_request_context(json={"code": "print(1)", "language": "python"}):
        g.user = {"id": "u1"}
        resp, code = interview_routes.run_interview_code.__wrapped__("sess-1")
    assert code == 429
    assert resp.get_json()["status"] == "Rate Limited"
    assert calls == []

    # Allowed again, but a language the UI does not enable -> rejected.
    monkeypatch.setattr("core.simple_limiter.allow", lambda *a, **k: True)
    with app.test_request_context(json={"code": "print(1)", "language": "java"}):
        g.user = {"id": "u1"}
        resp, code = interview_routes.run_interview_code.__wrapped__("sess-1")
    assert code == 200
    assert resp.get_json()["status"] == "Unsupported Language"
    assert calls == []

    # Enabled language -> delegated.
    with app.test_request_context(json={"code": "print(1)", "language": "python"}):
        g.user = {"id": "u1"}
        interview_routes.run_interview_code.__wrapped__("sess-1")
    assert len(calls) == 1
