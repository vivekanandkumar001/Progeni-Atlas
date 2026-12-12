"""
Marathon Hardening Suite for Progeni Atlas Backend, Voice & Compliance.

Covers:
1. CodeExecutionService: custom stdin execution, type-safety, size limits,
   AST/regex security blocking, and mocked Judge0 compilation error / custom mode.
2. RecordingService & recording endpoints: session_id path-traversal sanitization,
   416 invalid/out-of-bounds Range, private Cache-Control, purge_session_recording
   (.webm & .mp4), and @require_session_access auth/ownership enforcement on
   /chunk, /finalize, and /stream (Bearer + tp_session cookie).
3. Compliance: candidate_privacy_purge_data (PII redaction including candidate_phone,
   resume_summary, whiteboard_snapshot, proctoring_events by session_id, video purge,
   zero-session handling) and super_admin_bias_audit_extract (Four-Fifths < 0.80
   adverse impact detection, null/string score safety, zero-interview & zero-selection
   division-by-zero handling).
"""
import base64
import os
import sys
from flask import Flask

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import code_execution_service, recording_service  # noqa: E402
from core import security as core_security  # noqa: E402
from routes import billing_routes, candidate_routes, recruiter_routes, super_admin_routes  # noqa: E402
from app.interview import routes as interview_routes  # noqa: E402
from sandbox import judge0_client  # noqa: E402


# ---------------------------------------------------------------------------
# Minimal in-memory MongoDB mock supporting query filters & updates
# ---------------------------------------------------------------------------

def _matches_filter(doc: dict, query: dict | None) -> bool:
    if not query:
        return True
    for key, cond in query.items():
        if key == "$or":
            if not any(_matches_filter(doc, sub) for sub in cond):
                return False
            continue
        val = doc.get(key)
        if isinstance(cond, dict):
            if "$in" in cond and val not in cond["$in"]:
                return False
            if "$exists" in cond:
                exists = key in doc
                if bool(cond["$exists"]) != exists:
                    return False
            if "$ne" in cond and val == cond["$ne"]:
                return False
        else:
            if val != cond:
                return False
    return True


class _FakeCollection:
    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    def find_one(self, query=None, projection=None):
        for d in self.docs:
            if _matches_filter(d, query):
                return dict(d)
        return None

    def find(self, query=None, projection=None):
        return [dict(d) for d in self.docs if _matches_filter(d, query)]

    def count_documents(self, query=None):
        return sum(1 for d in self.docs if _matches_filter(d, query))

    def insert_one(self, doc):
        self.docs.append(dict(doc))
        return type("InsertResult", (), {"inserted_id": doc.get("id", "1")})()

    def update_one(self, query, update, upsert=False):
        modified = 0
        fields = update.get("$set", {})
        incs = update.get("$inc", {})
        for d in self.docs:
            if _matches_filter(d, query):
                d.update(fields)
                for ik, iv in incs.items():
                    d[ik] = (d.get(ik) or 0) + iv
                modified += 1
                break
        if modified == 0 and upsert:
            new_doc = dict(fields)
            for ik, iv in incs.items():
                new_doc[ik] = iv
            if isinstance(query, dict):
                for qk, qv in query.items():
                    if not qk.startswith("$") and not isinstance(qv, dict) and qk not in new_doc:
                        new_doc[qk] = qv
            self.docs.append(new_doc)
        return type("UpdateResult", (), {"modified_count": modified})()

    def update_many(self, query, update):
        modified = 0
        fields = update.get("$set", {})
        for d in self.docs:
            if _matches_filter(d, query):
                d.update(fields)
                modified += 1
        return type("UpdateResult", (), {"modified_count": modified})()

    def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not _matches_filter(d, query)]
        return type("DeleteResult", (), {"deleted_count": before - len(self.docs)})()


class _FakeDB:
    def __init__(self):
        self.users = _FakeCollection()
        self.interview_sessions = _FakeCollection()
        self.proctoring_events = _FakeCollection()
        self.resume_vectors = _FakeCollection()
        self.candidate_data_deletion_requests = _FakeCollection()
        self.audit_logs = _FakeCollection()
        self.candidate_drills = _FakeCollection()
        self.billing_orders = _FakeCollection()
        self.wallets = _FakeCollection()
        self.wallet_transactions = _FakeCollection()
        self.ats_sync_logs = _FakeCollection()
        self.ats_integrations = _FakeCollection()
        self.interview_invitations = _FakeCollection()
        self.candidate_notifications = _FakeCollection()


def _make_test_app():
    app = Flask(__name__)
    app.register_blueprint(interview_routes.interview_bp)
    app.register_blueprint(candidate_routes.candidate_bp)
    app.register_blueprint(super_admin_routes.super_admin_bp)
    return app


def _patch_auth_and_db(monkeypatch, db: _FakeDB, token_map: dict[str, dict], users_by_id: dict[str, dict]):
    for mod in (core_security, interview_routes, candidate_routes, super_admin_routes, code_execution_service):
        monkeypatch.setattr(mod, "get_mongo_db", lambda: db)
    monkeypatch.setattr(core_security, "_decode_access_token", lambda tok: token_map.get(tok))
    monkeypatch.setattr(core_security, "resolve_user", lambda uid: users_by_id.get(str(uid)))


# ===========================================================================
# 1. CodeExecutionService Hardening Tests
# ===========================================================================

