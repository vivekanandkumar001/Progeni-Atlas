"""Rename fields on one MongoDB collection - dry-run by default, backed up on apply.

Part of the field-name normalization plan (docs/FIELD_NORMALIZATION_PLAN.md):
the codebase mixes ``userId``/``user_id``, ``createdAt``/``created_at`` etc.
because MongoDB does not enforce a schema. This tool migrates ONE collection at
a time with an explicit mapping.

Safety rules:
  * Dry-run by default - prints how many documents/fields would change.
  * Never overwrites: a document that already has BOTH the old and the new key
    is reported as a conflict and left untouched.
  * ``--apply`` first copies every affected document to a backup collection
    ``<collection>__pre_normalize_<UTC timestamp>``, then renames with $rename.
  * Idempotent: re-running after a successful apply finds nothing to change.

Usage:
    cd backend
    # see the plan (read-only)
    python scripts/normalize_field_names.py --collection users --mapping userId=user_id
    # apply with backup
    python scripts/normalize_field_names.py --collection users --mapping userId=user_id --apply
    # several fields at once
    python scripts/normalize_field_names.py --collection interview_sessions \
        --mapping candidateId=candidate_id --mapping createdAt=created_at --apply

Rollback (manual): restore the affected documents from the backup collection.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.exists(os.path.join(BASE_DIR, ".env")):
    load_dotenv(os.path.join(BASE_DIR, ".env"))

from core.db import get_mongo_db  # noqa: E402


def parse_mapping(raw: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for item in raw or []:
        old, _, new = item.partition("=")
        old, new = old.strip(), new.strip()
        if not old or not new or old == new:
            raise SystemExit(f"[normalize] invalid mapping {item!r} (expected old=new)")
        mapping[old] = new
    if not mapping:
        raise SystemExit("[normalize] at least one --mapping old=new is required")
    return mapping


def scan(coll, mapping: dict[str, str]) -> dict:
    """Count affected docs / per-field hits / conflicts without writing."""
    query = {"$or": [{old: {"$exists": True}} for old in mapping]}
    projection = {"_id": 1}
    for old in mapping:
        projection[old] = 1
    for new in mapping.values():
        projection[new] = 1

    stats = {"affected": 0, "per_field": {old: 0 for old in mapping}, "conflicts": 0}
    for doc in coll.find(query, projection):
        stats["affected"] += 1
        conflict = False
        for old, new in mapping.items():
            if old in doc:
                stats["per_field"][old] += 1
                if new in doc:
                    conflict = True
        if conflict:
            stats["conflicts"] += 1
    return stats


def apply(coll, backup, mapping: dict[str, str], *, batch: int = 500) -> dict:
    """Back up affected docs, then $rename fields (conflicts are skipped)."""
    query = {"$or": [{old: {"$exists": True}} for old in mapping]}
    renamed = 0
    skipped = 0
    batch_docs: list[dict] = []

    def _flush() -> None:
        if batch_docs:
            backup.insert_many([dict(d) for d in batch_docs])
            batch_docs.clear()

    for doc in coll.find(query):
        renames = {old: new for old, new in mapping.items() if old in doc}
        if not renames or any(new in doc for new in renames.values()):
            skipped += 1
            continue
        batch_docs.append(doc)
        if len(batch_docs) >= batch:
            _flush()
    _flush()

    backup_count = backup.count_documents({})
    if backup_count:
        # Rename only documents that were backed up.
        for backed in backup.find({}, {"_id": 1}):
            res = coll.update_one({"_id": backed["_id"]}, {"$rename": mapping})
            renamed += res.modified_count
    return {"backed_up": backup_count, "renamed": renamed, "skipped": skipped}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collection", required=True)
    parser.add_argument("--mapping", action="append", default=[], help="old=new (repeatable)")
    parser.add_argument("--apply", action="store_true", help="actually rename (creates a backup first)")
    parser.add_argument("--batch", type=int, default=500)
    args = parser.parse_args()

    mapping = parse_mapping(args.mapping)
    db = get_mongo_db()
    if db is None:
        print("[normalize] ERROR: could not reach MongoDB (check MONGO_URI).")
        return 1
    if args.collection not in db.list_collection_names():
        print(f"[normalize] ERROR: collection {args.collection!r} does not exist.")
        return 1

    coll = db[args.collection]
    print(f"[normalize] {args.collection}: {mapping}")
    stats = scan(coll, mapping)
    print(f"[normalize] affected docs: {stats['affected']} | conflicts (both keys): {stats['conflicts']}")
    for old, count in stats["per_field"].items():
        print(f"  {old}: {count}")

    if not args.apply:
        print("\n[normalize] dry run only - pass --apply to migrate (a backup is created first).")
        return 0
    if stats["affected"] == 0:
        print("[normalize] nothing to do.")
        return 0

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = db[f"{args.collection}__pre_normalize_{stamp}"]
    result = apply(coll, backup, mapping, batch=max(1, args.batch))
    print(
        f"[normalize] backed up {result['backed_up']} docs to {backup.name} | "
        f"renamed {result['renamed']} docs | skipped {result['skipped']} (conflict)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
