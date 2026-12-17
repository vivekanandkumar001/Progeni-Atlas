"""Central secret/PII redaction for logs and client-facing error payloads.

One function, no dependencies: ``redact_secrets`` masks emails, bearer tokens,
``key=...`` / ``api_key=...`` style values (including provider URLs such as
``...?alt=sse&key=AQ...``), ``token``/``secret``/``password`` assignments and
credentials embedded in URLs.

Used by the agent runtime (TTS error events), ``generic_500`` and email logs.
Never log the raw exception text of a provider call without passing it here.
"""
from __future__ import annotations

import re

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_BEARER = re.compile(r"(?i)\b(bearer)\s+([A-Za-z0-9._\-+/=]{8,})")
_AUTH_HEADER = re.compile(
    r"(?i)\b(authorization\s*[:=]\s*)(?!bearer\b)([\"']?)([A-Za-z0-9._\-+/=]{6,})"
)
# key=value / key: value in URLs, JSON or prose. The lookbehind keeps words
# like "monkey=banana" untouched.
_KEY_VALUE = re.compile(
    r"(?i)(?<![\w-])((?:api[_-]?key|access[_-]?token|token|secret|password|key)\s*[=:]\s*)"
    r"([\"']?)([A-Za-z0-9._\-+/=]{6,})"
)
_URL_USERINFO = re.compile(r"(?i)\b(https?://)([^/\s@:]+):([^/\s@]+)@")


def redact_secrets(text: str) -> str:
    """Return ``text`` with secrets and emails masked.

    Safe for ``None`` and non-strings; never raises.
    """
    if not text:
        return ""
    out = str(text)
    out = _URL_USERINFO.sub(r"\1[redacted]@", out)
    out = _BEARER.sub(lambda m: f"{m.group(1)} [redacted]", out)
    out = _AUTH_HEADER.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", out)
    out = _KEY_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", out)
    out = _EMAIL.sub("[email]", out)
    return out
