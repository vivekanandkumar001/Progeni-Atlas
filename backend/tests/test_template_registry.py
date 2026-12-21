"""Template overrides: safe rendering, validation and round-trip."""

import pytest

from core import template_registry
from core.email_templates import list_otp_templates, render_otp_template


class _FakeCollection:
    def __init__(self):
        self.docs = {}

    def find_one(self, query):
        doc = self.docs.get(query.get("key"))
        return dict(doc) if doc else None

    def update_one(self, query, update, upsert=False):
        key = query["key"]
        doc = self.docs.setdefault(key, {"key": key})
        doc.update(update.get("$set") or {})

    def delete_one(self, query):
        class _Result:
            deleted_count = 1 if query.get("key") in self.docs else 0

        self.docs.pop(query.get("key"), None)
        return _Result()


class _FakeDB:
    def __init__(self):
        self.email_template_overrides = _FakeCollection()

    def __getitem__(self, name):
        return getattr(self, name)


def test_render_substitutes_known_placeholders_only():
    assert template_registry.render("Hi {{name}}, code {{otp_code}}", {"name": "A", "otp_code": "123"}) == "Hi A, code 123"
    assert template_registry.render("Keep {{unknown}}", {}) == "Keep {{unknown}}"


def test_save_rejects_unknown_placeholder():
    db = _FakeDB()
    with pytest.raises(ValueError) as exc:
        template_registry.save_override(
            "otp_verify",
            subject="{{subject}}",
            html_body="<p>{{otp_code}}</p>",
            allowed_placeholders=("otp_code", "action"),
            db=db,
        )
    assert "subject" in str(exc.value)


def test_save_get_delete_roundtrip():
    db = _FakeDB()
    saved = template_registry.save_override(
        "otp_verify",
        subject="Code {{otp_code}}",
        html_body="<p>{{action}}</p>",
        allowed_placeholders=("otp_code", "action"),
        actor="admin@progeni.live",
        db=db,
    )
    assert saved["subject"] == "Code {{otp_code}}"
    assert template_registry.get_override("otp_verify", db=db)["updated_by"] == "admin@progeni.live"

    assert template_registry.delete_override("otp_verify", db=db) is True
    assert template_registry.get_override("otp_verify", db=db) is None


def test_otp_defaults_render_without_placeholders_left(monkeypatch):
    monkeypatch.setattr(template_registry, "get_mongo_db", lambda: None)
    rows = list_otp_templates()
    assert {row["key"] for row in rows} == {"otp_verify", "otp_reset"}
    assert all(row["is_override"] is False for row in rows)

    subject, html = render_otp_template("otp_verify", otp_code="654321")
    assert "654321" in html
    assert "verify your email address" in html
    assert "{{" not in html
    assert "Progeni" in subject
