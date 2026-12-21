"""Database-overridable transactional email templates.

Defaults live in code; a Super Admin can override the subject/body from the
admin panel without a redeploy. Placeholders use ``{{name}}`` (regex
substitution, never ``str.format``, so braces in HTML cannot inject code) and
are validated on save: a template that references an unknown placeholder is
rejected instead of being stored broken.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from core.db import get_mongo_db

COLLECTION = "email_template_overrides"
_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def placeholders_in(text: str) -> set[str]:
    return set(_PLACEHOLDER.findall(str(text or "")))


def unknown_placeholders(subject: str, html_body: str, allowed: set[str] | list[str]) -> list[str]:
    allowed_set = {str(item) for item in (allowed or [])}
    used = placeholders_in(subject) | placeholders_in(html_body)
    return sorted(used - allowed_set)


def render(text: str, context: dict) -> str:
    values = {str(k): str(v) for k, v in (context or {}).items()}

    def _sub(match: re.Match) -> str:
        key = match.group(1)
        return values.get(key, match.group(0))

    return _PLACEHOLDER.sub(_sub, str(text or ""))


def get_override(key: str, db=None) -> dict | None:
    db = db if db is not None else get_mongo_db()
    if db is None:
        return None
    try:
        doc = db[COLLECTION].find_one({"key": str(key)})
    except Exception:  # noqa: BLE001
        return None
    if not doc:
        return None
    doc.pop("_id", None)
    return doc


def save_override(
    key: str,
    *,
    subject: str,
    html_body: str,
    allowed_placeholders: set[str] | list[str],
    actor: str = "",
    db=None,
) -> dict:
    bad = unknown_placeholders(subject, html_body, allowed_placeholders)
    if bad:
        raise ValueError(
            "Unknown placeholder(s): " + ", ".join(f"{{{{{name}}}}}" for name in bad)
        )
    db = db if db is not None else get_mongo_db()
    if db is None:
        raise RuntimeError("Database unavailable")

    now = datetime.now(timezone.utc).isoformat()
    db[COLLECTION].update_one(
        {"key": str(key)},
        {
            "$set": {
                "key": str(key),
                "subject": str(subject or ""),
                "html_body": str(html_body or ""),
                "updated_at": now,
                "updated_by": str(actor or ""),
            }
        },
        upsert=True,
    )
    return get_override(key, db=db) or {}


def delete_override(key: str, db=None) -> bool:
    db = db if db is not None else get_mongo_db()
    if db is None:
        return False
    result = db[COLLECTION].delete_one({"key": str(key)})
    return bool(result.deleted_count)
