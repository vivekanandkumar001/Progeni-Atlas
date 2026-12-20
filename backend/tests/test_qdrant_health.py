"""Qdrant health probe: one fresh-connection retry, concise failure output."""
from types import SimpleNamespace


def _fake_client(fail: bool):
    class FakeClient:
        def get_collections(self):
            if fail:
                raise ConnectionResetError("connection reset by peer")
            return SimpleNamespace(collections=[SimpleNamespace(name="progeni_vectors")])

        def close(self):
            pass

    return FakeClient()


def test_qdrant_check_retries_once_with_fresh_client(monkeypatch):
    import core.db as db_mod

    created = []

    def fake_get_client():
        client = _fake_client(fail=not created)  # first attempt fails, retry succeeds
        created.append(client)
        return client

    monkeypatch.setattr(db_mod, "_get_qdrant_client", fake_get_client)
    result = db_mod.check_qdrant_connection()

    assert result["status"] == "connected"
    assert result["collections"] == ["progeni_vectors"]
    assert len(created) == 2  # retried exactly once with a fresh client


def test_qdrant_check_reports_concise_error_without_traceback(monkeypatch, caplog):
    import core.db as db_mod

    def always_fail():
        return _fake_client(fail=True)

    monkeypatch.setattr(db_mod, "_get_qdrant_client", always_fail)
    result = db_mod.check_qdrant_connection()

    assert result["status"] == "mock_fallback"
    assert "qdrant unreachable" in result["error"]
    # No full traceback is logged for a dependency-health blip.
    assert "Traceback" not in caplog.text
