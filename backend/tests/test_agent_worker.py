"""Phase 5 - async scorecard worker (idempotent enqueue, retry, dead-letter)."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_worker  # noqa: E402


class FakeJobsCollection:
    def __init__(self):
        self.docs = []

    def update_one(self, query, update, upsert=False):
        if "idempotency_key" in query:
            key = query["idempotency_key"]
            if any(doc.get("idempotency_key") == key for doc in self.docs):
                return
            doc = copy.deepcopy(update.get("$setOnInsert") or {})
            doc["_id"] = len(self.docs) + 1
            self.docs.append(doc)
            return
        for doc in self.docs:
            if doc["_id"] == query["_id"]:
                doc.update(update.get("$set") or {})

    def find_one_and_update(self, query, update, sort=None, return_document=None):
        pending = [doc for doc in self.docs if doc.get("status") == query.get("status")]
        if not pending:
            return None
        pending.sort(key=lambda doc: doc.get("created_at") or "")
        job = pending[0]
        job.update({"status": "running", "attempts": job.get("attempts", 0) + 1})
        return copy.deepcopy(job)


class FakeDB:
    def __init__(self):
        self.scorecard_jobs = FakeJobsCollection()

    def __getitem__(self, name):
        assert name == "scorecard_jobs"
        return self.scorecard_jobs


def test_enqueue_is_idempotent_per_session():
    db = FakeDB()
    key1 = agent_worker.enqueue_scorecard_job(db, "s1")
    key2 = agent_worker.enqueue_scorecard_job(db, "s1")
    assert key1 == key2 == "scorecard:s1"
    assert len(db.scorecard_jobs.docs) == 1
    assert db.scorecard_jobs.docs[0]["status"] == "pending"


def test_run_once_completes_and_retries_then_dead_letters():
    db = FakeDB()
    agent_worker.enqueue_scorecard_job(db, "s1")

    calls = []
    result = agent_worker.run_once(db, lambda sid: calls.append(sid))
    assert result == {"session_id": "s1", "status": "done", "attempts": 1}
    assert calls == ["s1"]
    assert agent_worker.run_once(db, lambda sid: calls.append(sid)) is None  # empty queue

    agent_worker.enqueue_scorecard_job(db, "s2")
    results = []
    for _ in range(3):
        results.append(agent_worker.run_once(db, lambda sid: (_ for _ in ()).throw(RuntimeError("llm down"))))
    assert [item["status"] for item in results] == ["pending", "pending", "dead"]
    assert db.scorecard_jobs.docs[1]["error"] == "llm down"
