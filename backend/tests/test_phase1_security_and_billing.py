"""Offline unit and route tests verifying Phase 1 security, RBAC, wallet, LiveKit, and worker fixes."""
from __future__ import annotations

import hashlib
import hmac
import io
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from flask import Flask

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("TESTING", "1")
os.environ.setdefault("RAZORPAY_KEY_SECRET", "rzp_test_secret_123456")
os.environ.setdefault("AGENT_SERVICE_TOKEN", "test-agent-service-token")


# ---------------------------------------------------------------------------
# Lightweight in-memory Mongo stub
# ---------------------------------------------------------------------------

def _get_nested(doc: dict, key: str):
    cur = doc
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _set_nested(doc: dict, key: str, value) -> None:
    parts = key.split(".")
    cur = doc
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def _matches(doc: dict, query: dict | None) -> bool:
    if not query:
        return True
    for k, v in query.items():
        if k == "$or":
            if not any(_matches(doc, sub) for sub in v):
                return False
            continue
        if k == "$and":
            if not all(_matches(doc, sub) for sub in v):
                return False
            continue
        actual = _get_nested(doc, k)
        if isinstance(v, dict):
            for op, cmp_val in v.items():
                if op == "$lt":
                    if actual is None or not (actual < cmp_val):
                        return False
                elif op == "$lte":
                    if actual is None or not (actual <= cmp_val):
                        return False
                elif op == "$gt":
                    if actual is None or not (actual > cmp_val):
                        return False
                elif op == "$gte":
                    if actual is None or not (actual >= cmp_val):
                        return False
                elif op == "$in":
                    if actual not in cmp_val:
                        return False
                elif op == "$ne":
                    if actual == cmp_val:
                        return False
                else:
                    if actual != v:
                        return False
        else:
            if actual != v:
                return False
    return True


class _FakeCursor:
    def __init__(self, docs: list[dict]):
        self._docs = list(docs)

    def sort(self, key_or_list, direction=1):
        if isinstance(key_or_list, list):
            for key, dir_val in reversed(key_or_list):
                self._docs.sort(key=lambda d: str(_get_nested(d, key) or ""), reverse=(dir_val == -1))
        else:
            self._docs.sort(key=lambda d: str(_get_nested(d, key_or_list) or ""), reverse=(direction == -1))
        return self

    def limit(self, n: int):
        self._docs = self._docs[:n]
        return self

    def __iter__(self):
        return iter(self._docs)


