"""Append-only agent event log with checkpoint + resume-token support.

Durable path uses two Mongo collections so ``interview_sessions`` (already a
large document) is never bloated by realtime events:

    interview_agent_events   { session_id, seq, type, ts, turn_id, payload }
    interview_agent_sessions { session_id, state, turn_index, last_client_seq,
                               last_ack_seq, last_event_seq, resume_token_hash,
                               updated_at, resume_expires_at }

When no database is available (local dev / unit tests) the same API runs on a
process-local store, so the agent skeleton is testable without Mongo.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import defaultdict
from typing import Any

EVENTS_COLLECTION = "interview_agent_events"
SESSIONS_COLLECTION = "interview_agent_sessions"


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class EventLog:
    def __init__(self, db=None, *, clock=time.time) -> None:
        self._db = db
        self._clock = clock
        self._lock = threading.Lock()
        self._mem_events: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._mem_sessions: dict[str, dict[str, Any]] = {}

    @property
    def durable(self) -> bool:
        return self._db is not None

    # ------------------------------------------------------------------ #
    # Events
    # ------------------------------------------------------------------ #
    def append(
        self,
        session_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        turn_id: int | None = None,
    ) -> int:
        """Append one event; returns its per-session monotonic seq."""
        now = self._clock()
        with self._lock:
            if self._db is not None:
                from pymongo import ReturnDocument

                doc = self._db[SESSIONS_COLLECTION].find_one_and_update(
                    {"session_id": session_id},
                    {"$inc": {"last_event_seq": 1}},
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                )
                seq = int((doc or {}).get("last_event_seq") or 1)
                self._db[EVENTS_COLLECTION].insert_one({
                    "session_id": session_id,
                    "seq": seq,
                    "type": event_type,
                    "turn_id": turn_id,
                    "payload": payload or {},
                    "ts": now,
                })
                return seq
            session = self._mem_sessions.setdefault(session_id, {"last_event_seq": 0})
            session["last_event_seq"] = int(session.get("last_event_seq") or 0) + 1
            seq = session["last_event_seq"]
            self._mem_events[session_id].append({
                "session_id": session_id,
                "seq": seq,
                "type": event_type,
                "turn_id": turn_id,
                "payload": payload or {},
                "ts": now,
            })
            return seq

    def list_after(self, session_id: str, seq: int, limit: int = 500) -> list[dict[str, Any]]:
        if self._db is not None:
            cursor = (
                self._db[EVENTS_COLLECTION]
                .find({"session_id": session_id, "seq": {"$gt": int(seq)}})
                .sort("seq", 1)
                .limit(limit)
            )
            return list(cursor)
        return [e for e in self._mem_events.get(session_id, []) if e["seq"] > int(seq)][:limit]

    # ------------------------------------------------------------------ #
    # Checkpoint
    # ------------------------------------------------------------------ #
    def checkpoint(
        self,
        session_id: str,
        *,
        state: str | None = None,
        turn_index: int | None = None,
        last_client_seq: int | None = None,
        last_ack_seq: int | None = None,
        memory: dict | None = None,
    ) -> dict[str, Any]:
        fields: dict[str, Any] = {"updated_at": self._clock()}
        if state is not None:
            fields["state"] = state
        if turn_index is not None:
            fields["turn_index"] = int(turn_index)
        if last_client_seq is not None:
            fields["last_client_seq"] = int(last_client_seq)
        if last_ack_seq is not None:
            fields["last_ack_seq"] = int(last_ack_seq)
        if memory is not None:
            fields["memory"] = memory
        if self._db is not None:
            self._db[SESSIONS_COLLECTION].update_one(
                {"session_id": session_id}, {"$set": fields}, upsert=True
            )
            return self._db[SESSIONS_COLLECTION].find_one({"session_id": session_id}) or fields
        session = self._mem_sessions.setdefault(session_id, {"last_event_seq": 0})
        session.update(fields)
        return dict(session)

    def get_checkpoint(self, session_id: str) -> dict[str, Any]:
        if self._db is not None:
            return self._db[SESSIONS_COLLECTION].find_one({"session_id": session_id}) or {}
        return dict(self._mem_sessions.get(session_id, {}))

    # ------------------------------------------------------------------ #
    # Resume tokens (opaque, stored hashed, single-use rotation)
    # ------------------------------------------------------------------ #
    def issue_resume_token(self, session_id: str, ttl_seconds: int = 3600) -> str:
        token = secrets.token_urlsafe(24)
        expires = self._clock() + ttl_seconds
        fields = {"resume_token_hash": _hash_token(token), "resume_expires_at": expires}
        if self._db is not None:
            self._db[SESSIONS_COLLECTION].update_one(
                {"session_id": session_id}, {"$set": fields}, upsert=True
            )
        else:
            self._mem_sessions.setdefault(session_id, {"last_event_seq": 0}).update(fields)
        return token

    def verify_resume_token(self, session_id: str, token: str) -> bool:
        if not token:
            return False
        stored = self.get_checkpoint(session_id)
        if not stored.get("resume_token_hash"):
            return False
        if float(stored.get("resume_expires_at") or 0) <= self._clock():
            return False
        return secrets.compare_digest(str(stored["resume_token_hash"]), _hash_token(token))

    def rotate_resume_token(self, session_id: str, token: str, ttl_seconds: int = 3600) -> str | None:
        """Consume ``token`` and return a fresh one, or None if invalid."""
        if not self.verify_resume_token(session_id, token):
            return None
        return self.issue_resume_token(session_id, ttl_seconds)

    # ------------------------------------------------------------------ #
    # Session lease (one pod drives one session)
    # ------------------------------------------------------------------ #
    def acquire_lease(self, session_id: str, owner_id: str, ttl_seconds: int = 60) -> bool:
        """Atomically claim the session lease; False when another pod holds it."""
        now = self._clock()
        expires = now + max(5, int(ttl_seconds))
        if self._db is not None:
            from pymongo import ReturnDocument

            self._db[SESSIONS_COLLECTION].update_one(
                {"session_id": session_id},
                {"$setOnInsert": {"last_event_seq": 0}},
                upsert=True,
            )
            claimed = self._db[SESSIONS_COLLECTION].find_one_and_update(
                {
                    "session_id": session_id,
                    "$or": [
                        {"lease_expires_at": {"$lte": now}},
                        {"lease_expires_at": {"$exists": False}},
                        {"lease_owner": owner_id},
                    ],
                },
                {"$set": {"lease_owner": owner_id, "lease_expires_at": expires}},
                return_document=ReturnDocument.AFTER,
            )
            return claimed is not None
        session = self._mem_sessions.setdefault(session_id, {"last_event_seq": 0})
        owner = session.get("lease_owner")
        if owner and owner != owner_id and float(session.get("lease_expires_at") or 0) > now:
            return False
        session.update({"lease_owner": owner_id, "lease_expires_at": expires})
        return True

    def renew_lease(self, session_id: str, owner_id: str, ttl_seconds: int = 60) -> bool:
        now = self._clock()
        if self._db is not None:
            result = self._db[SESSIONS_COLLECTION].update_one(
                {"session_id": session_id, "lease_owner": owner_id},
                {"$set": {"lease_expires_at": now + max(5, int(ttl_seconds))}},
            )
            return bool(getattr(result, "matched_count", 0))
        session = self._mem_sessions.get(session_id) or {}
        if session.get("lease_owner") != owner_id:
            return False
        session["lease_expires_at"] = now + max(5, int(ttl_seconds))
        return True

    def release_lease(self, session_id: str, owner_id: str) -> None:
        if self._db is not None:
            self._db[SESSIONS_COLLECTION].update_one(
                {"session_id": session_id, "lease_owner": owner_id},
                {"$unset": {"lease_owner": "", "lease_expires_at": ""}},
            )
            return
        session = self._mem_sessions.get(session_id)
        if session and session.get("lease_owner") == owner_id:
            session.pop("lease_owner", None)
            session.pop("lease_expires_at", None)