def test_code_execution_security_blocks_import_os_and_eval(monkeypatch):
    ok, err = code_execution_service.validate_code_security("import os\nprint(os.listdir('.'))", "python")
    assert ok is False
    assert "os" in err

    ok, err = code_execution_service.validate_code_security("print(eval('2+2'))", "python")
    assert ok is False
    assert "eval" in err

    ok, err = code_execution_service.validate_code_security("from subprocess import run\nrun(['id'])", "python")
    assert ok is False
    assert "subprocess" in err

    ok, err = code_execution_service.validate_code_security("process.exit(1)", "javascript")
    assert ok is False

    ok, err = code_execution_service.validate_code_security('system("rm -rf /");', "cpp")
    assert ok is False

    # Non-string input safety
    ok, _ = code_execution_service.validate_code_security(None, "python")
    assert ok is True


def test_code_execution_custom_stdin_python_subprocess(monkeypatch):
    db = _FakeDB()
    db.interview_sessions.insert_one({"id": "sess-code-1", "candidate_id": "cand-1"})
    monkeypatch.setattr(code_execution_service, "get_mongo_db", lambda: db)
    monkeypatch.setattr(code_execution_service, "_authenticate_request", lambda: (None, None))
    monkeypatch.setattr(judge0_client, "BASE_URL", "")

    app = Flask(__name__)
    with app.test_request_context(
        "/api/v1/interview-sessions/sess-code-1/code-run",
        method="POST",
        json={
            "code": "name = input().strip()\nprint(f'Hello, {name}!')",
            "language": "python",
            "custom_input": "AtlasCandidate\n",
            "mode": "custom",
        },
    ):
        from flask import request as flask_req
        resp, status_code = code_execution_service.execute_sandbox_code(
            "sess-code-1",
            flask_req,
            lambda sid, meta, req: {},
        )
        payload = resp.get_json()

    assert status_code == 200
    assert payload["success"] is True
    assert payload["status"] == "Custom Run Passed"
    assert payload["mode"] == "custom"
    assert payload["customInput"] == "AtlasCandidate\n"
    assert "Hello, AtlasCandidate!" in payload["stdout"]


def test_code_execution_custom_input_type_safety_and_limits(monkeypatch):
    db = _FakeDB()
    db.interview_sessions.insert_one({"id": "sess-code-2", "candidate_id": "cand-1"})
    monkeypatch.setattr(code_execution_service, "get_mongo_db", lambda: db)
    monkeypatch.setattr(code_execution_service, "_authenticate_request", lambda: (None, None))
    monkeypatch.setattr(judge0_client, "BASE_URL", "")

    app = Flask(__name__)

    # Null code must return Empty Code (not execute literal "None")
    with app.test_request_context(json={"code": None, "language": "python"}):
        from flask import request as flask_req
        resp, code = code_execution_service.execute_sandbox_code("sess-code-2", flask_req, lambda *a: {})
        assert code == 200
        assert resp.get_json()["status"] == "Empty Code"

    # Integer 0 custom_input must be preserved as "0", not coerced to ""
    with app.test_request_context(json={"code": "print(int(input()) + 5)", "language": "python", "custom_input": 0}):
        from flask import request as flask_req
        resp, code = code_execution_service.execute_sandbox_code("sess-code-2", flask_req, lambda *a: {})
        payload = resp.get_json()
        assert code == 200
        assert payload["success"] is True
        assert payload["customInput"] == "0"
        assert "5" in payload["stdout"]

    # Oversized custom_input must be rejected cleanly
    oversized_stdin = "A" * (code_execution_service.MAX_STDIN_CHARS + 1)
    with app.test_request_context(json={"code": "print('ok')", "language": "python", "custom_input": oversized_stdin}):
        from flask import request as flask_req
        resp, code = code_execution_service.execute_sandbox_code("sess-code-2", flask_req, lambda *a: {})
        payload = resp.get_json()
        assert code == 200
        assert payload["success"] is False
        assert payload["status"] == "Input Limit Exceeded"


def test_code_execution_judge0_compile_output_and_custom_mode(monkeypatch):
    db = _FakeDB()
    db.interview_sessions.insert_one({"id": "sess-j0", "candidate_id": "cand-1"})
    monkeypatch.setattr(code_execution_service, "get_mongo_db", lambda: db)
    monkeypatch.setattr(code_execution_service, "_authenticate_request", lambda: (None, None))
    monkeypatch.setattr(judge0_client, "BASE_URL", "http://judge0.local")

    # Judge0 compilation error with compile_output instead of stderr
    compile_err_b64 = base64.b64encode(b"error: expected ';' before '}' token").decode("ascii")
    monkeypatch.setattr(
        judge0_client,
        "execute",
        lambda **kwargs: judge0_client.Judge0Result(
            stdout="",
            stderr="",
            status_id=judge0_client.STATUS_COMPILATION_ERROR,
            time_s="0.01",
            memory_kb=1024,
            raw={"compile_output": compile_err_b64},
        ),
    )

    app = Flask(__name__)
    with app.test_request_context(json={"code": "int main() { return 0 }", "language": "cpp", "mode": "custom"}):
        from flask import request as flask_req
        resp, code = code_execution_service.execute_sandbox_code("sess-j0", flask_req, lambda *a: {})
        payload = resp.get_json()
        assert code == 200
        assert payload["success"] is False
        assert payload["status"] == "Compilation Error"
        assert "expected ';'" in payload["stderr"]