class _FakeCollection:
    def __init__(self):
        self.docs: list[dict] = []

    def create_index(self, *args, **kwargs):
        return "idx"

    def find_one(self, query: dict | None = None, projection=None):
        for doc in self.docs:
            if _matches(doc, query):
                return dict(doc)
        return None

    def find(self, query: dict | None = None, projection=None):
        return _FakeCursor([dict(d) for d in self.docs if _matches(d, query)])

    def insert_one(self, doc: dict, **kwargs):
        if "_id" not in doc:
            doc["_id"] = uuid.uuid4().hex[:12]
        stored = dict(doc)
        self.docs.append(stored)
        return SimpleNamespace(inserted_id=stored["_id"])

    def update_one(self, query: dict, update: dict, upsert: bool = False, **kwargs):
        target = None
        for doc in self.docs:
            if _matches(doc, query):
                target = doc
                break
        if target is None:
            if not upsert:
                return SimpleNamespace(matched_count=0, modified_count=0)
            target = {}
            for k, v in (query or {}).items():
                if not k.startswith("$") and not isinstance(v, dict):
                    _set_nested(target, k, v)
            if "_id" in target and any(d.get("_id") == target["_id"] for d in self.docs):
                raise RuntimeError(f"E11000 duplicate key error on _id={target['_id']}")
            target.setdefault("_id", uuid.uuid4().hex[:12])
            for k, v in (update.get("$setOnInsert") or {}).items():
                _set_nested(target, k, v)
            self.docs.append(target)
        for k, v in (update.get("$set") or {}).items():
            _set_nested(target, k, v)
        for k, delta in (update.get("$inc") or {}).items():
            cur = _get_nested(target, k) or 0
            _set_nested(target, k, cur + delta)
        for k, item in (update.get("$push") or {}).items():
            lst = target.get(k)
            if not isinstance(lst, list):
                lst = []
                target[k] = lst
            lst.append(item)
        return SimpleNamespace(matched_count=1, modified_count=1)

    def update_many(self, query: dict, update: dict, **kwargs):
        modified = 0
        for doc in self.docs:
            if _matches(doc, query):
                for k, v in (update.get("$set") or {}).items():
                    _set_nested(doc, k, v)
                modified += 1
        return SimpleNamespace(matched_count=modified, modified_count=modified)

    def delete_one(self, query: dict):
        for i, doc in enumerate(self.docs):
            if _matches(doc, query):
                self.docs.pop(i)
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)

    def find_one_and_delete(self, query: dict):
        for i, doc in enumerate(self.docs):
            if _matches(doc, query):
                return dict(self.docs.pop(i))
        return None

    def find_one_and_update(self, query: dict, update: dict, sort=None, upsert: bool = False, return_document=None):
        candidates = [d for d in self.docs if _matches(d, query)]
        if sort and candidates:
            for key, dir_val in reversed(sort):
                candidates.sort(key=lambda d: str(_get_nested(d, key) or ""), reverse=(dir_val == -1))
        if not candidates:
            if not upsert:
                return None
            self.update_one(query, update, upsert=True)
            return dict(self.docs[-1])
        target = candidates[0]
        before = dict(target)
        for k, v in (update.get("$set") or {}).items():
            _set_nested(target, k, v)
        for k, delta in (update.get("$inc") or {}).items():
            cur = _get_nested(target, k) or 0
            _set_nested(target, k, cur + delta)
        if return_document is not None:
            return dict(target)
        return before


class _FakeDB:
    def __init__(self):
        self._cols: dict[str, _FakeCollection] = {}

    def __getattr__(self, name: str) -> _FakeCollection:
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]

    def __getitem__(self, name: str) -> _FakeCollection:
        return self._cols.setdefault(name, _FakeCollection())


def _mint_jwt(user_id: str, email: str, role: str, *, jti: str | None = None, exp_delta: timedelta | None = None) -> str:
    from core.security import SWAMI_SECRET_KEY

    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "jti": jti or uuid.uuid4().hex,
        "iat": now,
        "exp": now + (exp_delta or timedelta(hours=1)),
    }
    return jwt.encode(payload, SWAMI_SECRET_KEY, algorithm="HS256")


# ---------------------------------------------------------------------------
# 1. Security & RBAC tests
# ---------------------------------------------------------------------------

def test_super_admin_verified_strictly_against_fresh_mongo_record(monkeypatch):
    import core.security as sec

    db = _FakeDB()
    db.users.insert_one({"id": "u-org", "email": "org@example.com", "role": "org_admin", "status": "active"})
    db.users.insert_one({"id": "u-adm", "email": "adm@example.com", "role": "admin", "status": "active"})
    db.users.insert_one({"id": "u-demoted", "email": "demoted@example.com", "role": "recruiter", "status": "active"})
    db.users.insert_one({"id": "u-super", "email": "super@example.com", "role": "super_admin", "status": "active"})
    monkeypatch.setattr(sec, "get_mongo_db", lambda: db)

    app = Flask(__name__)

    @app.route("/sa-only")
    @sec.require_super_admin
    def sa_only():
        return {"ok": True}, 200

    client = app.test_client()

    # org_admin and admin must be rejected even on super_admin route
    for uid, email, role in [("u-org", "org@example.com", "org_admin"), ("u-adm", "adm@example.com", "admin")]:
        tok = _mint_jwt(uid, email, role)
        res = client.get("/sa-only", headers={"Authorization": f"Bearer {tok}"})
        assert res.status_code == 403

    # Stale JWT claiming super_admin after DB role changed to recruiter must be rejected
    stale_tok = _mint_jwt("u-demoted", "demoted@example.com", "super_admin")
    res = client.get("/sa-only", headers={"Authorization": f"Bearer {stale_tok}"})
    assert res.status_code == 403

    # Fresh super_admin DB record succeeds
    good_tok = _mint_jwt("u-super", "super@example.com", "super_admin")
    res = client.get("/sa-only", headers={"Authorization": f"Bearer {good_tok}"})
    assert res.status_code == 200


