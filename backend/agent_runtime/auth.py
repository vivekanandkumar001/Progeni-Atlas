"""Short-lived, single-use audio tokens for the agent WebSocket.

Flow:
1. Authenticated Flask route mints a token bound to (session_id, subject)
   with a 60 s TTL and a random ``jti``.
2. The browser passes it in the WS query string.
3. The agent verifies signature/expiry/session binding, then consumes the
   ``jti`` exactly once (replay store), so a leaked URL cannot be reused.

Token format: ``base64url(claims_json) . base64url(HMAC-SHA256)``.
No credential value is ever logged by this module.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Protocol


class AudioTokenError(Exception):
    """Token missing, malformed, expired, tampered or already used."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def mint_audio_token(
    secret: str,
    *,
    session_id: str,
    subject: str,
    ttl_seconds: int = 60,
    now: int | None = None,
    jti: str | None = None,
) -> tuple[str, int]:
    """Return ``(token, expires_at_epoch_seconds)``.

    The caller must already have authorized the subject for the session
    (Flask does this via ``require_session_access``).
    """
    if not secret:
        raise AudioTokenError("NOT_CONFIGURED", "audio token secret is not configured")
    issued = int(now if now is not None else time.time())
    expires = issued + max(1, int(ttl_seconds))
    claims = {
        "sid": str(session_id),
        "sub": str(subject),
        "iat": issued,
        "exp": expires,
        "jti": jti or secrets.token_urlsafe(16),
    }
    payload = _b64e(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).digest()
    return f"{payload}.{_b64e(signature)}", expires


def verify_audio_token(
    secret: str,
    token: str,
    *,
    session_id: str,
    now: int | None = None,
) -> dict[str, Any]:
    """Verify signature, expiry and session binding; return the claims."""
    if not secret:
        raise AudioTokenError("NOT_CONFIGURED", "audio token secret is not configured")
    if not token or token.count(".") != 1:
        raise AudioTokenError("MALFORMED", "audio token is malformed")
    payload, signature = token.split(".", 1)
    expected = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).digest()
    try:
        provided = _b64d(signature)
    except (ValueError, TypeError) as exc:
        raise AudioTokenError("MALFORMED", "audio token signature is not base64url") from exc
    if not hmac.compare_digest(expected, provided):
        raise AudioTokenError("BAD_SIGNATURE", "audio token signature does not match")
    try:
        claims = json.loads(_b64d(payload))
    except (ValueError, TypeError) as exc:
        raise AudioTokenError("MALFORMED", "audio token claims are not JSON") from exc
    if not isinstance(claims, dict):
        raise AudioTokenError("MALFORMED", "audio token claims must be an object")
    current = int(now if now is not None else time.time())
    if int(claims.get("exp") or 0) <= current:
        raise AudioTokenError("EXPIRED", "audio token has expired")
    if str(claims.get("sid") or "") != str(session_id):
        raise AudioTokenError("WRONG_SESSION", "audio token is for a different session")
    if not claims.get("jti"):
        raise AudioTokenError("MALFORMED", "audio token has no jti")
    return claims


class ReplayStore(Protocol):
    """Single-use jti store."""

    def consume(self, jti: str, expires_at: int) -> bool:
        """Return True the first time a jti is seen, False afterwards."""
        ...


class InMemoryReplayStore:
    """Process-local replay protection (dev/test; not multi-worker safe)."""

    def __init__(self) -> None:
        self._seen: dict[str, int] = {}

    def consume(self, jti: str, expires_at: int) -> bool:
        now = int(time.time())
        # opportunistic cleanup
        self._seen = {key: exp for key, exp in self._seen.items() if exp > now}
        if jti in self._seen:
            return False
        self._seen[jti] = int(expires_at)
        return True


class MongoReplayStore:
    """Single-use jti store backed by a unique-index Mongo collection."""

    def __init__(self, collection) -> None:
        self._collection = collection

    def consume(self, jti: str, expires_at: int) -> bool:
        try:
            # _id uniqueness makes the insert atomic across workers.
            self._collection.insert_one({"_id": jti, "expires_at": int(expires_at)})
            return True
        except Exception as exc:  # DuplicateKeyError (or driver equivalent)
            if exc.__class__.__name__ in ("DuplicateKeyError", "BulkWriteError"):
                return False
            raise
