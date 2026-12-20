"""Impersonation marker cookie must survive the cookie jar untouched."""
from core.impersonation import decode_marker, encode_marker


def test_marker_roundtrip_is_cookie_safe():
    payload = {
        "targetEmail": "candidate@example.com",
        "targetName": "Candidate Name",
        "actorEmail": "admin@progeni.live",
        "expiresAt": "2026-01-01T00:00:00+00:00",
    }
    encoded = encode_marker(payload)
    # No characters that a cookie jar would quote or octal-escape.
    assert "," not in encoded
    assert '"' not in encoded
    assert " " not in encoded
    assert decode_marker(encoded) == payload


def test_marker_rejects_garbage():
    assert decode_marker("") is None
    assert decode_marker("not-base64!!") is None