def test_logout_revokes_jti_and_refresh_rotates_single_use_token(monkeypatch):
    import core.security as sec
    import routes.auth_routes as auth

    db = _FakeDB()
    db.users.insert_one({
        "id": "u-cand",
        "email": "cand@example.com",
        "role": "candidate",
        "status": "active",
        "is_email_verified": True,
    })
    monkeypatch.setattr(sec, "get_mongo_db", lambda: db)
    monkeypatch.setattr(auth, "get_mongo_db", lambda: db)
    monkeypatch.setattr(auth, "resolve_user", lambda uid: db.users.find_one({"id": uid}))

    app = Flask(__name__)
    app.register_blueprint(auth.auth_bp)

    @app.route("/me-protected")
    @sec.require_auth
    def me_protected():
        return {"ok": True}, 200

    client = app.test_client()

    access_tok = _mint_jwt("u-cand", "cand@example.com", "candidate", jti="jti-abc-123")
    refresh_raw = auth._issue_refresh_token(db, "u-cand")
    assert refresh_raw

    # Before logout, token works
    assert client.get("/me-protected", headers={"Authorization": f"Bearer {access_tok}"}).status_code == 200

    # Logout revokes access JTI and deletes refresh token
    client.set_cookie("tp_session", access_tok)
    client.set_cookie("tp_refresh", refresh_raw)
    logout_res = client.post("/api/auth/logout")
    assert logout_res.status_code == 200
    assert sec.is_token_revoked("jti-abc-123") is True
    assert client.get("/me-protected", headers={"Authorization": f"Bearer {access_tok}"}).status_code == 401
    assert db.refresh_tokens.find_one({"token_hash": hashlib.sha256(refresh_raw.encode("utf-8")).hexdigest()}) is None

    # Issue a fresh single-use refresh token and verify one-time rotation
    r1 = auth._issue_refresh_token(db, "u-cand")
    client.set_cookie("tp_refresh", r1)
    client.delete_cookie("tp_session")
    ref_ok = client.post("/api/auth/refresh")
    assert ref_ok.status_code == 200
    assert ref_ok.get_json()["success"] is True

    # Replaying old single-use refresh token r1 must fail with 401
    client.set_cookie("tp_refresh", r1)
    ref_replay = client.post("/api/auth/refresh")
    assert ref_replay.status_code == 401

    # Fallback tp_session older than 24h past expiry is rejected
    very_old_tok = _mint_jwt("u-cand", "cand@example.com", "candidate", exp_delta=timedelta(hours=-30))
    client.delete_cookie("tp_refresh")
    client.set_cookie("tp_session", very_old_tok)
    assert client.post("/api/auth/refresh").status_code == 401


