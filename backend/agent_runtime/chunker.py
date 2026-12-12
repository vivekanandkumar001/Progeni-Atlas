"""Sentence-level chunker: LLM token deltas -> speakable TTS chunks.

Goals:
  * never send a 3-word fragment to TTS (min_chars),
  * split on sentence enders and clause boundaries,
  * hard-split very long sentences at a word boundary (max_chars),
  * never speak fenced code blocks (they are visual content),
  * flush the remainder exactly once at end of stream.
"""
from __future__ import annotations

import re

_BOUNDARY = re.compile(r"[.!?;:]\s|[.!?;:]$|\n")


class SentenceChunker:
    def __init__(self, *, min_chars: int = 40, max_chars: int = 180) -> None:
        self.min_chars = max(1, int(min_chars))
        self.max_chars = max(self.min_chars, int(max_chars))
        self._buffer = ""
        self._in_code = False
        self._flushed = False

    @property
    def pending(self) -> str:
        return self._buffer

    def push(self, delta: str) -> list[str]:
        if self._flushed:
            raise RuntimeError("chunker already flushed")
        chunks: list[str] = []
        self._buffer += str(delta or "")
        while True:
            if "```" in self._buffer:
                before, _, rest = self._buffer.partition("```")
                if self._in_code:
                    # closing fence: drop the code block entirely
                    self._buffer = rest
                    self._in_code = False
                    continue
                self._buffer = before
                self._in_code = True
                if not chunks:
                    chunks.extend(self._drain_text())
                self._buffer = rest
                continue
            if self._in_code:
                return chunks
            chunks.extend(self._drain_text())
            return chunks

    def _drain_text(self) -> list[str]:
        chunks: list[str] = []
        while True:
            text = self._buffer
            best = None
            for match in _BOUNDARY.finditer(text):
                if match.end() >= self.min_chars:
                    best = match.end()
                    break
            if best is None and len(text) > self.max_chars:
                space = text.rfind(" ", self.min_chars, self.max_chars)
                best = space if space > 0 else self.max_chars
            if best is None:
                break
            piece = text[:best].strip()
            self._buffer = text[best:].lstrip()
            if piece:
                chunks.append(piece)
        return chunks

    def flush(self) -> str | None:
        self._flushed = True
        remainder = self._buffer.strip()
        self._buffer = ""
        return remainder or None
