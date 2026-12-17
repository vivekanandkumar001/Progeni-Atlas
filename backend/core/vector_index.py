"""
Qdrant-backed resume vector index with graceful MongoDB fallback.

Industry-standard split of responsibilities:
  * MongoDB ``resume_vectors`` stays the durable source of truth — privacy
    deletion, retention and audit keep working against it.
  * Qdrant holds the ANN index used for search: O(log N) nearest-neighbour
    instead of a full collection scan + python cosine.

Every public function is best-effort and never raises. When Qdrant is not
configured / unreachable the caller keeps using the previous brute-force path.
After a failure the index is skipped for a short cooldown so a dead cluster
cannot add seconds of latency to every search.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any

logger = logging.getLogger("progeni_atlas.vector_index")

QDRANT_URL = os.environ.get("QDRANT_URL")
QDRANT_API_KEY = os.environ.get("QDRANT_API_KEY")
QDRANT_HOST = os.environ.get("QDRANT_HOST", "localhost")
QDRANT_PORT = int(os.environ.get("QDRANT_PORT", "6333"))
COLLECTION_RESUMES = os.environ.get("QDRANT_COLLECTION_RESUMES", "candidate_resumes")
VECTOR_SIZE = int(os.environ.get("VECTOR_SIZE", "1536"))

_FAIL_COOLDOWN_SEC = 60.0
_lock = threading.Lock()
_client = None
_state: dict[str, Any] = {"fail_until": 0.0, "collection_ready": False}


def _mark_failure(exc: Exception | None = None) -> None:
    _state["fail_until"] = time.monotonic() + _FAIL_COOLDOWN_SEC
    if exc is not None:
        logger.warning("[VectorIndex] Qdrant unavailable, using Mongo fallback: %s", exc)


def _cooling_down() -> bool:
    return time.monotonic() < float(_state.get("fail_until") or 0.0)


def _get_client():
    """Lazy singleton Qdrant client (import stays lazy so boot pays nothing)."""
    global _client
    if _client is not None:
        return _client
    with _lock:
        if _client is not None:
            return _client
        try:
            from qdrant_client import QdrantClient

            if QDRANT_URL:
                _client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY, timeout=5)
            else:
                _client = QdrantClient(
                    host=QDRANT_HOST, port=QDRANT_PORT, api_key=QDRANT_API_KEY, timeout=5
                )
        except Exception as exc:  # pragma: no cover - import/config failure
            _mark_failure(exc)
            _client = None
    return _client


def _ensure_collection(client) -> bool:
    if _state.get("collection_ready"):
        return True
    with _lock:
        if _state.get("collection_ready"):
            return True
        try:
            from qdrant_client.http import models as qmodels

            if not client.collection_exists(COLLECTION_RESUMES):
                client.create_collection(
                    collection_name=COLLECTION_RESUMES,
                    vectors_config=qmodels.VectorParams(
                        size=VECTOR_SIZE, distance=qmodels.Distance.COSINE
                    ),
                )
            for field, schema in (
                ("candidate_id", qmodels.PayloadSchemaType.KEYWORD),
                ("org_id", qmodels.PayloadSchemaType.KEYWORD),
                ("is_active", qmodels.PayloadSchemaType.BOOL),
            ):
                try:
                    client.create_payload_index(
                        collection_name=COLLECTION_RESUMES,
                        field_name=field,
                        field_schema=schema,
                    )
                except Exception:
                    pass  # index already exists / older server
            _state["collection_ready"] = True
            return True
        except Exception as exc:
            _mark_failure(exc)
            return False


def _point_id(candidate_id: str, resume_id: str) -> str:
    """Stable Qdrant point id (Qdrant accepts UUIDs or integers only)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"progeni-resume:{candidate_id}:{resume_id}"))


def available() -> bool:
    """True when Qdrant is configured, reachable and not in failure cooldown."""
    if _cooling_down():
        return False
    client = _get_client()
    if client is None:
        return False
    try:
        client.get_collections()
        return True
    except Exception as exc:
        _mark_failure(exc)
        return False


