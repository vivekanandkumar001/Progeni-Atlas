"""Focused tests for the privileged security subsystems.

Pure-logic coverage without network or the production database:
* TOTP / recovery-code helpers (MFA)
* permission registry, request mapping and role/user override resolution (RBAC)
* approval request fingerprinting (maker-checker)
* the support-reason decorator inside a real Flask request context
"""
import time

import pytest

from flask import Flask, g, jsonify

from agent_runtime.auth import AudioTokenError, InMemoryReplayStore, mint_audio_token, verify_audio_token
from core.approvals import request_fingerprint
from core.mfa import (
    generate_recovery_codes,
    generate_totp_secret,
    hash_recovery_code,
    totp_code,
    verify_totp,
)
from core.permissions import (
    ALL_PERMISSIONS,
    effective_permissions,
    has_permission,
    invalidate_role_cache,
    permission_for_request,
)
from core.security import require_support_reason


class _FakeCollection:
    def __init__(self, doc=None):
        self.doc = doc

    def find_one(self, *_args, **_kwargs):
        return self.doc


class _FakeDB:
    def __init__(self, override_doc=None):
        self.user_permission_overrides = _FakeCollection(override_doc)
        self.role_permissions = _FakeCollection(None)


# ---------------------------------------------------------------- MFA

def test_totp_roundtrip_and_window():
    secret = generate_totp_secret()
    code = totp_code(secret)
    assert verify_totp(secret, code) is True
    assert verify_totp(secret, "000000") is False
    assert verify_totp(secret, "") is False
    # The previous step is accepted for clock drift.
    assert verify_totp(secret, totp_code(secret, at=time.time() - 30)) is True
    # Two steps away is not.
    assert verify_totp(secret, totp_code(secret, at=time.time() - 90)) is False


def test_recovery_codes_are_unique_and_hash_normalized():
    codes = generate_recovery_codes()
    assert len(codes) == len(set(codes)) == 8
    assert hash_recovery_code(codes[0]) == hash_recovery_code(codes[0].upper().replace("-", ""))
    assert hash_recovery_code(codes[0]) != hash_recovery_code(codes[1])


# ---------------------------------------------------------------- RBAC

def test_permission_registry_and_request_mapping():
    assert "platform.billing.manage" in ALL_PERMISSIONS
    assert permission_for_request("/api/super-admin/billing/accounts/x/refund", "POST") == "platform.billing.manage"
    assert permission_for_request("/api/super-admin/billing/ledger", "GET") == "platform.billing.view"
    assert permission_for_request("/api/super-admin/users/1/role", "PATCH") == "operations.users.role"
    assert permission_for_request("/api/super-admin/audit-logs/verify-chain", "GET") == "governance.audit.view"
    assert permission_for_request("/api/not-super-admin", "GET") is None


def test_role_defaults_super_admin_all_admin_none():
    invalidate_role_cache()
    db = _FakeDB()
    assert effective_permissions(db, {"role": "super_admin", "id": "u1"}) == ALL_PERMISSIONS
    assert effective_permissions(db, {"role": "admin", "id": "u2"}) == frozenset()


def test_user_overrides_grant_and_deny():
    invalidate_role_cache()
    db = _FakeDB({"user_id": "u1", "grants": ["platform.billing.manage"], "denies": ["platform.ai_config.manage"]})
    user = {"role": "super_admin", "id": "u1"}
    assert has_permission(db, user, "platform.billing.manage") is True
    # A deny wins over the super_admin wildcard.
    assert has_permission(db, user, "platform.ai_config.manage") is False
    invalidate_role_cache()


# ---------------------------------------------------------------- Approvals

def test_approval_fingerprint_is_deterministic_and_tamper_evident():
    first = request_fingerprint("POST", "/x", "", {"amount": 5, "b": 2})
    assert first == request_fingerprint("POST", "/x", "", {"b": 2, "amount": 5})
    assert first != request_fingerprint("POST", "/x", "", {"amount": 6})
    assert first != request_fingerprint("POST", "/x", "q=1", {"amount": 5})
    assert first != request_fingerprint("PATCH", "/x", "", {"amount": 5})


# ---------------------------------------------------------------- Support reason

def _support_app():
    app = Flask(__name__)

    @app.route("/guarded", methods=["POST"])
    @require_support_reason
    def guarded():
        return jsonify({"success": True, "reason": g.support_reason})

    return app


def test_support_reason_required_and_recorded():
    client = _support_app().test_client()
    assert client.post("/guarded").status_code == 400
    assert client.post("/guarded", headers={"X-Support-Reason": "too short"}).status_code == 400
    ok = client.post("/guarded", headers={"X-Support-Reason": "investigating a production incident"})
    assert ok.status_code == 200
    assert ok.get_json()["reason"] == "investigating a production incident"


# ---------------------------------------------------------------- Agent audio token

def test_audio_token_roundtrip_and_session_binding():
    token, exp = mint_audio_token("secret", session_id="s1", subject="u1", ttl_seconds=60, now=1000)
    claims = verify_audio_token("secret", token, session_id="s1", now=1000)
    assert claims["sid"] == "s1"
    assert claims["sub"] == "u1"
    assert claims["exp"] == exp
    with pytest.raises(AudioTokenError) as wrong_session:
        verify_audio_token("secret", token, session_id="s2", now=1000)
    assert wrong_session.value.code == "WRONG_SESSION"


def test_audio_token_rejects_tampering_and_expiry():
    token, _exp = mint_audio_token("secret", session_id="s1", subject="u1", ttl_seconds=60, now=1000)
    with pytest.raises(AudioTokenError) as bad_sig:
        verify_audio_token("other-secret", token, session_id="s1", now=1000)
    assert bad_sig.value.code == "BAD_SIGNATURE"
    with pytest.raises(AudioTokenError) as expired:
        verify_audio_token("secret", token, session_id="s1", now=2000)
    assert expired.value.code == "EXPIRED"


def test_replay_store_is_single_use():
    store = InMemoryReplayStore()
    assert store.consume("jti-1", 9_999_999_999) is True
    assert store.consume("jti-1", 9_999_999_999) is False