def test_oauth_google_and_github_new_user_and_verified_email_filter(monkeypatch):
    import core.security as sec
    import core.wallet as wallet
    import routes.auth_routes as auth

    db = _FakeDB()
    monkeypatch.setattr(sec, "get_mongo_db", lambda: db)
    monkeypatch.setattr(wallet, "get_mongo_db", lambda: db)
    monkeypatch.setattr(auth, "get_mongo_db", lambda: db)
    monkeypatch.setattr(auth, "_rate_allow", lambda *a, **kw: True)
    monkeypatch.setattr(auth, "link_candidate_records_by_email", lambda *a, **kw: None)

    granted_users: list[dict] = []

    def _spy_grant(user_doc, reason="Signup Welcome Credits"):
        assert isinstance(user_doc, dict)
        granted_users.append(user_doc)
        return 15.0

    monkeypatch.setattr(auth, "grant_signup_free_credits", _spy_grant)

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")

    class _FakeResp:
        def __init__(self, status_code: int, payload):
            self.status_code = status_code
            self._payload = payload
            self.ok = 200 <= status_code < 300

        def json(self):
            return self._payload

    class _FakeHttpxClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, **kwargs):
            if "googleapis.com" in url:
                return _FakeResp(200, {"sub": "g-1", "email": "google.new@example.com", "email_verified": "true", "name": "Google User"})
            if url.endswith("/user/emails"):
                return _FakeResp(200, [
                    {"email": "attacker-victim@example.com", "primary": True, "verified": False},
                    {"email": "real.verified@example.com", "primary": False, "verified": True},
                ])
            if url.endswith("/user"):
                return _FakeResp(200, {"id": 999, "login": "ghuser", "name": "GH User", "email": "attacker-victim@example.com"})
            return _FakeResp(404, {})

    monkeypatch.setattr(auth.httpx, "Client", _FakeHttpxClient)

    app = Flask(__name__)
    app.register_blueprint(auth.auth_bp)
    client = app.test_client()

    g_res = client.post("/api/auth/oauth/google", json={"credential": "goog-tok"})
    assert g_res.status_code == 200
    assert g_res.get_json()["user"]["email"] == "google.new@example.com"

    gh_res = client.post("/api/auth/oauth/github", json={"access_token": "gh-tok"})
    assert gh_res.status_code == 200
    assert gh_res.get_json()["user"]["email"] == "real.verified@example.com"
    assert db.users.find_one({"email": "attacker-victim@example.com"}) is None
    assert len(granted_users) == 2


# ---------------------------------------------------------------------------
# 2. Wallet & Payment Guardrails tests
# ---------------------------------------------------------------------------