# ===========================================================================
# 2. RecordingService & Route Authorization Hardening Tests
# ===========================================================================

def test_recording_service_invalid_session_ids_and_range_416(tmp_path):
    original_dir = recording_service.RECORDINGS_DIR
    recording_service.RECORDINGS_DIR = str(tmp_path)
    try:
        # Path traversal & empty session IDs must be rejected
        for bad_id in ("", "   ", "../", "../../..", None):
            res = recording_service.save_recording_chunk(bad_id, 0, b"data")
            assert res["success"] is False

            fin = recording_service.finalize_recording(bad_id)
            assert fin["success"] is False

            purge = recording_service.purge_session_recording(bad_id)
            assert purge["success"] is False
            assert purge["purged"] is False

        # Negative chunk index must be rejected
        neg = recording_service.save_recording_chunk("valid-sess-1", -1, b"data")
        assert neg["success"] is False

        # Create a valid recording and test 416 + private Cache-Control + purge
        assert recording_service.save_recording_chunk("valid-sess-1", 0, b"0123456789")["success"] is True
        assert recording_service.finalize_recording("valid-sess-1", duration_seconds=12.0)["success"] is True

        full_resp = recording_service.stream_recording_response("valid-sess-1")
        assert full_resp.status_code == 200
        assert "private" in full_resp.headers.get("Cache-Control", "")

        bad_syntax = recording_service.stream_recording_response("valid-sess-1", "bytes=invalid")
        assert bad_syntax.status_code == 416
        assert bad_syntax.headers.get("Content-Range") == "bytes */10"

        oob_range = recording_service.stream_recording_response("valid-sess-1", "bytes=50-100")
        assert oob_range.status_code == 416
        assert oob_range.headers.get("Content-Range") == "bytes */10"

        # Also verify .mp4 fallback purge
        mp4_path = os.path.join(str(tmp_path), "valid-sess-mp4.mp4")
        with open(mp4_path, "wb") as f:
            f.write(b"MP4DATA")
        purge_mp4 = recording_service.purge_session_recording("valid-sess-mp4")
        assert purge_mp4["success"] is True
        assert purge_mp4["purged"] is True
        assert purge_mp4["deleted_files"] == 1
        assert not os.path.exists(mp4_path)

        purge_webm = recording_service.purge_session_recording("valid-sess-1")
        assert purge_webm["success"] is True
        assert purge_webm["deleted_files"] == 1
        assert recording_service.get_recording_path("valid-sess-1") is None
    finally:
        recording_service.RECORDINGS_DIR = original_dir


def test_recording_routes_enforce_session_access_and_cookies(monkeypatch, tmp_path):
    original_dir = recording_service.RECORDINGS_DIR
    recording_service.RECORDINGS_DIR = str(tmp_path)
    try:
        db = _FakeDB()
        owner = {"id": "cand-owner", "email": "owner@example.com", "role": "candidate", "status": "active"}
        stranger = {"id": "cand-stranger", "email": "stranger@example.com", "role": "candidate", "status": "active"}
        db.users.insert_one(owner)
        db.users.insert_one(stranger)
        db.interview_sessions.insert_one({
            "id": "sess-rec-auth",
            "session_id": "sess-rec-auth",
            "candidate_id": "cand-owner",
            "candidate_email": "owner@example.com",
        })

        token_map = {
            "tok-owner": {"sub": "cand-owner", "email": "owner@example.com", "role": "candidate"},
            "tok-stranger": {"sub": "cand-stranger", "email": "stranger@example.com", "role": "candidate"},
        }
        users_by_id = {"cand-owner": owner, "cand-stranger": stranger}
        _patch_auth_and_db(monkeypatch, db, token_map, users_by_id)

        app = _make_test_app()
        client = app.test_client()

        # 1. Unauthenticated callers must get 401 on chunk, finalize, stream
        assert client.post("/api/interview/sess-rec-auth/recording/chunk", data=b"abc").status_code == 401
        assert client.post("/api/interview/sess-rec-auth/recording/finalize", json={}).status_code == 401
        assert client.get("/api/interview/sess-rec-auth/recording/stream").status_code == 401

        # 2. Non-owner caller must get 403 on chunk, finalize, stream
        stranger_hdr = {"Authorization": "Bearer tok-stranger"}
        assert client.post("/api/interview/sess-rec-auth/recording/chunk", data=b"abc", headers=stranger_hdr).status_code == 403
        assert client.post("/api/interview/sess-rec-auth/recording/finalize", json={}, headers=stranger_hdr).status_code == 403
        assert client.get("/api/interview/sess-rec-auth/recording/stream", headers=stranger_hdr).status_code == 403

        # 3. Session owner can upload chunk, finalize (even with malformed duration), and stream via tp_session cookie
        owner_hdr = {"Authorization": "Bearer tok-owner", "X-Chunk-Index": "0"}
        up_res = client.post("/api/interview/sess-rec-auth/recording/chunk", data=b"WEBM_BYTES_12345", headers=owner_hdr)
        assert up_res.status_code == 200
        assert up_res.get_json()["success"] is True

        # Negative chunkIndex rejected
        bad_idx = client.post(
            "/api/interview/sess-rec-auth/recording/chunk",
            data=b"abc",
            headers={"Authorization": "Bearer tok-owner", "X-Chunk-Index": "-5"},
        )
        assert bad_idx.status_code == 400

        fin_res = client.post(
            "/api/interview/sess-rec-auth/recording/finalize",
            json={"durationSeconds": "not-a-float", "questionBookmarks": "invalid"},
            headers={"Authorization": "Bearer tok-owner"},
        )
        assert fin_res.status_code == 200
        assert fin_res.get_json()["success"] is True

        # <video src="/api/interview/.../recording/stream"> authenticates via HttpOnly tp_session cookie
        client.set_cookie("tp_session", "tok-owner")
        stream_res = client.get("/api/interview/sess-rec-auth/recording/stream")
        assert stream_res.status_code == 200
        assert stream_res.data == b"WEBM_BYTES_12345"
        assert "private" in stream_res.headers.get("Cache-Control", "")
    finally:
        recording_service.RECORDINGS_DIR = original_dir


