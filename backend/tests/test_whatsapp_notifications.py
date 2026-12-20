"""WhatsApp channel contract: explicit when unconfigured, exact payload when configured."""

from core import whatsapp

_ENV_KEYS = (
    "WHATSAPP_TOKEN",
    "WHATSAPP_PHONE_NUMBER_ID",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_WHATSAPP_FROM",
)


def _clear(monkeypatch):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_unconfigured_is_explicit_and_never_pretends(monkeypatch):
    _clear(monkeypatch)
    assert whatsapp.whatsapp_provider_status() == {"provider": None, "configured": False}

    ok, err = whatsapp.send_whatsapp_message("+91 99999 99999", "hello")
    assert ok is False
    assert "not configured" in (err or "").lower()


def test_meta_cloud_payload(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("WHATSAPP_TOKEN", "tok")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123")
    captured = {}

    class _Response:
        status_code = 200
        text = '{"messages": [{"id": "wamid"}]}'

    def _fake_post(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return _Response()

    monkeypatch.setattr(whatsapp.httpx, "post", _fake_post)

    ok, err = whatsapp.send_whatsapp_message("+91 99999 99999", "hello")
    assert ok is True
    assert err is None
    assert captured["url"].endswith("/123/messages")
    assert captured["kwargs"]["headers"]["Authorization"] == "Bearer tok"
    payload = captured["kwargs"]["json"]
    assert payload["to"] == "919999999999"
    assert payload["text"]["body"] == "hello"


def test_meta_rejection_surfaces_error(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("WHATSAPP_TOKEN", "tok")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123")

    class _Response:
        status_code = 401
        text = '{"error": "bad token"}'

    monkeypatch.setattr(whatsapp.httpx, "post", lambda *a, **k: _Response())

    ok, err = whatsapp.send_whatsapp_message("+919999999999", "hello")
    assert ok is False
    assert "401" in (err or "")


def test_invalid_number_and_empty_body_are_rejected(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("WHATSAPP_TOKEN", "tok")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123")
    assert whatsapp.send_whatsapp_message("12", "hello")[0] is False
    assert whatsapp.send_whatsapp_message("+919999999999", "   ")[0] is False