def test_billing_inr_credit_conversion_razorpay_order_binding_and_readonly_transactions(monkeypatch):
    import core.security as sec
    import core.wallet as wallet
    import routes.billing_routes as billing

    assert wallet.credits_from_billing_account({"availableBalanceUsd": 500, "currency": "INR"}) == 500.0
    assert wallet.credits_from_billing_account({"availableBalanceUsd": 10, "currency": "USD"}) == 925.0

    db = _FakeDB()
    user_doc = {"id": "u-pay", "email": "pay@example.com", "role": "candidate", "org_id": "org-1", "status": "active"}
    db.users.insert_one(user_doc)
    db.billing_accounts.insert_one({"orgId": "org-1", "availableBalanceUsd": 250, "currency": "INR"})
    db.billing_orders.insert_one({
        "order_id": "PA-RZP-HIGH1000",
        "client_order_id": "PA-RZP-HIGH1000",
        "razorpay_order_id": "order_HIGH_1000",
        "userId": "u-pay",
        "gateway": "razorpay",
        "amount_credits": 1000.0,
        "amount_inr": 1000.0,
        "status": "pending",
    })
    db.billing_orders.insert_one({
        "order_id": "PA-UPI-ORDER1",
        "client_order_id": "PA-UPI-ORDER1",
        "userId": "u-pay",
        "gateway": "upi",
        "amount_credits": 50.0,
        "amount_inr": 50.0,
        "status": "pending",
    })
    db.wallet_transactions.insert_one({
        "id": "tx-1",
        "userId": "u-pay",
        "entryType": "recharge_paid",
        "category": "IN",
        "amountCredits": 250.0,
        "createdAt": "2026-01-01T00:00:00+00:00",
    })

    monkeypatch.setattr(sec, "get_mongo_db", lambda: db)
    monkeypatch.setattr(wallet, "get_mongo_db", lambda: db)
    monkeypatch.setattr(billing, "get_mongo_db", lambda: db)
    monkeypatch.setattr(billing, "resolve_user", lambda uid: db.users.find_one({"id": uid}))

    app = Flask(__name__)
    app.register_blueprint(billing.billing_bp)
    client = app.test_client()
    tok = _mint_jwt("u-pay", "pay@example.com", "candidate")
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. GET /wallet creates wallet with 250 credits (1 Credit = 1 INR, NOT USD*92.5)
    w_res = client.get("/api/billing/wallet", headers=headers)
    assert w_res.status_code == 200
    assert w_res.get_json()["wallet"]["availableCredits"] == 250

    # 2. GET /transactions does NOT overwrite db.wallets balance
    db.wallets.update_one({"userId": "u-pay"}, {"$set": {"availableCredits": 999.0}})
    tx_res = client.get("/api/billing/wallet/transactions", headers=headers)
    assert tx_res.status_code == 200
    assert db.wallets.find_one({"userId": "u-pay"})["availableCredits"] == 999.0

    # 3. Order-swapping attack on Razorpay verify-payment must fail (order_SMALL != order_HIGH_1000)
    secret = os.environ["RAZORPAY_KEY_SECRET"].encode("utf-8")
    swapped_sig = hmac.new(secret, b"order_SMALL_1|pay_valid123", hashlib.sha256).hexdigest()
    swap_res = client.post(
        "/api/billing/wallet/verify-payment",
        headers=headers,
        json={
            "order_id": "PA-RZP-HIGH1000",
            "razorpay_order_id": "order_SMALL_1",
            "razorpay_payment_id": "pay_valid123",
            "razorpay_signature": swapped_sig,
        },
    )
    assert swap_res.status_code == 400
    assert db.billing_orders.find_one({"order_id": "PA-RZP-HIGH1000"})["status"] == "pending"

    # Matching razorpay_order_id + signature succeeds and creates collision-proof tx_id
    valid_sig = hmac.new(secret, b"order_HIGH_1000|pay_valid456", hashlib.sha256).hexdigest()
    ok_res = client.post(
        "/api/billing/wallet/verify-payment",
        headers=headers,
        json={
            "order_id": "PA-RZP-HIGH1000",
            "razorpay_order_id": "order_HIGH_1000",
            "razorpay_payment_id": "pay_valid456",
            "razorpay_signature": valid_sig,
        },
    )
    assert ok_res.status_code == 200
    assert db.billing_orders.find_one({"order_id": "PA-RZP-HIGH1000"})["status"] == "paid"

    # 4. UPI_AUTO_APPROVE_MAX_INR=0 fails closed when gateway unreachable
    import requests as _requests
    monkeypatch.delenv("UPI_AUTO_APPROVE_MAX_INR", raising=False)
    monkeypatch.setattr(_requests, "get", lambda *a, **kw: (_ for _ in ()).throw(ConnectionError("offline")))
    utr_res = client.post(
        "/api/billing/wallet/submit-utr",
        headers=headers,
        json={"order_id": "PA-UPI-ORDER1", "utr": "123456789012"},
    )
    assert utr_res.status_code == 200
    assert utr_res.get_json()["status"] == "pending_verification"
    assert db.billing_orders.find_one({"order_id": "PA-UPI-ORDER1"})["status"] == "pending_verification"


# ---------------------------------------------------------------------------
# 3. LiveKit room unification, agent_runtime Mongo replay store, Worker reclaim
# ---------------------------------------------------------------------------