# ===========================================================================
# 3. Compliance Hardening Tests (Privacy Purge & LL144 Bias Audit)
# ===========================================================================

def test_candidate_privacy_purge_data_redacts_all_pii_and_purges_video(monkeypatch, tmp_path):
    original_dir = recording_service.RECORDINGS_DIR
    recording_service.RECORDINGS_DIR = str(tmp_path)
    try:
        db = _FakeDB()
        cand = {"id": "cand-purge-1", "email": "alice@example.com", "role": "candidate", "status": "active"}
        db.users.insert_one(cand)
        db.interview_sessions.insert_one({
            "id": "sess-purge-1",
            "session_id": "sess-purge-1",
            "candidate_id": "cand-purge-1",
            "candidate_email": "alice@example.com",
            "candidate_name": "Alice Doe",
            "full_name": "Alice Doe",
            "phone": "+15550100",
            "candidate_phone": "+15550100",
            "resume_summary": "10 years Python at SecretCorp",
            "whiteboard_snapshot": {"elements": [{"text": "Alice SSN"}], "dataUrl": "data:image/png;base64,abc"},
            "playback_url": "/api/interview/sess-purge-1/recording/stream",
            "recording_url": "/api/interview/sess-purge-1/recording/stream",
            "history": [{"turn_index": 1, "answer": "My personal email is alice@example.com"}],
        })
        # Proctoring event linked only by session_id (no candidate_id) + one linked by candidate_id
        db.proctoring_events.insert_one({"session_id": "sess-purge-1", "event_type": "tab_switch"})
        db.proctoring_events.insert_one({"candidate_id": "cand-purge-1", "event_type": "paste_event"})
        db.resume_vectors.insert_one({"candidate_id": "cand-purge-1", "vector": [0.1, 0.2]})

        # Write real video recording on disk
        recording_service.save_recording_chunk("sess-purge-1", 0, b"VIDEO_DATA")
        recording_service.finalize_recording("sess-purge-1")
        assert recording_service.get_recording_path("sess-purge-1") is not None

        _patch_auth_and_db(
            monkeypatch,
            db,
            {"tok-alice": {"sub": "cand-purge-1", "email": "alice@example.com", "role": "candidate"}},
            {"cand-purge-1": cand},
        )
        app = _make_test_app()
        client = app.test_client()

        res = client.post("/api/candidate/privacy/purge-data", headers={"Authorization": "Bearer tok-alice"})
        assert res.status_code == 200
        body = res.get_json()
        assert body["success"] is True
        assert body["report"]["video_recordings_deleted"] == 1
        assert body["report"]["proctoring_events_deleted"] == 2
        assert body["report"]["resume_embeddings_deleted"] == 1
        assert body["report"]["sessions_redacted"] == 1

        # Video file must be erased from disk
        assert recording_service.get_recording_path("sess-purge-1") is None

        # Session PII fields must all be redacted
        sess = db.interview_sessions.find_one({"id": "sess-purge-1"})
        assert sess["candidate_email"] == "[deleted-on-request]"
        assert sess["candidate_name"] == "[deleted-on-request]"
        assert sess["full_name"] == "[deleted-on-request]"
        assert sess["phone"] == "[deleted-on-request]"
        assert sess["candidate_phone"] == "[deleted-on-request]"
        assert sess["resume_summary"] == "[deleted-on-request]"
        assert sess["whiteboard_snapshot"] is None
        assert sess["playback_url"] is None
        assert sess["recording_url"] is None
        assert sess["history"] == []
        assert db.proctoring_events.count_documents({}) == 0
        assert db.resume_vectors.count_documents({}) == 0

        # Calling again with 0 matching sessions (now redacted) succeeds cleanly
        cand2 = {"id": "cand-empty", "email": "empty@example.com", "role": "candidate", "status": "active"}
        _patch_auth_and_db(
            monkeypatch,
            db,
            {"tok-empty": {"sub": "cand-empty", "email": "empty@example.com", "role": "candidate"}},
            {"cand-empty": cand2},
        )
        empty_res = client.post("/api/candidate/privacy/purge-data", headers={"Authorization": "Bearer tok-empty"})
        assert empty_res.status_code == 200
        assert empty_res.get_json()["report"]["sessions_redacted"] == 0
    finally:
        recording_service.RECORDINGS_DIR = original_dir


