"""Incremental JSON string-field extraction.

The turn assessment LLM returns one JSON object. Waiting for the full object
before speaking adds the whole generation time to the response latency, so we
stream tokens and pull the spoken line out as soon as it is complete (or even
while it is still being written, for early TTS).

Tolerant by design: a truncated buffer returns the partial decoded value; the
caller decides whether partial text is speakable.
"""
from __future__ import annotations

_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}


def _decode_escape(buffer: str, index: int) -> tuple[str, int] | None:
    """Decode one escape starting at buffer[index] == '\\'. None if truncated."""
    if index + 1 >= len(buffer):
        return None
    code = buffer[index + 1]
    if code in _ESCAPES:
        return _ESCAPES[code], index + 2
    if code == "u":
        if index + 6 > len(buffer):
            return None
        try:
            return chr(int(buffer[index + 2:index + 6], 16)), index + 6
        except ValueError:
            return "", index + 2
    return code, index + 2


def extract_string_field(buffer: str, field: str, *, require_complete: bool = False) -> str | None:
    """Return the value of ``"field": "..."`` from a (possibly partial) JSON text.

    Returns None when the field has not started yet. With
    ``require_complete=True`` returns None until the closing quote is present.
    """
    if not buffer:
        return None
    needle = f'"{field}"'
    start = buffer.find(needle)
    if start < 0:
        return None
    cursor = start + len(needle)
    while cursor < len(buffer) and buffer[cursor] in " \t\r\n":
        cursor += 1
    if cursor >= len(buffer) or buffer[cursor] != ":":
        return None
    cursor += 1
    while cursor < len(buffer) and buffer[cursor] in " \t\r\n":
        cursor += 1
    if cursor >= len(buffer) or buffer[cursor] != '"':
        return None
    cursor += 1
    out: list[str] = []
    while cursor < len(buffer):
        char = buffer[cursor]
        if char == '"':
            return "".join(out)
        if char == "\\":
            decoded = _decode_escape(buffer, cursor)
            if decoded is None:
                return None if require_complete else "".join(out)
            value, cursor = decoded
            out.append(value)
            continue
        out.append(char)
        cursor += 1
    # buffer ended mid-string
    if require_complete:
        return None
    return "".join(out)
