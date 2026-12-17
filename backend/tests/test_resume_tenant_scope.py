"""Resume search is tenant-scoped: org A can never see org B's candidates."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

from core import semantic_search, vector_index

BACKEND = Path(__file__).resolve().parents[1]


class _Cursor(list):
    def limit(self, n):
        return self

    def sort(self, *a, **k):
        return self


class _Users:
    def __init__(self, docs):
        self.docs = list(docs)

    def find(self, *a, **k):
        return _Cursor(self.docs)

    def find_one(self, *a, **k):
        return self.docs[0] if self.docs else None


class _Collection:
    def __init__(self, docs=None, one=None):
        self.docs = list(docs or [])
        self.one = one
        self.queries = []
        self.updates = []

    def find(self, query=None, projection=None, *a, **k):
        self.queries.append(query or {})
        return _Cursor(self.docs)

    def find_one(self, *a, **k):
        return self.one

    def update_one(self, q, u, **k):
        self.updates.append((q, u))
        return SimpleNamespace(modified_count=1, matched_count=1)

    def update_many(self, *a, **k):
        return SimpleNamespace(modified_count=0)


class _DB:
    def __init__(self, **collections):
        self._collections = collections

    def __getitem__(self, name):
        return self._collections[name]

    def __getattr__(self, name):
        if name in self._collections:
            return self._collections[name]
        raise AttributeError(name)


def test_search_without_org_scope_returns_nothing(monkeypatch):
    db = _DB(users=_Users([]), resume_vectors=_Collection(), candidate_resumes=_Collection())
    monkeypatch.setattr(semantic_search, "get_mongo_db", lambda: db)
    assert semantic_search.semantic_resume_search("python") == []
    assert vector_index.search_resume_vectors([0.1, 0.2]) == []


def test_ann_hits_from_other_org_are_dropped(monkeypatch):
    calls = {}

    def fake_ann(vector, *, limit=10, org_id=None):
        calls["org_id"] = org_id
        return [
            {"candidate_id": "a", "org_id": "org-a", "skills": [], "score": 0.9},
            {"candidate_id": "b", "org_id": "org-b", "skills": [], "score": 0.95},
        ]

    db = _DB(users=_Users([]), resume_vectors=_Collection(), candidate_resumes=_Collection())
    monkeypatch.setattr(semantic_search, "get_mongo_db", lambda: db)
    monkeypatch.setattr(semantic_search, "embed_texts", lambda texts, **k: [[0.1, 0.2]])
    monkeypatch.setattr(semantic_search.vector_index, "search_resume_vectors", fake_ann)

    results = semantic_search.semantic_resume_search("python", org_id="org-a")

    assert calls["org_id"] == "org-a"
    assert [r["candidate_id"] for r in results] == ["a"]


def test_mongo_fallback_query_is_org_scoped(monkeypatch):
    resume_vectors = _Collection([
        {"candidate_id": "a", "org_id": "org-a", "vector": [0.1, 0.2], "skills": []},
    ])
    db = _DB(users=_Users([]), resume_vectors=resume_vectors, candidate_resumes=_Collection())
    monkeypatch.setattr(semantic_search, "get_mongo_db", lambda: db)
    monkeypatch.setattr(semantic_search, "embed_texts", lambda texts, **k: [[0.1, 0.2]])
    monkeypatch.setattr(semantic_search.vector_index, "search_resume_vectors", lambda *a, **k: [])

    results = semantic_search.semantic_resume_search("python", org_id="org-a")

    assert resume_vectors.queries
    assert resume_vectors.queries[0]["org_id"] == "org-a"
    assert results and results[0]["candidate_id"] == "a"


def test_embed_resume_doc_stores_org(monkeypatch):
    resume_vectors = _Collection()
    db = _DB(resume_vectors=resume_vectors)
    captured = {}
    monkeypatch.setattr(semantic_search, "get_mongo_db", lambda: db)
    monkeypatch.setattr(semantic_search, "embed_texts", lambda texts, **k: [[0.1] * 3])
    monkeypatch.setattr(
        semantic_search.vector_index, "upsert_resume",
        lambda **kwargs: captured.update(kwargs) or True,
    )

    ok = semantic_search.embed_resume_doc({
        "id": "r1", "candidate_id": "c1", "candidate_email": "a@b.co",
        "parsed_text": "hello", "org_id": "org-a",
    })

    assert ok
    assert resume_vectors.updates[0][1]["$set"]["org_id"] == "org-a"
    assert captured["org_id"] == "org-a"


def test_vector_upsert_payload_contains_org(monkeypatch):
    class FakeClient:
        def __init__(self):
            self.points = []

        def upsert(self, **kwargs):
            self.points.extend(kwargs["points"])

        def set_payload(self, **kwargs):
            return None

    fake = FakeClient()
    monkeypatch.setattr(vector_index, "_get_client", lambda: fake)
    monkeypatch.setattr(vector_index, "_ensure_collection", lambda client: True)
    monkeypatch.setattr(vector_index, "_cooling_down", lambda: False)

    assert vector_index.upsert_resume(
        candidate_id="c1", resume_id="r1", vector=[0.1, 0.2], org_id="org-a"
    )
    assert fake.points[0].payload["org_id"] == "org-a"


def _load_backfill():
    path = BACKEND / "scripts" / "backfill_resume_org.py"
    spec = importlib.util.spec_from_file_location("backfill_resume_org", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_backfill_is_dry_run_by_default_then_applies(monkeypatch):
    users = _Users([{"id": "c1", "org_id": "org-a"}])
    candidate_resumes = _Collection([{"_id": "d1", "candidate_id": "c1"}])
    resume_vectors = _Collection([{"_id": "v1", "candidate_id": "c1", "resume_id": "r1", "vector": [0.1]}])
    db = _DB(users=users, candidate_resumes=candidate_resumes, resume_vectors=resume_vectors)
    module = _load_backfill()

    dry = module.plan_backfill(db, apply=False)
    assert dry["would_update"] == 2
    assert dry["updated"] == 0
    assert not candidate_resumes.updates and not resume_vectors.updates

    monkeypatch.setattr(module, "_sync_qdrant", lambda doc: True)
    applied = module.plan_backfill(db, apply=True)
    assert applied["updated"] == 2
    assert candidate_resumes.updates and resume_vectors.updates