def test_super_admin_bias_audit_four_fifths_and_edge_cases(monkeypatch):
    db = _FakeDB()
    admin = {"id": "sa-1", "email": "sa@progeni.io", "role": "super_admin", "status": "active"}
    db.users.insert_one(admin)
    _patch_auth_and_db(
        monkeypatch,
        db,
        {"tok-sa": {"sub": "sa-1", "email": "sa@progeni.io", "role": "super_admin"}},
        {"sa-1": admin},
    )
    app = _make_test_app()
    client = app.test_client()

    # Case 1: Zero completed interviews -> safe NO_COHORT_DATA response
    r_empty = client.get("/api/super-admin/data-governance/bias-audit", headers={"Authorization": "Bearer tok-sa"})
    assert r_empty.status_code == 200
    d_empty = r_empty.get_json()
    assert d_empty["total_completed_interviews"] == 0
    assert d_empty["adverse_impact_table"] == []
    assert d_empty["verdict"].startswith("NO_COHORT_DATA")

    # Case 2: Zero selections across all groups -> no ZeroDivisionError, impactRatio == 1.0
    for i in range(5):
        db.interview_sessions.insert_one({
            "id": f"z-{i}", "status": "completed", "program": "CohortZero",
            "total_score": None, "score": "N/A", "recommendation": "NO_HIRE",
        })
    r_zero_sel = client.get("/api/super-admin/data-governance/bias-audit", headers={"Authorization": "Bearer tok-sa"})
    assert r_zero_sel.status_code == 200
    d_zero = r_zero_sel.get_json()
    assert d_zero["adverse_impact_table"][0]["selectedCount"] == 0
    assert d_zero["adverse_impact_table"][0]["impactRatio"] == 1.0
    assert d_zero["adverse_impact_table"][0]["adverseImpactViolated"] is False

    # Case 3: Four-Fifths (< 0.80) adverse impact detection + null/string score parsing
    db.interview_sessions.docs.clear()
    db.users.insert_one({"id": "u-tag", "cohort_tag": "GroupA"})
    # GroupA: 10 candidates, 8 selected (rate = 0.80), including numeric string "85"
    for i in range(8):
        db.interview_sessions.insert_one({
            "id": f"a-sel-{i}", "status": "evaluated", "cohort_tag": "GroupA",
            "total_score": "85" if i == 0 else 80,
        })
    for i in range(2):
        db.interview_sessions.insert_one({
            "id": f"a-rej-{i}", "status": "evaluated", "cohort_tag": "GroupA",
            "total_score": None, "score": "",
        })
    # GroupB: 10 candidates, 4 selected (rate = 0.40 -> impactRatio = 0.50 < 0.80 -> VIOLATED)
    for i in range(4):
        db.interview_sessions.insert_one({
            "id": f"b-sel-{i}", "status": "completed", "cohort_tag": "GroupB",
            "score": 75,
        })
    for i in range(6):
        db.interview_sessions.insert_one({
            "id": f"b-rej-{i}", "status": "completed", "cohort_tag": "GroupB",
            "total_score": "N/A", "score": "45",
        })
    # GroupC: 3 candidates, 0 selected (sample < 5 -> NOT flagged for adverse impact)
    for i in range(3):
        db.interview_sessions.insert_one({
            "id": f"c-rej-{i}", "status": "completed", "cohort_tag": "GroupC",
            "total_score": 30,
        })

    r_audit = client.get("/api/super-admin/data-governance/bias-audit", headers={"Authorization": "Bearer tok-sa"})
    assert r_audit.status_code == 200
    d_audit = r_audit.get_json()
    assert d_audit["grouped_by"] == "cohort_tag"
    assert d_audit["verdict"].startswith("COHORT_AUDIT_VERIFIED")
    by_group = {row["group"]: row for row in d_audit["adverse_impact_table"]}

    assert by_group["GroupA"]["selectionRate"] == 0.8
    assert by_group["GroupA"]["impactRatio"] == 1.0
    assert by_group["GroupA"]["adverseImpactViolated"] is False

    assert by_group["GroupB"]["selectedCount"] == 4
    assert by_group["GroupB"]["selectionRate"] == 0.4
    assert by_group["GroupB"]["impactRatio"] == 0.5
    assert by_group["GroupB"]["adverseImpactViolated"] is True

    assert by_group["GroupC"]["impactRatio"] == 0.0
    assert by_group["GroupC"]["adverseImpactViolated"] is False


# ===========================================================================
# 4. Round 2 Hardening Tests (RECORDING_DIR Config & sandboxMode)
# ===========================================================================

def test_recording_dir_resolution_and_ephemeral_fallback(monkeypatch, tmp_path):
    custom_dir = str(tmp_path / "custom_recs")
    monkeypatch.setenv("RECORDING_DIR", custom_dir)
    resolved = recording_service._resolve_recordings_dir()
    assert resolved == os.path.abspath(custom_dir)
    assert os.path.isdir(resolved)

    # Unset RECORDING_DIR -> resolves to core.constants.RECORDING_DIR
    monkeypatch.delenv("RECORDING_DIR", raising=False)
    from core import constants as core_constants
    resolved_default = recording_service._resolve_recordings_dir()
    assert resolved_default == os.path.abspath(core_constants.RECORDING_DIR)

    # Unwritable preferred dir -> falls back to progeni_recordings in temp/ephemeral dir
    monkeypatch.setenv("RECORDING_DIR", str(tmp_path / "readonly_recs"))
    monkeypatch.setattr(recording_service, "_ensure_writable_dir", lambda path: False)
    fallback = recording_service._resolve_recordings_dir()
    assert fallback.endswith("progeni_recordings")


