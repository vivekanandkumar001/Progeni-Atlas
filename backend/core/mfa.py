"""TOTP multi-factor authentication helpers (RFC 6238).

Used for super-admin re-authentication (elevation) and optional enrollment.
Secrets are stored encrypted via :mod:`core.secrets_crypto`; recovery codes are
stored as SHA-256 hashes and are single-use.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
import urllib.parse

TOTP_STEP_SECONDS = 30
TOTP_DIGITS = 6
TOTP_WINDOW = 1  # accept ±1 step for clock drift
RECOVERY_CODE_COUNT = 8
MFA_ELEVATION_MINUTES = 30


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _secret_bytes(secret: str) -> bytes:
    clean = (secret or "").strip().replace(" ", "").upper()
    padding = "=" * ((8 - len(clean) % 8) % 8)
    return base64.b32decode(clean + padding, casefold=True)


def totp_code(secret: str, at: float | None = None, step_offset: int = 0) -> str:
    counter = int((at if at is not None else time.time()) // TOTP_STEP_SECONDS) + step_offset
    digest = hmac.new(_secret_bytes(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(binary % (10 ** TOTP_DIGITS)).zfill(TOTP_DIGITS)


def verify_totp(secret: str, code: str, at: float | None = None) -> bool:
    clean = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(clean) != TOTP_DIGITS or not (secret or "").strip():
        return False
    try:
        for offset in range(-TOTP_WINDOW, TOTP_WINDOW + 1):
            if hmac.compare_digest(totp_code(secret, at, offset), clean):
                return True
    except Exception:
        return False
    return False


def otpauth_url(secret: str, account_email: str, issuer: str = "Progeni Atlas") -> str:
    label = urllib.parse.quote(f"{issuer}:{account_email or 'admin'}")
    params = urllib.parse.urlencode({
        "secret": secret,
        "issuer": issuer,
        "algorithm": "SHA1",
        "digits": TOTP_DIGITS,
        "period": TOTP_STEP_SECONDS,
    })
    return f"otpauth://totp/{label}?{params}"


def generate_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> list[str]:
    return ["-".join(secrets.token_hex(2) for _ in range(3)) for _ in range(count)]


def hash_recovery_code(code: str) -> str:
    clean = "".join(ch for ch in str(code or "").lower() if ch.isalnum())
    return hashlib.sha256(f"progeni:recovery:{clean}".encode("utf-8")).hexdigest()
