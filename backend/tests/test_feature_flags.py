"""Feature flags: safe defaults, DB overrides, immediate cache invalidation."""

from core import feature_flags


class _FakeCollection:
    def __init__(self):
        self.docs = {}

    def find(self, _query):
        return [dict(d) for d in self.docs.values()]

    def find_one(self, query, _projection=None):
        doc = self.docs.get(query.get("key"))
        return dict(doc) if doc else None

    def update_one(self, query, update, upsert=False):
        key = query["key"]
        doc = self.docs.setdefault(key, {"key": key})
        doc.update(update.get("$set") or {})


class _FakeDB:
    def __init__(self):
        self.feature_flags = _FakeCollection()

    def __getitem__(self, name):
        return getattr(self, name)


def test_defaults_without_database(monkeypatch):
    feature_flags.invalidate()
    monkeypatch.setattr(feature_flags, "get_mongo_db", lambda: None)
    assert feature_flags.is_enabled("email_notifications") is True
    assert feature_flags.is_enabled("unknown_flag", default=False) is False

    rows = {row["key"]: row for row in feature_flags.list_flags()}
    assert rows["email_notifications"]["enabled"] is True
    assert rows["email_notifications"]["is_default"] is True


def test_set_flag_overrides_and_invalidates_cache(monkeypatch):
    db = _FakeDB()
    feature_flags.invalidate()
    monkeypatch.setattr(feature_flags, "get_mongo_db", lambda: db)

    assert feature_flags.is_enabled("email_notifications") is True  # cached default
    flag = feature_flags.set_flag("email_notifications", False, actor="admin@progeni.live", db=db)
    assert flag["enabled"] is False
    assert flag["is_default"] is False

    assert feature_flags.is_enabled("email_notifications") is False


def test_custom_flag_is_listed(monkeypatch):
    db = _FakeDB()
    feature_flags.invalidate()
    monkeypatch.setattr(feature_flags, "get_mongo_db", lambda: db)

    feature_flags.set_flag("beta_room", True, actor="admin", db=db)
    rows = {row["key"]: row for row in feature_flags.list_flags(db)}
    assert rows["beta_room"]["enabled"] is True