def test_code_execution_sandbox_mode_and_production_warning(monkeypatch, caplog):
    db = _FakeDB()
    db.interview_sessions.insert_one({"id": "sess-mode-1", "candidate_id": "cand-1"})
    monkeypatch.setattr(code_execution_service, "get_mongo_db", lambda: db)
    monkeypatch.setattr(code_execution_service, "_authenticate_request", lambda: (None, None))
    monkeypatch.setattr(judge0_client, "BASE_URL", "")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("ALLOW_HOST_CODE_FALLBACK", raising=False)

    app = Flask(__name__)
    # Production without JUDGE0_URL and without explicit ALLOW_HOST_CODE_FALLBACK fails closed (503)
    with caplog.at_level("WARNING", logger="progeni_atlas.services.code_execution"):
        with app.test_request_context(json={"code": "print(123)", "language": "python", "mode": "custom"}):
            from flask import request as flask_req
            resp, code = code_execution_service.execute_sandbox_code("sess-mode-1", flask_req, lambda *a: {})
            payload = resp.get_json()
            assert code == 503
            assert payload["success"] is False
            assert payload["sandboxMode"] == "blocked"
    assert any("JUDGE0_URL is not configured in production" in r.message for r in caplog.records)

    # Explicit opt-in ALLOW_HOST_CODE_FALLBACK=true permits host_subprocess
    monkeypatch.setenv("ALLOW_HOST_CODE_FALLBACK", "true")
    with app.test_request_context(json={"code": "print(123)", "language": "python", "mode": "custom"}):
        from flask import request as flask_req
        resp, code = code_execution_service.execute_sandbox_code("sess-mode-1", flask_req, lambda *a: {})
        payload = resp.get_json()
        assert code == 200
        assert payload["sandboxMode"] == "host_subprocess"

    # Judge0 active -> sandboxMode == "judge0"
    monkeypatch.delenv("ALLOW_HOST_CODE_FALLBACK", raising=False)
    monkeypatch.setattr(judge0_client, "BASE_URL", "http://judge0.local")
    monkeypatch.setattr(
        judge0_client,
        "execute",
        lambda **kwargs: judge0_client.Judge0Result(
            stdout="123\n",
            stderr="",
            status_id=judge0_client.STATUS_ACCEPTED,
            time_s="0.01",
            memory_kb=1024,
            raw={},
        ),
    )
    with app.test_request_context(json={"code": "print(123)", "language": "python", "mode": "custom"}):
        from flask import request as flask_req
        resp, code = code_execution_service.execute_sandbox_code("sess-mode-1", flask_req, lambda *a: {})
        payload = resp.get_json()
        assert code == 200
        assert payload["sandboxMode"] == "judge0"


def test_upi_auto_approve_fails_closed_by_default(monkeypatch):
    monkeypatch.delenv("UPI_AUTO_APPROVE_MAX_INR", raising=False)
    assert billing_routes._get_upi_auto_approve_max_inr() == 0.0
    assert billing_routes.UPI_AUTO_APPROVE_MAX_INR == 0.0

    monkeypatch.setenv("UPI_AUTO_APPROVE_MAX_INR", "invalid")
    assert billing_routes._get_upi_auto_approve_max_inr() == 0.0

    monkeypatch.setenv("UPI_AUTO_APPROVE_MAX_INR", "-500")
    assert billing_routes._get_upi_auto_approve_max_inr() == 0.0

    monkeypatch.setenv("UPI_AUTO_APPROVE_MAX_INR", "250")
    assert billing_routes._get_upi_auto_approve_max_inr() == 250.0


def test_ll144_notice_preview_makes_no_false_auditor_claim():
    app = Flask(__name__)
    with app.test_request_context("/api/super-admin/ll144/notice-preview?job_title=SDE&company=Acme"):
        fn = super_admin_routes.super_admin_ll144_notice_preview.__wrapped__
        resp, status = fn()
        payload = resp.get_json()
        assert status == 200
        notice = payload["notice"]
        assert "(independent auditor summary) is published" not in notice
        assert "This notice complies with NYC Local Law 144" not in notice
        assert "must procure and link their own annual independent third-party bias audit summary" in notice
        assert "atlas.progeni.live/ai-transparency" in notice


# ===========================================================================
# 5. P0 Backend Hardening Regression Tests
# ===========================================================================

