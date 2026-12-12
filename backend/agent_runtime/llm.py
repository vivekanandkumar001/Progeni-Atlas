"""Streaming LLM adapter (Gemini SSE) + pure response parsers.

``GeminiStreamingLLM`` uses ``streamGenerateContent?alt=sse`` over httpx so the
turn loop can start speaking before the JSON assessment is complete. The
transport is injectable (``client``), which is how the tests run without a key.
"""
from __future__ import annotations

import json
from typing import AsyncIterator, Iterable, Iterator, Protocol

import httpx

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


class LLMAdapter(Protocol):
    def stream(self, system: str, user: str) -> AsyncIterator[str]: ...
    async def complete(self, system: str, user: str) -> str: ...


def parse_sse_events(lines: Iterable[str]) -> Iterator[dict]:
    """Yield JSON payloads from SSE ``data:`` lines (ignores comments/[DONE])."""
    for line in lines:
        text = str(line or "").strip()
        if not text.startswith("data:"):
            continue
        data = text[len("data:"):].strip()
        if not data or data == "[DONE]":
            continue
        try:
            payload = json.loads(data)
        except ValueError:
            continue
        if isinstance(payload, dict):
            yield payload


def parse_usage_metadata(payload: dict) -> dict | None:
    """Provider-reported token usage from one Gemini SSE chunk, if present."""
    if not isinstance(payload, dict):
        return None
    usage = payload.get("usageMetadata")
    if not isinstance(usage, dict):
        return None
    return {
        "input_tokens": int(usage.get("promptTokenCount") or 0),
        "output_tokens": int(usage.get("candidatesTokenCount") or 0),
        "cached_tokens": int(usage.get("cachedContentTokenCount") or 0),
    }


def extract_gemini_text(payload: dict) -> str:
    """Concatenate text parts of one Gemini response chunk."""
    candidates = payload.get("candidates") or []
    if not candidates:
        return ""
    parts = ((candidates[0] or {}).get("content") or {}).get("parts") or []
    return "".join(
        str(part.get("text") or "") for part in parts if isinstance(part, dict)
    )


class GeminiStreamingLLM:
    provider = "gemini"

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gemini-2.0-flash",
        client: httpx.AsyncClient | None = None,
        timeout: float = 20.0,
        max_output_tokens: int = 600,
    ):
        self._api_key = api_key
        self._model = model
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout)
        self._max_output_tokens = max_output_tokens
        self.last_usage: dict | None = None

    def _url(self) -> str:
        # Key stays in the URL for Gemini's API; never logged by this module.
        return f"{GEMINI_BASE}/models/{self._model}:streamGenerateContent?alt=sse&key={self._api_key}"

    @staticmethod
    def _body(system: str, user: str, max_tokens: int) -> dict:
        return {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": 0.3,
                "maxOutputTokens": max_tokens,
                "responseMimeType": "application/json",
            },
        }

    async def stream(self, system: str, user: str) -> AsyncIterator[str]:
        self.last_usage = None
        async with self._client.stream(
            "POST", self._url(), json=self._body(system, user, self._max_output_tokens)
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                for payload in parse_sse_events([line]):
                    usage = parse_usage_metadata(payload)
                    if usage is not None:
                        self.last_usage = usage
                    text = extract_gemini_text(payload)
                    if text:
                        yield text

    async def complete(self, system: str, user: str) -> str:
        return "".join([chunk async for chunk in self.stream(system, user)])

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
