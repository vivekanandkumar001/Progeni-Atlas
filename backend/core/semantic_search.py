"""
Semantic resume search for recruiters.

Pipeline:
  resume upload ─▶ OpenAI-compatible embeddings (via OpenRouter, model from
                   settings.OPENROUTER_EMBEDDING_MODEL — same paid key already
                   used for LLM calls; no new provider, no new infra bill)
                ─▶ vectors stored in MongoDB collection `resume_vectors`
                   (durable source of truth: deletion / retention / audit)
                ─▶ ANN copy indexed in Qdrant (core.vector_index) for fast search
                ─▶ recruiter query ─▶ embed query ─▶ Qdrant ANN search
                   (falls back to Mongo cosine scan when Qdrant is unavailable)
                ─▶ joined candidate/resume details returned (no raw file URLs;
                   downloads stay behind the existing authenticated /uploads gate)

Design rules:
  * Zero new required dependencies (httpx + pymongo + qdrant-client already
    in requirements).
  * Every public function degrades gracefully: on any failure the endpoint
    falls back to keyword regex search and always returns something useful.
  * Embeddings cost real money — we embed once per resume *content hash*, and
    backfills are explicit (scripts/embed_resumes.py), never silently huge.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import httpx

from app.config import settings
from core import vector_index
from core.db import get_mongo_db

_EMBED_DIM_CACHE: dict[str, int] = {}
_HTTP_CLIENT: httpx.Client | None = None
_HTTP_CLIENT_LOCK = threading.Lock()

# Uploads must not pay the ~2 s embedding round-trip on the request path.
# A small bounded pool keeps the process safe under upload bursts; every
# failure is already swallowed by embed_resume_doc.
_EMBED_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="resume-embed")


def schedule_resume_embedding(doc: dict) -> bool:
    """Queue a resume embedding off the request path (best-effort, never raises).

    Serverless hosts can freeze background threads once the response is sent,
    so there we keep the inline behaviour; on long-running servers (VPS /
    gunicorn) the embedding finishes in the background.
    """
    try:
        if os.environ.get("VERCEL"):
            return embed_resume_doc(doc)
        _EMBED_EXECUTOR.submit(embed_resume_doc, dict(doc))
        return True
    except Exception:
        return False


def _get_http_client() -> httpx.Client:
    global _HTTP_CLIENT
    if _HTTP_CLIENT is not None:
        return _HTTP_CLIENT
    with _HTTP_CLIENT_LOCK:
        if _HTTP_CLIENT is None:
            _HTTP_CLIENT = httpx.Client(
                timeout=60.0,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return _HTTP_CLIENT


# --------------------------------------------------------------------- utils

def _embedding_model() -> str:
    return (getattr(settings, "OPENROUTER_EMBEDDING_MODEL", None) or getattr(settings, "EMBEDDING_MODEL", None) or "openai/text-embedding-3-small").strip()


def _base_url() -> str:
    return (settings.OPENROUTER_BASE_URL or "https://openrouter.ai/api/v1").rstrip("/")


def _hash_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", errors="ignore")).hexdigest()


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


# --------------------------------------------------------------- embeddings

def embed_texts(texts: list[str], *, timeout: float = 60.0) -> list[list[float]]:
    """Embed a batch of texts. Raises RuntimeError on provider failure."""
    key = (settings.OPENROUTER_API_KEY or "").strip()
    if not key or "your-" in key or key.endswith("here"):
        raise RuntimeError("OPENROUTER_API_KEY is not configured")

    clean = [(t or "").strip() for t in texts]
    if not any(clean):
        return [[0.0] for _ in clean]

    resp = _get_http_client().post(
        f"{_base_url()}/embeddings",
        json={"model": _embedding_model(), "input": clean},
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://atlas.progeni.live",
            "X-Title": "Progeni Atlas Resume Search",
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    items = data.get("data") or []
    if len(items) != len(clean):
        raise RuntimeError(f"embedding provider returned {len(items)} vectors for {len(clean)} inputs")
    return [list(map(float, item.get("embedding") or [])) for item in items]


# ------------------------------------------------------------------ upsert

def embed_resume_doc(doc: dict) -> bool:
    """Embed one candidate_resumes document. Returns True when (re)embedded.

    Skips the API call entirely when the resume text hash is unchanged.
    Never raises; safe to call inline in the upload path.
    """
    try:
        text = (doc.get("parsed_text") or "").strip()
        if not text:
            return False
        candidate_id = str(doc.get("candidate_id") or "").strip()
        if not candidate_id:
            return False
        org_id = str(doc.get("org_id") or "").strip()

        text = text[:15000]
        text_hash = _hash_text(text)
        resume_id = str(doc.get("id") or doc.get("_id") or "")

        db = get_mongo_db()
        if db is None:
            return False

        existing = db.resume_vectors.find_one(
            {"candidate_id": candidate_id, "resume_id": resume_id},
            {"hash": 1},
        )
        if existing and existing.get("hash") == text_hash:
            return False

        vec = embed_texts([text])[0]

        db.resume_vectors.update_one(
            {"candidate_id": candidate_id, "resume_id": resume_id},
            {
                "$set": {
                    "candidate_id": candidate_id,
                    "candidate_email": str(doc.get("candidate_email") or "").lower().strip(),
                    "org_id": org_id or None,
                    "resume_id": resume_id,
                    "hash": text_hash,
                    "skills": list(doc.get("extracted_skills") or [])[:40],
                    "file_name": doc.get("file_name"),
                    "vector": vec,
                    "dims": len(vec),
                    "model": _embedding_model(),
                    "is_active": True,
                    "updatedAt": datetime.now(timezone.utc).isoformat(),
                }
            },
            upsert=True,
        )
        # Supersede any older vector for this candidate's older resumes.
        db.resume_vectors.update_many(
            {"candidate_id": candidate_id, "resume_id": {"$ne": resume_id}},
            {"$set": {"is_active": False}},
        )
        # ANN index (best-effort; Mongo above stays the source of truth).
        vector_index.upsert_resume(
            candidate_id=candidate_id,
            resume_id=resume_id,
            vector=vec,
            skills=list(doc.get("extracted_skills") or [])[:40],
            file_name=doc.get("file_name"),
            candidate_email=str(doc.get("candidate_email") or "").lower().strip(),
            updated_at=datetime.now(timezone.utc).isoformat(),
            org_id=org_id or None,
        )
        return True
    except Exception as e:  # embedding must never break uploads
        print(f"[SemanticSearch] resume embed skipped: {e}")
        return False


def reindex_active_resumes(*, limit: int = 100) -> dict:
    """Backfill/reembed active resumes. Returns stats; never raises."""
    stats = {"scanned": 0, "embedded": 0, "skipped": 0, "failed": 0}
    try:
        db = get_mongo_db()
        if db is None:
            return stats
        docs = list(
            db.candidate_resumes.find(
                {"is_active": True, "parsed_text": {"$exists": True, "$ne": ""}},
                {"parsed_text": 1, "extracted_skills": 1, "candidate_id": 1, "candidate_email": 1, "id": 1, "file_name": 1},
            ).limit(max(1, min(500, int(limit or 100))))
        )
        stats["scanned"] = len(docs)
        for doc in docs:
            try:
                ok = embed_resume_doc(doc)
                if ok:
                    stats["embedded"] += 1
                else:
                    stats["skipped"] += 1
            except Exception:
                stats["failed"] += 1
        return stats
    except Exception as e:
        print(f"[SemanticSearch] reindex failed: {e}")
        return stats


# ------------------------------------------------------------------ search

def semantic_resume_search(
    query: str,
    *,
    limit: int = 10,
    skills: list[str] | None = None,
    org_id: str | None = None,
) -> list[dict]:
    """Rank active resumes against a free-text query for ONE organization.

    Returns [{candidate_id, name, skills, score, file_name, uploaded_at}].
    Falls back to keyword matching when embeddings are unavailable/failing.
    Fail-closed: without ``org_id`` nothing is searched or returned.
    """
    query = (query or "").strip()
    org = str(org_id or "").strip()
    if not query or not org:
        return []
    limit = max(1, min(50, int(limit or 10)))
    skills_norm = [str(s).strip().lower() for s in (skills or []) if str(s).strip()]

    db = get_mongo_db()
    if db is None:
        return []

    # ---- semantic path -----------------------------------------------------
    try:
        qvec = embed_texts([query[:4000]])[0]

        # ANN index first (Qdrant). Payloads carry the same fields _hydrate needs.
        try:
            hits = vector_index.search_resume_vectors(qvec, limit=max(limit * 4, 20), org_id=org)
            filtered = []
            for h in hits:
                # Defence in depth: never surface another tenant's hit even if
                # the ANN payload/filter is stale.
                if str(h.get("org_id") or "") != org:
                    continue
                have = {str(s).lower() for s in (h.get("skills") or [])}
                if skills_norm and not all(any(sk in hv for hv in have) for sk in skills_norm):
                    continue
                filtered.append(h)
            if filtered:
                top_hits = filtered[:limit]
                return _hydrate(
                    db, top_hits, [float(h.get("score") or 0.0) for h in top_hits]
                )
        except Exception as ann_err:
            print(f"[SemanticSearch] ANN path skipped: {ann_err}")

        # Fallback: brute-force over the Mongo source of truth (vectorized with numpy when available).
        docs = list(
            db.resume_vectors.find(
                {"is_active": True, "org_id": org},
                {"candidate_id": 1, "resume_id": 1, "skills": 1, "vector": 1, "file_name": 1, "candidate_email": 1, "updatedAt": 1},
            )
        )
        candidates_filtered = []
        for d in docs:
            vec = d.get("vector") or []
            if not vec:
                continue
            if skills_norm:
                have = {str(s).lower() for s in (d.get("skills") or [])}
                if not all(any(sk in h for h in have) for sk in skills_norm):
                    continue
            candidates_filtered.append(d)

        scored = []
        if candidates_filtered:
            try:
                import numpy as np

                q_arr = np.asarray(qvec, dtype=np.float32)
                q_norm = float(np.linalg.norm(q_arr))
                if q_norm > 0.0:
                    dim = len(qvec)
                    same_dim = [d for d in candidates_filtered if len(d["vector"]) == dim]
                    if same_dim:
                        mat = np.asarray([d["vector"] for d in same_dim], dtype=np.float32)
                        norms = np.linalg.norm(mat, axis=1) * q_norm
                        sims = np.where(norms > 0.0, (mat @ q_arr) / np.where(norms > 0.0, norms, 1.0), 0.0)
                        scored = list(zip(sims.tolist(), same_dim))
                    for d in candidates_filtered:
                        if len(d["vector"]) != dim:
                            scored.append((cosine(qvec, d["vector"]), d))
            except Exception:
                scored = [(cosine(qvec, d["vector"]), d) for d in candidates_filtered]
        scored.sort(key=lambda item: item[0], reverse=True)
        top = [s for s in scored if s[0] > 0.0][:limit]
        return _hydrate(db, [d for _, d in top], [s for s, _ in top])
    except Exception as e:
        print(f"[SemanticSearch] semantic path failed, falling back to keywords: {e}")

    # ---- keyword fallback (never fails hard) --------------------------------
    try:
        rx = re.compile(re.escape(query), re.IGNORECASE)
    except Exception:
        rx = None

    docs = list(db.candidate_resumes.find({"is_active": True, "org_id": org}, {"parsed_text": 1, "extracted_skills": 1, "candidate_id": 1, "candidate_email": 1, "file_name": 1, "uploaded_at": 1}).limit(200))
    scored = []
    for d in docs:
        text = (d.get("parsed_text") or "")[:20000]
        skills_list = [str(s) for s in (d.get("extracted_skills") or [])]
        haystack = text.lower() + " " + " ".join(skills_list).lower()
        if skills_norm and not all(s in haystack for s in skills_norm):
            continue
        count = haystack.count(query.lower()) if query else 0
        if count or rx is None:
            scored.append((min(1.0, count / 12.0), d))
    scored.sort(key=lambda item: item[0], reverse=True)
    top_keyword = scored[:limit]
    kw_ids = [str(d.get("candidate_id") or "") for _, d in top_keyword if d.get("candidate_id")]
    users_by_id = _load_users_map(db, kw_ids)
    out = []
    for score, d in top_keyword:
        cid = str(d.get("candidate_id") or "")
        u = users_by_id.get(cid) or {}
        name = (u.get("full_name") or u.get("name") or (d.get("candidate_email") or "").split("@")[0]).strip() or "Candidate"
        out.append({
            "candidate_id": cid,
            "name": name,
            "skills": list(d.get("extracted_skills") or [])[:15],
            "score": round(score, 4),
            "match_type": "keyword",
            "file_name": d.get("file_name"),
            "uploaded_at": d.get("uploaded_at"),
        })
    return out


def _load_users_map(db, ids: list[str]) -> dict[str, dict]:
    clean_ids = [i for i in ids if i]
    if not clean_ids:
        return {}
    return {
        str(u.get("id") or u.get("_id")): u
        for u in db.users.find(
            {"$or": [{"id": {"$in": clean_ids}}, {"_id": {"$in": clean_ids}}]},
            {"name": 1, "full_name": 1, "email": 1, "role": 1},
        )
    }


def _hydrate(db, docs: list[dict], scores: list[float]) -> list[dict]:
    out = []
    ids = [str(d.get("candidate_id") or "") for d in docs]
    users = _load_users_map(db, ids)
    for d, score in zip(docs, scores):
        cid = str(d.get("candidate_id") or "")
        u = users.get(cid) or {}
        out.append({
            "candidate_id": cid,
            "name": (u.get("full_name") or u.get("name") or (d.get("candidate_email") or "").split("@")[0]).strip() or "Candidate",
            "skills": list(d.get("skills") or [])[:15],
            "score": round(float(score), 4),
            "match_type": "semantic",
            "file_name": d.get("file_name"),
            "uploaded_at": d.get("updatedAt"),
        })
    return out


def _display_name(db, candidate_id: str) -> str:
    try:
        u = db.users.find_one({"$or": [{"id": candidate_id}, {"_id": candidate_id}]}, {"name": 1, "full_name": 1, "email": 1})
        if not u:
            return "Candidate"
        return (u.get("full_name") or u.get("name") or (u.get("email") or "").split("@")[0]).strip() or "Candidate"
    except Exception:
        return "Candidate"