def test_scorecard_cache_hit_with_unscored_conversational_turns(monkeypatch):
    from app.services import llm_service

    monkeypatch.setattr(interview_routes, "get_mongo_db", lambda: None)
    monkeypatch.setattr(
        interview_routes,
        "get_current_candidate",
        lambda _req: ({"id": "cand-1", "full_name": "Alex"}, None, []),
    )

    def _boom(*_args, **_kwargs):
        raise AssertionError("LLM scorer/filter must not run on sanitized cache hit")

    monkeypatch.setattr(llm_service, "generate_scorecard", _boom)
    monkeypatch.setattr(llm_service, "filter_scorecard_strengths", _boom)

    session_doc = {
        "id": "sess-cache-conv",
        "job_title": "Backend Engineer",
        "history": [
            {
                "turn_index": 1,
                "stage": "warm_open",
                "question": "Welcome! Ready to get started?",
                "answer": "Yes, excited to discuss distributed systems today.",
                "unscored": True,
                "is_timeout": False,
                "scores": None,
            },
            {
                "turn_index": 2,
                "stage": "technical_core",
                "question": "How do you prevent cache stampedes?",
                "answer": "I used request coalescing with singleflight and jittered TTLs.",
                "unscored": False,
                "scores": {"relevance": 9, "depth": 9, "correctness": 9},
            },
            {
                "turn_index": 3,
                "stage": "candidate_questions",
                "question": "Do you have any questions for me?",
                "answer": "What does the team's deployment cadence look like?",
                "unscored": True,
                "is_timeout": False,
                "scores": None,
            },
        ],
        "scorecard": {
            "status": "COMPLETED",
            "overall_score": 90,
            "recommendation": "STRONG_HIRE",
            "executive_summary": "Strong systems candidate.",
            "strengths": ["Implemented singleflight request coalescing with jittered TTLs."],
            "strengths_sanitized": True,
            "concerns": [],
            "competencies": [{"competency": "Caching", "score": 90}],
            "overall_parameter_scores": [
                {"name": "Relevance", "score": 9.0, "percentage": 90.0},
                {"name": "Technical Depth", "score": 9.0, "percentage": 90.0},
                {"name": "Correctness & Accuracy", "score": 9.0, "percentage": 90.0},
            ],
        },
    }

    scorecard = interview_routes.generate_dynamic_scorecard("sess-cache-conv", session_doc, None)
    assert scorecard["overall_score"] == 90
    assert scorecard["recommendation"] == "STRONG_HIRE"
    assert scorecard["strengths"] == ["Implemented singleflight request coalescing with jittered TTLs."]


def test_speak_stream_falls_back_to_gemini_and_populates_cache(monkeypatch):
    import sys as _sys
    import types as _types

    app = _make_test_app()
    db = _FakeDB()
    db.interview_sessions.insert_one({"id": "sess-tts-1", "candidate_id": "cand-1"})
    _patch_auth_and_db(
        monkeypatch,
        db,
        {"tok-cand": {"sub": "cand-1", "role": "candidate"}},
        {"cand-1": {"id": "cand-1", "role": "candidate", "status": "active"}},
    )
    monkeypatch.setattr(interview_routes, "get_current_candidate", lambda _req: ({"id": "cand-1"}, None, []))
    monkeypatch.setattr(interview_routes, "_TTS_AUDIO_CACHE", {})

    class _EmptyCommunicate:
        def __init__(self, *_a, **_kw):
            pass

        async def stream(self):
            if False:
                yield {}

    fake_edge_mod = _types.SimpleNamespace(Communicate=_EmptyCommunicate)
    monkeypatch.setitem(_sys.modules, "edge_tts", fake_edge_mod)

    gem_calls = []

    def _fake_gemini(clean_text, meter=None):
        gem_calls.append(clean_text)
        if meter is not None:
            meter["provider"] = "gemini"
            meter["model"] = "gemini-2.5-flash-preview-tts"
        return b"RIFF-WAV-AUDIO", "audio/wav"

    monkeypatch.setattr(interview_routes, "_generate_gemini_tts", _fake_gemini)
    monkeypatch.setattr(interview_routes, "_generate_openai_tts", lambda *_a, **_kw: None)

    client = app.test_client()
    r1 = client.post(
        "/api/interview/sess-tts-1/speak/stream",
        headers={"Authorization": "Bearer tok-cand"},
        json={"text": "Explain consistent hashing.", "voice": "default"},
    )
    assert r1.status_code == 200
    assert r1.data == b"RIFF-WAV-AUDIO"
    assert len(gem_calls) == 1

    cache_key = interview_routes._tts_cache_key("Explain consistent hashing.", "default")
    assert interview_routes._TTS_AUDIO_CACHE[cache_key] == (b"RIFF-WAV-AUDIO", "audio/wav")

    # Second call hits RAM cache directly without calling edge_tts or Gemini again
    r2 = client.post(
        "/api/interview/sess-tts-1/speak/stream",
        headers={"Authorization": "Bearer tok-cand"},
        json={"text": "Explain consistent hashing.", "voice": "default"},
    )
    assert r2.status_code == 200
    assert r2.data == b"RIFF-WAV-AUDIO"
    assert len(gem_calls) == 1


def test_candidate_profile_put_snake_case_and_get_phone(monkeypatch):
    app = _make_test_app()
    db = _FakeDB()
    user_doc = {
        "id": "cand-prof-1",
        "email": "prof@example.com",
        "full_name": "Old Name",
        "phone": "",
        "role": "candidate",
        "status": "active",
    }
    db.users.insert_one(user_doc)
    _patch_auth_and_db(
        monkeypatch,
        db,
        {"tok-prof": {"sub": "cand-prof-1", "role": "candidate"}},
        {"cand-prof-1": user_doc},
    )
    monkeypatch.setattr(
        candidate_routes,
        "get_current_candidate",
        lambda _req: (db.users.find_one({"id": "cand-prof-1"}), None, []),
    )

    client = app.test_client()
    put_resp = client.put(
        "/api/candidate/profile",
        headers={"Authorization": "Bearer tok-prof"},
        json={
            "full_name": "Priya Sharma",
            "phone": "+91-9876543210",
            "academic_year": "Final Year",
            "college_name": "IIT Bombay",
            "github_url": "https://github.com/priya",
            "linkedin_url": "https://linkedin.com/in/priya",
            "portfolio_url": "https://priya.dev",
        },
    )
    assert put_resp.status_code == 200
    saved = db.users.find_one({"id": "cand-prof-1"})
    assert saved["full_name"] == "Priya Sharma"
    assert saved["phone"] == "+91-9876543210"
    assert saved["academic_year"] == "Final Year"
    assert saved["college_name"] == "IIT Bombay"
    assert saved["github_url"] == "https://github.com/priya"
    assert saved["linkedin_url"] == "https://linkedin.com/in/priya"
    assert saved["portfolio_url"] == "https://priya.dev"

    # Refresh auth user lookup with updated doc and verify GET returns phone + updated fields
    _patch_auth_and_db(
        monkeypatch,
        db,
        {"tok-prof": {"sub": "cand-prof-1", "role": "candidate"}},
        {"cand-prof-1": saved},
    )
    get_resp = client.get(
        "/api/candidate/profile",
        headers={"Authorization": "Bearer tok-prof"},
    )
    assert get_resp.status_code == 200
    profile = get_resp.get_json()
    assert profile["phone"] == "+91-9876543210"
    assert profile["fullName"] == "Priya Sharma"
    assert profile["academicYear"] == "Final Year"
    assert profile["collegeName"] == "IIT Bombay"
    assert profile["githubUrl"] == "https://github.com/priya"
    assert profile["linkedinUrl"] == "https://linkedin.com/in/priya"
    assert profile["portfolioUrl"] == "https://priya.dev"