def upsert_resume(
    *,
    candidate_id: str,
    resume_id: str,
    vector: list[float],
    skills: list[str] | None = None,
    file_name: str | None = None,
    candidate_email: str | None = None,
    updated_at: str | None = None,
    org_id: str | None = None,
) -> bool:
    """Index one resume vector. Returns False (never raises) on any failure."""
    if not candidate_id or not resume_id or not vector:
        return False
    if _cooling_down():
        return False
    client = _get_client()
    if client is None or not _ensure_collection(client):
        return False
    try:
        from qdrant_client.http import models as qmodels

        client.upsert(
            collection_name=COLLECTION_RESUMES,
            points=[
                qmodels.PointStruct(
                    id=_point_id(candidate_id, resume_id),
                    vector=list(vector),
                    payload={
                        "candidate_id": candidate_id,
                        "resume_id": resume_id,
                        "org_id": str(org_id or "") or None,
                        "skills": list(skills or [])[:40],
                        "file_name": file_name,
                        "candidate_email": candidate_email,
                        "updatedAt": updated_at,
                        "is_active": True,
                    },
                )
            ],
            wait=False,
        )
        # Supersede older resumes of the same candidate in the index.
        try:
            client.set_payload(
                collection_name=COLLECTION_RESUMES,
                payload={"is_active": False},
                points=qmodels.Filter(
                    must=[
                        qmodels.FieldCondition(
                            key="candidate_id", match=qmodels.MatchValue(value=candidate_id)
                        )
                    ],
                    must_not=[
                        qmodels.FieldCondition(
                            key="resume_id", match=qmodels.MatchValue(value=resume_id)
                        )
                    ],
                ),
            )
        except Exception:
            pass
        return True
    except Exception as exc:
        _mark_failure(exc)
        return False


def delete_resume_vectors(candidate_id: str) -> bool:
    """Remove every indexed vector for one candidate (privacy deletion)."""
    if not candidate_id or _cooling_down():
        return False
    client = _get_client()
    if client is None or not _ensure_collection(client):
        return False
    try:
        from qdrant_client.http import models as qmodels

        client.delete(
            collection_name=COLLECTION_RESUMES,
            points_selector=qmodels.FilterSelector(
                filter=qmodels.Filter(
                    must=[
                        qmodels.FieldCondition(
                            key="candidate_id", match=qmodels.MatchValue(value=candidate_id)
                        )
                    ]
                )
            ),
        )
        return True
    except Exception as exc:
        _mark_failure(exc)
        return False


def search_resume_vectors(
    vector: list[float], *, limit: int = 10, org_id: str | None = None
) -> list[dict]:
    """ANN search returning hydrated payload hits; [] when Qdrant is unusable.

    Tenant-scoped by design: without an ``org_id`` this returns [] rather than
    searching every organization's resumes.
    """
    org = str(org_id or "").strip()
    if not org or not vector or _cooling_down():
        return []
    client = _get_client()
    if client is None or not _ensure_collection(client):
        return []
    try:
        from qdrant_client.http import models as qmodels

        flt = qmodels.Filter(
            must=[
                qmodels.FieldCondition(key="is_active", match=qmodels.MatchValue(value=True)),
                qmodels.FieldCondition(key="org_id", match=qmodels.MatchValue(value=org)),
            ]
        )
        if hasattr(client, "query_points"):
            result = client.query_points(
                collection_name=COLLECTION_RESUMES,
                query=list(vector),
                query_filter=flt,
                limit=max(1, int(limit)),
                with_payload=True,
            )
            points = list(getattr(result, "points", result) or [])
        else:  # pragma: no cover - older qdrant-client
            points = client.search(
                collection_name=COLLECTION_RESUMES,
                query_vector=list(vector),
                query_filter=flt,
                limit=max(1, int(limit)),
                with_payload=True,
            )
        hits = []
        for point in points:
            payload = dict(getattr(point, "payload", None) or {})
            payload["score"] = float(getattr(point, "score", 0.0) or 0.0)
            hits.append(payload)
        return hits
    except Exception as exc:
        _mark_failure(exc)
        return []
