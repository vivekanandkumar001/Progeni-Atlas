"""Small text helpers shared by prompts and evaluators."""
from __future__ import annotations


def head_tail(text: str, limit: int, head_ratio: float = 0.6) -> str:
    """Keep the start and END of long text, eliding the middle.

    Interview evidence lives at both ends: context/rapport at the start and the
    hardest technical turns at the end. Head-only truncation silently dropped
    the technical core of long interviews, which biased scores downward.
    """
    text = str(text or "")
    if limit <= 0 or len(text) <= limit:
        return text
    marker = "\n\n[... middle elided for length ...]\n\n"
    budget = max(0, limit - len(marker))
    head_len = int(budget * head_ratio)
    tail_len = budget - head_len
    return text[:head_len] + marker + (text[-tail_len:] if tail_len else "")
