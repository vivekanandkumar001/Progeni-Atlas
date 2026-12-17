"""Secret/PII redaction used in logs and client-facing error payloads."""
from core.redaction import redact_secrets


def test_redacts_provider_url_query_key():
    text = (
        "Client error '400 Bad Request' for url "
        "'https://generativelanguage.googleapis.com/v1beta/models/x:generateContent?alt=sse&key=FAKE_KEY_FOR_REDACTION_TEST'"
    )
    out = redact_secrets(text)
    assert "AQ.Ab8RN6L8" not in out
    assert "key=[redacted]" in out
    assert "generativelanguage.googleapis.com" in out


def test_redacts_api_key_assignment():
    out = redact_secrets("openai call failed api_key=sk-proj-abc123456789")
    assert "sk-proj" not in out
    assert "api_key=[redacted]" in out


def test_redacts_bearer_token():
    out = redact_secrets("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def")
    assert "eyJhbGci" not in out
    assert "Bearer [redacted]" in out


def test_redacts_email():
    out = redact_secrets("contact jane.doe@example.com for details")
    assert out == "contact [email] for details"


def test_redacts_url_userinfo():
    out = redact_secrets("https://user:pass@example.com/path")
    assert "pass" not in out
    assert out == "https://[redacted]@example.com/path"


def test_redacts_token_and_secret_assignments():
    out = redact_secrets("token: abcdef123456 secret=zzzzzzzz99")
    assert "abcdef123456" not in out
    assert "zzzzzzzz99" not in out


def test_keeps_ordinary_words():
    text = "monkey=banana and the key idea is performance"
    assert redact_secrets(text) == text


def test_plain_text_unchanged():
    text = "The candidate explained index selection clearly."
    assert redact_secrets(text) == text


def test_none_and_empty():
    assert redact_secrets(None) == ""
    assert redact_secrets("") == ""