def test_razorpay_503_hides_env_vars_and_completion_labels_razorpay(monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(billing_routes.billing_bp)

    db = _FakeDB()
    user_doc = {"id": "cand-bill-1", "role": "candidate", "email": "bill@example.com", "status": "active"}
    db.users.insert_one(user_doc)
    for mod in (core_security, billing_routes):
        monkeypatch.setattr(mod, "get_mongo_db", lambda: db)
    monkeypatch.setattr(core_security, "_decode_access_token", lambda tok: {"sub": "cand-bill-1", "role": "candidate"} if tok == "tok-bill" else None)
    monkeypatch.setattr(core_security, "resolve_user", lambda uid: user_doc if uid == "cand-bill-1" else None)
    monkeypatch.setattr(billing_routes, "RAZORPAY_KEY_ID", "")
    monkeypatch.setattr(billing_routes, "RAZORPAY_KEY_SECRET", "")

    client = app.test_client()
    r = client.post(
        "/api/billing/wallet/razorpay/order",
        headers={"Authorization": "Bearer tok-bill"},
        json={"amount_inr": 100},
    )
    assert r.status_code == 503
    err_msg = r.get_json()["error"]
    assert "RAZORPAY_KEY_ID" not in err_msg
    assert "RAZORPAY_KEY_SECRET" not in err_msg
    assert "Card & NetBanking checkout is temporarily unavailable" in err_msg

    # Razorpay order completion stamps tx-rzp- and "Money Added via Razorpay"
    db.billing_orders.insert_one({
        "order_id": "PA-RZP-1234567890",
        "userId": "cand-bill-1",
        "gateway": "razorpay",
        "amount_credits": 100.0,
        "amount_inr": 100.0,
        "status": "pending",
    })
    credits = billing_routes._complete_paid_order(
        db,
        db.billing_orders.find_one({"order_id": "PA-RZP-1234567890"}),
        "pay_AbCdEf12345678",
        "Gateway Verified Payment (Ref: pay_AbCdEf12345678)",
        payment_method="razorpay",
    )
    assert credits == 100.0
    tx = db.wallet_transactions.find_one({"orderId": "PA-RZP-1234567890"})
    assert tx is not None
    assert tx["id"].startswith("tx-rzp-")
    assert tx["title"] == "Money Added via Razorpay"


def test_lever_webhook_fails_closed_when_secret_unset_and_governance_note(monkeypatch):
    app = _make_test_app()
    app.register_blueprint(recruiter_routes.recruiter_bp)

    db = _FakeDB()
    sa_doc = {"id": "sa-1", "role": "super_admin", "email": "sa@example.com", "status": "active"}
    db.users.insert_one(sa_doc)
    _patch_auth_and_db(
        monkeypatch,
        db,
        {"tok-sa": {"sub": "sa-1", "role": "super_admin"}},
        {"sa-1": sa_doc},
    )
    monkeypatch.setattr(recruiter_routes, "get_mongo_db", lambda: db)
    monkeypatch.delenv("LEVER_WEBHOOK_SECRET", raising=False)

    client = app.test_client()
    r_unset = client.post("/api/integrations/lever/webhook", json={"event": "candidate_stage_change"})
    assert r_unset.status_code == 503
    assert "not configured" in r_unset.get_json()["error"].lower()

    # Configured secret rejects invalid signature and accepts valid signature
    monkeypatch.setenv("LEVER_WEBHOOK_SECRET", "lever-secret-123")
    r_bad = client.post(
        "/api/integrations/lever/webhook",
        headers={"X-Webhook-Secret": "wrong-secret"},
        json={"event": "candidate_stage_change"},
    )
    assert r_bad.status_code == 401

    r_ok = client.post(
        "/api/integrations/lever/webhook",
        headers={"X-Webhook-Secret": "lever-secret-123"},
        json={"event": "candidate_stage_change", "candidateName": "Ada"},
    )
    assert r_ok.status_code == 200

    # Governance note no longer makes false automatic Cloudinary deletion claim
    r_gov = client.get("/api/super-admin/data-governance", headers={"Authorization": "Bearer tok-sa"})
    assert r_gov.status_code == 200
    note = r_gov.get_json()["deletionNote"]
    assert "automatically sanitize PII and delete Cloudinary binaries" not in note
    assert "local recording purge" in note
