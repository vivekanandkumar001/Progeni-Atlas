"""Storage-layer hardening tests.

Covers the polyglot persistence split:
  * core.db.mongo_transaction  - Atlas transaction helper with safe fallbacks
  * core.vector_index          - Qdrant ANN index with Mongo fallback
  * core.simple_limiter        - Redis-first limiter with Mongo fallback

All tests use fakes; no live MongoDB / Qdrant / Redis is required.
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.db as core_db
from core import simple_limiter, vector_index
from core.db import TransactionCommitError, mongo_transaction


# ---------------------------------------------------------------------------
# mongo_transaction
# ---------------------------------------------------------------------------

class _FakeSession:
    def __init__(self, commit_raises=False):
        self.in_transaction = False
        self.committed = False
        self.aborted = False
        self.ended = False
        self.commit_raises = commit_raises

    def start_transaction(self):
        self.in_transaction = True

    def commit_transaction(self):
        if self.commit_raises:
            raise RuntimeError("commit boom")
        self.committed = True
        self.in_transaction = False

    def abort_transaction(self):
        self.aborted = True
        self.in_transaction = False

    def end_session(self):
        self.ended = True


class _FakeAdmin:
    def command(self, name, session=None):
        return {"ok": 1}


class _FakeClient:
    def __init__(self, session_factory=None):
        self.admin = _FakeAdmin()
        self.sessions = []
        self._factory = session_factory or _FakeSession

    def start_session(self):
        session = self._factory()
        self.sessions.append(session)
        return session


class _FakeDBWithClient:
    def __init__(self, client):
        self.client = client


def test_mongo_transaction_without_client_yields_none():
    with mongo_transaction(object()) as session:
        assert session is None


def test_mongo_transaction_commits_when_supported():
    core_db._TX_CAPABLE.clear()
    db = _FakeDBWithClient(_FakeClient())
    with mongo_transaction(db) as session:
        assert session is not None
    tx_session = db.client.sessions[-1]
    assert tx_session.committed and tx_session.ended


def test_mongo_transaction_body_error_aborts_and_reraises():
    core_db._TX_CAPABLE.clear()
    db = _FakeDBWithClient(_FakeClient())
    with pytest.raises(ValueError):
        with mongo_transaction(db):
            raise ValueError("boom")
    tx_session = db.client.sessions[-1]
    assert tx_session.aborted and tx_session.ended


def test_mongo_transaction_commit_error_is_distinct():
    core_db._TX_CAPABLE.clear()
    created = []

    def factory():
        session = _FakeSession(commit_raises=len(created) == 1)  # second = tx session
        created.append(session)
        return session

    db = _FakeDBWithClient(_FakeClient(factory))
    with pytest.raises(TransactionCommitError):
        with mongo_transaction(db):
            pass


# ---------------------------------------------------------------------------
# vector_index
# ---------------------------------------------------------------------------

class _FakePoint:
    def __init__(self, payload, score):
        self.payload = payload
        self.score = score


class _FakeQueryResult:
    def __init__(self, points):
        self.points = points


class _FakeQdrant:
    def __init__(self):
        self.points = {}
        self.payload_calls = []
        self.deleted = None

    def collection_exists(self, name):
        return True

    def create_payload_index(self, **kwargs):
        pass

    def upsert(self, collection_name, points, wait=False):
        for point in points:
            self.points[point.id] = point

    def set_payload(self, collection_name, payload, points):
        self.payload_calls.append((payload, points))

    def delete(self, collection_name, points_selector):
        self.deleted = points_selector

    def query_points(self, **kwargs):
        return _FakeQueryResult([
            _FakePoint(
                {"candidate_id": "c1", "resume_id": "r1", "org_id": "org-1",
                 "skills": ["python"], "file_name": "cv.pdf", "is_active": True},
                0.93,
            )
        ])


@pytest.fixture()
def fake_qdrant(monkeypatch):
    fake = _FakeQdrant()
    monkeypatch.setattr(vector_index, "_client", fake)
    monkeypatch.setattr(vector_index, "_state", {"fail_until": 0.0, "collection_ready": True})
    return fake


def test_vector_index_unavailable_degrades_quietly(monkeypatch):
    monkeypatch.setattr(vector_index, "_client", None)
    monkeypatch.setattr(vector_index, "_state", {"fail_until": 0.0, "collection_ready": False})
    assert vector_index.upsert_resume(candidate_id="c1", resume_id="r1", vector=[0.1]) is False
    assert vector_index.search_resume_vectors([0.1]) == []
    assert vector_index.delete_resume_vectors("c1") is False


def test_vector_index_point_id_is_stable():
    a = vector_index._point_id("c1", "r1")
    b = vector_index._point_id("c1", "r1")
    c = vector_index._point_id("c1", "r2")
    assert a == b and a != c
    uuid.UUID(a)  # must be a valid UUID for Qdrant


def test_vector_index_upsert_and_search(fake_qdrant):
    assert vector_index.upsert_resume(
        candidate_id="c1", resume_id="r1", vector=[0.1, 0.2],
        skills=["python"], file_name="cv.pdf", org_id="org-1",
    )
    point = fake_qdrant.points[vector_index._point_id("c1", "r1")]
    assert point.payload["candidate_id"] == "c1"
    assert point.payload["org_id"] == "org-1"
    assert point.payload["is_active"] is True
    # Older resumes of the same candidate are superseded.
    assert fake_qdrant.payload_calls[-1][0] == {"is_active": False}

    hits = vector_index.search_resume_vectors([0.1, 0.2], limit=5, org_id="org-1")
    assert hits[0]["candidate_id"] == "c1"
    assert hits[0]["score"] == pytest.approx(0.93)


def test_vector_index_search_is_tenant_scoped(fake_qdrant):
    # No org_id -> refuse to search across organizations.
    assert vector_index.search_resume_vectors([0.1, 0.2], limit=5) == []


def test_vector_index_delete_by_candidate(fake_qdrant):
    assert vector_index.delete_resume_vectors("c1")
    assert fake_qdrant.deleted is not None


# ---------------------------------------------------------------------------
# simple_limiter
# ---------------------------------------------------------------------------

class _FakeRedis:
    def __init__(self):
        self.counts = {}
        self.expires = {}

    def incr(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    def expire(self, key, ttl):
        self.expires[key] = ttl


class _FakeRateColl:
    def __init__(self):
        self.docs = {}

    def update_one(self, query, update, upsert=False):
        doc = self.docs.setdefault(query["_id"], {"count": 0})
        doc["count"] += update["$inc"]["count"]

    def find_one_and_update(self, query, update, upsert=False, return_document=None, projection=None):
        doc = self.docs.setdefault(query["_id"], {"count": 0})
        doc["count"] += update["$inc"]["count"]
        return dict(doc)

    def find_one(self, query, projection=None):
        return self.docs.get(query["_id"])

    def create_index(self, *args, **kwargs):
        pass


class _FakeRateDB:
    def __init__(self):
        self.rate_limits = _FakeRateColl()


def test_simple_limiter_uses_redis_when_configured(monkeypatch):
    fake_redis = _FakeRedis()
    monkeypatch.setattr(simple_limiter, "_redis_state", {"client": None, "fail_until": 0.0})
    monkeypatch.setattr(simple_limiter, "_redis_client", lambda: fake_redis)

    assert simple_limiter.allow("login:1.2.3.4", 2, 60, bucket=7)
    assert simple_limiter.allow("login:1.2.3.4", 2, 60, bucket=7)
    assert not simple_limiter.allow("login:1.2.3.4", 2, 60, bucket=7)
    key = "ratelimit:login:1.2.3.4:7"
    assert fake_redis.expires[key] == 120


def test_simple_limiter_falls_back_to_mongo(monkeypatch):
    monkeypatch.setattr(simple_limiter, "_redis_state", {"client": None, "fail_until": 0.0})
    monkeypatch.setattr(simple_limiter, "_redis_client", lambda: None)
    fake_db = _FakeRateDB()
    monkeypatch.setattr(core_db, "get_mongo_db", lambda: fake_db)

    assert simple_limiter.allow("login:9.9.9.9", 1, 60, bucket=3)
    assert not simple_limiter.allow("login:9.9.9.9", 1, 60, bucket=3)
