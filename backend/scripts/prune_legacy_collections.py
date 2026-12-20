"""List (and optionally drop) legacy MongoDB collections no longer used by code.

A collection is considered "legacy" when nothing in the backend references it:
no ``db.<name>`` / ``db["<name>"]`` call site, no ``_safe_index(db.<name>)``
declaration in core/db.py, AND no literal mention of the collection name
anywhere in the backend source (guards against dynamic access such as
``database[NAME_VAR]`` or config-driven collection names).

Safety rules:
  * Dry-run by default - prints the plan and deletes NOTHING.
  * ``--apply`` drops the listed collections; ``--force`` skips the interactive
    confirmation (for CI / scripts).
  * Never touches MongoDB system collections or the collections the code
    references (recomputed at run time, not hardcoded).

Usage:
    cd backend
    python scripts/prune_legacy_collections.py             # dry run
    python scripts/prune_legacy_collections.py --apply     # asks first
    python scripts/prune_legacy_collections.py --apply --force
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.exists(os.path.join(BASE_DIR, ".env")):
    load_dotenv(os.path.join(BASE_DIR, ".env"))

from core.db import get_mongo_db  # noqa: E402

SKIP_DIRS = {"venv", "__pycache__", ".pytest_cache", "tests", "node_modules"}
OP_RE = re.compile(
    r"db\.([a-z_]+)\.(find_one|find|update_one|update_many|insert_one|insert_many|"
    r"count_documents|aggregate|delete_many|delete_one|replace_one|distinct|bulk_write)"
)
BRACKET_RE = re.compile(r"db\[[\"']([a-z_]+)[\"']\]")
INDEX_RE = re.compile(r"_safe_index\(db\.([a-z_]+)")


def referenced_collections(live_names: set[str]) -> set[str]:
    """Every collection named (or literally mentioned) anywhere in the backend."""
    used: set[str] = set()
    live = sorted(live_names, key=len, reverse=True)
    for dirpath, dirs, files in os.walk(BASE_DIR):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if not name.endswith(".py"):
                continue
            text = open(os.path.join(dirpath, name), encoding="utf-8", errors="ignore").read()
            used.update(coll for coll, _op in OP_RE.findall(text))
            used.update(BRACKET_RE.findall(text))
            used.update(INDEX_RE.findall(text))
            # Conservative: a literal mention anywhere counts as "in use"
            # (dynamic access like database[NAME] or config-driven names).
            for live_name in live:
                if live_name in text:
                    used.add(live_name)
    return used


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="actually drop the listed collections")
    parser.add_argument("--force", action="store_true", help="skip the interactive confirmation")
    args = parser.parse_args()

    db = get_mongo_db()
    if db is None:
        print("[prune] ERROR: could not reach MongoDB (check MONGO_URI).")
        return 1

    live = {name for name in db.list_collection_names() if not name.startswith("system.")}
    keep = referenced_collections(live)
    legacy = sorted(live - keep)

    print(f"[prune] live collections: {len(live)} | referenced by code: {len(live & keep)}")
    print(f"[prune] legacy candidates: {len(legacy)}")
    for name in legacy:
        print(f"  - {name}")

    if not legacy:
        return 0
    if not args.apply:
        print("\n[prune] dry run only - pass --apply to drop these collections.")
        return 0

    if not args.force:
        answer = input(f"\nDrop {len(legacy)} collections permanently? type 'yes': ").strip().lower()
        if answer != "yes":
            print("[prune] aborted - nothing dropped.")
            return 1

    dropped = 0
    for name in legacy:
        try:
            db[name].drop()
            dropped += 1
            print(f"[prune] dropped {name}")
        except Exception as exc:
            print(f"[prune] could not drop {name}: {exc}")
    print(f"[prune] done - {dropped}/{len(legacy)} dropped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