def test_livekit_room_name_unified_across_candidate_and_recruiter(monkeypatch):
    import app.interview.routes as iv_routes
    import app.interview.media_routes as media_routes
    import core.security as sec

    pytest.importorskip("livekit.api")
    db = _FakeDB()
    db.users.insert_one({"id": "u-rec", "email": "rec@org.com", "role": "org_admin", "org_id": "org-a", "status": "active"})
    db.users.insert_one({"id": "u-cand", "email": "cand@org.com", "role": "candidate", "status": "active"})
    db.interview_sessions.insert_one({
        "id": "sess-lk-1",
        "session_id": "sess-lk-1",
        "candidate_id": "u-cand",
        "recruiter_id": "u-rec",
        "org_id": "org-a",
        "status": "in_progress",
        "state": "QUESTION_READY",
    })
    monkeypatch.setattr(sec, "get_mongo_db", lambda: db)
    monkeypatch.setattr(iv_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(media_routes, "get_mongo_db", lambda: db)
    monkeypatch.setenv("LIVEKIT_ENABLED", "true")
    monkeypatch.setenv("LIVEKIT_URL", "wss://livekit.example.com")
    monkeypatch.setenv("LIVEKIT_API_KEY", "lkkey_real_test_key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "lksecret_real_test_secret_1234567890")

    app = Flask(__name__)
    app.register_blueprint(iv_routes.interview_bp)
    client = app.test_client()

    cand_tok = _mint_jwt("u-cand", "cand@org.com", "candidate")
    rec_tok = _mint_jwt("u-rec", "rec@org.com", "org_admin")

    c_res = client.post("/api/v1/interview-sessions/sess-lk-1/candidate-media-token", headers={"Authorization": f"Bearer {cand_tok}"})
    r_res = client.get("/api/v1/interview-sessions/sess-lk-1/recruiter-viewer-token", headers={"Authorization": f"Bearer {rec_tok}"})
    assert c_res.status_code == 200
    assert r_res.status_code == 200

    c_claims = jwt.decode(c_res.get_json()["jwt"], options={"verify_signature": False})
    r_claims = jwt.decode(r_res.get_json()["jwt"], options={"verify_signature": False})

    expected_room = "interview-sess-lk-1"
    assert c_claims["video"]["room"] == expected_room
    assert r_claims["video"]["room"] == expected_room
    assert r_res.get_json()["room"] == expected_room


def test_agent_runtime_build_services_replay_store_and_require_mongo(monkeypatch):
    from dataclasses import replace
    from agent_runtime.auth import MongoReplayStore
    from agent_runtime.config import load_config
    import agent_runtime.main as agent_main

    db = _FakeDB()
    cfg_req = replace(load_config(), require_mongo=True, force_memory=False)
    services = agent_main.build_services(config=cfg_req, db=db)
    assert isinstance(services.replay_store, MongoReplayStore)

    monkeypatch.setattr(agent_main, "_mongo_db", lambda: None)
    with pytest.raises(RuntimeError):
        agent_main.build_services(config=cfg_req, db=None)


def test_worker_reclaims_stale_running_jobs():
    from app.interview.worker import claim_next_job, enqueue_scorecard_job

    db = _FakeDB()
    enqueue_scorecard_job(db, "sess-stale-1")
    stale_time = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat()
    db["scorecard_jobs"].update_one(
        {"session_id": "sess-stale-1"},
        {"$set": {"status": "running", "claimed_at": stale_time, "attempts": 1}},
    )
    claimed = claim_next_job(db, stale_seconds=300)
    assert claimed is not None
    assert claimed["session_id"] == "sess-stale-1"
    assert claimed["status"] == "running"
    assert claimed["attempts"] == 2


def test_agent_routes_settle_billing_on_end_and_final_turn(monkeypatch):
    import app.interview.agent_routes as agent_routes

    db = _FakeDB()
    db.interview_sessions.insert_one({
        "id": "sess-ag-1",
        "session_id": "sess-ag-1",
        "candidate_id": "u-cand",
        "status": "in_progress",
        "state": "QUESTION_READY",
        "turn_index": 1,
        "questions": [],
        "history": [],
    })
    settled: list[str] = []
    monkeypatch.setattr(agent_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(agent_routes, "settle_interview_billing_completion", lambda sid, doc: settled.append(sid) or 5.0)
    monkeypatch.setattr(agent_routes, "generate_dynamic_scorecard", lambda *a, **kw: None)

    app = Flask(__name__)
    app.register_blueprint(agent_routes.agent_bp)
    client = app.test_client()

    res = client.post(
        "/api/internal/agent/end/sess-ag-1",
        headers={"X-Agent-Service-Token": os.environ["AGENT_SERVICE_TOKEN"]},
    )
    assert res.status_code == 200
    assert settled == ["sess-ag-1"]


# ---------------------------------------------------------------------------
# 4. Cross-tenant admin isolation, resume validation, FX constant
# ---------------------------------------------------------------------------

def test_cross_tenant_admin_rejected_and_same_org_admin_allowed(monkeypatch):
    import core.security as sec
    import app.interview.routes as iv_routes
    import app.aptitude.routes as apt_routes

    db = _FakeDB()
    db.users.insert_one({"id": "adm-b", "email": "b@orgb.com", "role": "org_admin", "org_id": "org-b", "status": "active"})
    db.users.insert_one({"id": "adm-a", "email": "a@orga.com", "role": "org_admin", "org_id": "org-a", "status": "active"})
    db.users.insert_one({"id": "sup-1", "email": "sup@progeni.live", "role": "super_admin", "status": "active"})
    db.interview_sessions.insert_one({
        "id": "sess-org-a",
        "session_id": "sess-org-a",
        "candidate_id": "cand-a",
        "org_id": "org-a",
        "status": "completed",
    })
    db.aptitude_sessions.insert_one({"sessionId": "apt-1", "candidateId": "cand-a"})

    monkeypatch.setattr(sec, "get_mongo_db", lambda: db)
    monkeypatch.setattr(iv_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(apt_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(iv_routes, "resolve_user", lambda uid: db.users.find_one({"id": uid}))

    app = Flask(__name__)
    app.register_blueprint(iv_routes.interview_bp)
    client = app.test_client()

    tok_b = _mint_jwt("adm-b", "b@orgb.com", "admin")
    tok_a = _mint_jwt("adm-a", "a@orga.com", "org_admin")
    tok_sa = _mint_jwt("sup-1", "sup@progeni.live", "super_admin")

    assert client.get("/api/v1/interview-sessions/sess-org-a", headers={"Authorization": f"Bearer {tok_b}"}).status_code == 403
    assert client.get("/api/v1/interview-sessions/sess-org-a", headers={"Authorization": f"Bearer {tok_a}"}).status_code == 200
    assert client.get("/api/v1/interview-sessions/sess-org-a", headers={"Authorization": f"Bearer {tok_sa}"}).status_code == 200


def test_resume_parse_rejects_bad_magic_bytes_and_rate_limits(monkeypatch):
    import routes.candidate.resume_skills as rs

    calls = {"n": 0}

    def _limited(key: str, limit: int, window: int) -> bool:
        calls["n"] += 1
        return calls["n"] <= 1

    monkeypatch.setattr(rs, "_rate_allow", _limited)

    app = Flask(__name__)
    app.register_blueprint(rs.candidate_bp)
    client = app.test_client()

    bad_res = client.post(
        "/api/candidate/resume-parse",
        data={"file": (io.BytesIO(b"MZ_NOT_A_PDF_EXECUTABLE"), "evil.pdf")},
        content_type="multipart/form-data",
    )
    assert bad_res.status_code == 400

    rate_res = client.post(
        "/api/candidate/resume-parse",
        data={"file": (io.BytesIO(b"%PDF-1.7\n"), "ok.pdf")},
        content_type="multipart/form-data",
    )
    assert rate_res.status_code == 429


def test_shadow_metering_usd_to_inr_aligned():
    from core.shadow_metering import USD_TO_INR

    assert USD_TO_INR == Decimal("92.50")
