"""Route tests for POST /api/auth/team-invite/accept.

Offline: in-memory Mongo stub + Flask test client. Covers the contract used by
users/src/app/team-invite/page.tsx:
  * brand-new invitee creates an account and joins the workspace
  * the emailed token is single-use
  * an existing account must confirm its current password
  * expired invites are rejected
  * a platform super_admin is never demoted by accepting an invite
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("TESTING", "1")

from routes import auth_routes  # noqa: E402
from core.security import hash_password  # noqa: E402


def _match(doc: dict, query: dict | None) -> bool:
    for key, cond in (query or {}).items():
        if key == "$or":
            if not any(_match(doc, sub) for sub in cond):
                return False
            continue
        if doc.get(key) != cond:
            return False
    return True


class _Coll:
    def __init__(self):
        self.docs: list[dict] = []
        self._seq = 0

    def find_one(self, query, *args, **kwargs):
        return next((d for d in self.docs if _match(d, query)), None)

    def insert_one(self, doc):
        self._seq += 1
        doc.setdefault("_id", f"oid-{self._seq}")
        self.docs.append(dict(doc))
        return SimpleNamespace(inserted_id=doc["_id"])

    def update_one(self, query, update, upsert=False):
        for d in self.docs:
            if _match(d, query):
                d.update(update.get("$set", {}))
                return SimpleNamespace(modified_count=1)
        return SimpleNamespace(modified_count=0)

    def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not _match(d, query)]
        return SimpleNamespace(deleted_count=before - len(self.docs))


class _DB:
    def __init__(self):
        self.users = _Coll()
        self.organization_invites = _Coll()
        self.refresh_tokens = _Coll()


@pytest.fixture()
def db(monkeypatch):
    fake = _DB()
    monkeypatch.setattr(auth_routes, "get_mongo_db", lambda: fake)
    monkeypatch.setattr(auth_routes, "_rate_allow", lambda *a, **k: True)
    return fake


@pytest.fixture()
def client():
    app = Flask(__name__)
    app.register_blueprint(auth_routes.auth_bp)
    return app.test_client()


def _invite(db, *, email="invitee@example.com", role="recruiter", token="tok-1", expired=False, org_id="org-1"):
    db.organization_invites.insert_one({
        "_id": f"inv-{token}",
        "token": token,
        "email": email,
        "role": role,
        "org_id": org_id,
        "status": "pending",
        "expires_at": datetime.now(timezone.utc) + timedelta(days=-1 if expired else 7),
        "created_at": datetime.now(timezone.utc),
    })


def test_new_invitee_creates_account_and_joins_org(client, db):
    _invite(db)
    res = client.post("/api/auth/team-invite/accept", json={
        "token": "tok-1", "fullName": "New Person", "password": "StrongPass1",
    })
    assert res.status_code == 200, res.get_json()
    user = db.users.find_one({"email": "invitee@example.com"})
    assert user["org_id"] == "org-1"
    assert user["role"] == "recruiter"
    assert user["is_email_verified"] is True
    assert db.organization_invites.find_one({"token": "tok-1"})["status"] == "accepted"


def test_invite_token_is_single_use(client, db):
    _invite(db)
    body = {"token": "tok-1", "fullName": "New Person", "password": "StrongPass1"}
    assert client.post("/api/auth/team-invite/accept", json=body).status_code == 200
    second = client.post("/api/auth/team-invite/accept", json=body)
    assert second.status_code == 404


def test_existing_account_requires_current_password(client, db):
    db.users.insert_one({
        "id": "u-1", "email": "invitee@example.com", "role": "candidate",
        "password_hash": hash_password("CurrentPass1"),
    })
    _invite(db)

    no_pwd = client.post("/api/auth/team-invite/accept", json={"token": "tok-1"})
    assert no_pwd.status_code == 401
    assert no_pwd.get_json()["accountExists"] is True

    wrong = client.post("/api/auth/team-invite/accept", json={
        "token": "tok-1", "currentPassword": "WrongPass1",
    })
    assert wrong.status_code == 401

    ok = client.post("/api/auth/team-invite/accept", json={
        "token": "tok-1", "currentPassword": "CurrentPass1",
    })
    assert ok.status_code == 200
    user = db.users.find_one({"email": "invitee@example.com"})
    assert user["org_id"] == "org-1"
    assert user["role"] == "recruiter"


def test_expired_invite_rejected(client, db):
    _invite(db, expired=True)
    res = client.post("/api/auth/team-invite/accept", json={
        "token": "tok-1", "fullName": "New Person", "password": "StrongPass1",
    })
    assert res.status_code == 410


def test_super_admin_is_never_demoted(client, db):
    db.users.insert_one({
        "id": "sa-1", "email": "invitee@example.com", "role": "super_admin",
        "password_hash": hash_password("CurrentPass1"),
    })
    _invite(db, role="hr")
    res = client.post("/api/auth/team-invite/accept", json={
        "token": "tok-1", "currentPassword": "CurrentPass1",
    })
    assert res.status_code == 200
    user = db.users.find_one({"email": "invitee@example.com"})
    assert user["role"] == "super_admin"
    assert user["org_id"] == "org-1"
