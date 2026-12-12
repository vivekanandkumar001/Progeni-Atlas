"""PII/secret redaction for agent logs and stored diagnostics."""
from __future__ import annotations

import re

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{8,}\d)(?!\d)")
_SECRET = re.compile(
    r"(?i)\b(token|secret|password|api[_-]?key|authorization)\b\s*[:=]\s*[\"']?([A-Za-z0-9_\-./+=]{8,})"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9_\-./+=]{8,}")


def redact(text: str) -> str:
    """Mask emails, phone numbers, bearer tokens and key=value secrets."""
    if not text:
        return ""
    out = _EMAIL.sub("[email]", str(text))
    out = _BEARER.sub("Bearer [redacted]", out)
    out = _SECRET.sub(lambda m: f"{m.group(1)}=[redacted]", out)
    out = _PHONE.sub("[phone]", out)
    return out
