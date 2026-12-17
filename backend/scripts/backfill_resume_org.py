"""Backfill ``org_id`` on resume documents and resume vectors.

Tenant scoping for recruiter resume search needs ``org_id`` on both the Mongo
source of truth (``candidate_resumes`` / ``resume_vectors``) and the Qdrant
payload. Existing rows predate that field; this script resolves the owning
user's organization and fills it in.

Dry-run is the default. Nothing is written without ``--apply``.

Usage (from backend/):
    venv/Scripts/python.exe scripts/backfill_resume_org.py
    venv/Scripts/python.exe scripts/backfill_resume_org.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

COLLECTIONS = ("candidate_resumes", "resume_vectors")


def _org_for_user(db, candidate_id: str) -> str:
    cid = str(candidate_id or "").strip()
    if not cid:
        return ""
    user = db.users.find_one({"$or": [{"id": cid}, {"_id": cid}]}) or {}
    return str(user.get("org_id") or user.get("orgId") or "").strip()


def _sync_qdrant(doc: dict) -> bool:
    """Best-effort payload refresh for one resume vector."""
    try:
        from core import vector_index

        return vector_index.upsert_resume(
            candidate_id=str(doc.get("candidate_id") or ""),
            resume_id=str(doc.get("resume_id") or ""),
            vector=list(doc.get("vector") or []),
            skills=list(doc.get("skills") or []),
            file_name=doc.get("file_name"),
            candidate_email=doc.get("candidate_email"),
            updated_at=doc.get("updatedAt"),
            org_id=str(doc.get("org_id") or ""),
        )
    except Exception:
        return False


def plan_backfill(db, *, apply: bool = False, limit: int = 10000) -> dict:
    """Resolve and (optionally) write org_id. Returns a report; never raises."""
    stats: dict = {
        "apply": bool(apply),
        "per_collection": {},
        "scanned": 0,
        "would_update": 0,
        "updated": 0,
        "unresolved": 0,
        "qdrant_synced": 0,
    }
    for name in COLLECTIONS:
        collection = db[name]
        rows = list(
            collection.find(
                {"$or": [{"org_id": {"$exists": False}}, {"org_id": None}, {"org_id": ""}]}
            ).limit(max(1, int(limit)))
        )
        planned = 0
        resolved = 0
        for doc in rows:
            org = _org_for_user(db, doc.get("candidate_id"))
            if not org:
                stats["unresolved"] += 1
                continue
            planned += 1
            if apply:
                collection.update_one({"_id": doc["_id"]}, {"$set": {"org_id": org}})
                stats["updated"] += 1
                if name == "resume_vectors":
                    doc["org_id"] = org
                    if _sync_qdrant(doc):
                        stats["qdrant_synced"] += 1
        stats["scanned"] += len(rows)
        stats["would_update"] += planned
        stats["per_collection"][name] = {"scanned": len(rows), "would_update": planned}
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    parser.add_argument("--limit", type=int, default=10000)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    from core.db import get_mongo_db

    db = get_mongo_db()
    if db is None:
        print("MongoDB is not configured; nothing to backfill.")
        return 2
    report = plan_backfill(db, apply=args.apply, limit=args.limit)
    print(json.dumps(report, indent=2) if args.json else report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
