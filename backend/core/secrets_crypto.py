"""Symmetric encryption for secrets stored in MongoDB (AI provider keys).

Keys are encrypted with Fernet using a key derived from the app secret
(SWAMI_SECRET_KEY / JWT_SECRET / SECRET_KEY). Values written before this helper
existed have no ``enc:v1:`` prefix and are read as-is, then re-encrypted the
next time they are written. If no app secret is configured we fall back to
plaintext and report ``encryption_available() == False`` instead of pretending.
"""
from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

_PREFIX = "enc:v1:"


def _fernet() -> Fernet | None:
    secret = (
        os.environ.get("SWAMI_SECRET_KEY")
        or os.environ.get("JWT_SECRET")
        or os.environ.get("SECRET_KEY")
        or ""
    ).strip()
    if not secret:
        return None
    key = base64.urlsafe_b64encode(hashlib.sha256(f"progeni:secrets:{secret}".encode("utf-8")).digest())
    return Fernet(key)


def encryption_available() -> bool:
    return _fernet() is not None


def encrypt_secret(value: str) -> str:
    clean = (value or "").strip()
    if not clean:
        return ""
    if clean.startswith(_PREFIX):
        return clean
    fernet = _fernet()
    if fernet is None:
        return clean
    return _PREFIX + fernet.encrypt(clean.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    clean = (value or "").strip()
    if not clean.startswith(_PREFIX):
        return clean
    fernet = _fernet()
    if fernet is None:
        return ""
    try:
        return fernet.decrypt(clean[len(_PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken:
        return ""
