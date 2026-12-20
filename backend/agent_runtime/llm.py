"""Streaming LLM adapter (Gemini SSE) + pure response parsers.

``GeminiStreamingLLM`` uses ``streamGenerateContent?alt=sse`` over httpx so the
turn loop can start speaking before the JSON assessment is complete. The
transport is injectable (``client``), which is how the tests run without a key.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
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
        enable_context_cache: bool | None = None,
        cache_ttl_seconds: int = 900,
    ):
        self._api_key = api_key
        self._model = model
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout)
        self._max_output_tokens = max_output_tokens
        if enable_context_cache is None:
            enable_context_cache = (
                os.environ.get("AGENT_GEMINI_CONTEXT_CACHE", "true").strip().lower()
                not in ("0", "false", "no", "off")
            )
        self._enable_context_cache = bool(enable_context_cache)
        self._cache_ttl_seconds = max(60, int(cache_ttl_seconds))
        self._context_caches: dict[str, str] = {}
        self._cache_tasks: set = set()
        self._thinking_rejected = False
        self.last_usage: dict | None = None

    def _url(self) -> str:
        # Key stays in the URL for Gemini's API; never logged by this module.
        return f"{GEMINI_BASE}/models/{self._model}:streamGenerateContent?alt=sse&key={self._api_key}"

    async def _ensure_cached_content(self, system: str) -> str | None:
        """Create or reuse a Gemini explicit context cache when system prompt is large enough."""
        if not self._enable_context_cache or not self._api_key:
            return None
        # Gemini explicit context caching requires substantial static context (~>= 4096 chars)
        if len(system or "") < 4096:
            return None
        digest = hashlib.sha256(f"{self._model}:{system}".encode("utf-8")).hexdigest()
        existing = self._context_caches.get(digest)
        if existing:
            return existing
        try:
            resp = await self._client.post(
                f"{GEMINI_BASE}/cachedContents?key={self._api_key}",
                json={
                    "model": f"models/{self._model}",
                    "systemInstruction": {"parts": [{"text": system}]},
                    "ttl": f"{self._cache_ttl_seconds}s",
                },
            )
            if resp.status_code < 300:
                name = str((resp.json() or {}).get("name") or "").strip()
                if name:
                    self._context_caches[digest] = name
                    return name
        except Exception:
            pass
        return None

    @staticmethod
    def _body(
        system: str,
        user: str,
        max_tokens: int,
        *,
        cached_content: str | None = None,
        thinking_budget: int | None = None,
    ) -> dict:
        generation_config: dict = {
            "temperature": 0.3,
            "maxOutputTokens": max_tokens,
            "responseMimeType": "application/json",
        }
        if thinking_budget is not None:
            # Spoken replies do not need hidden reasoning: thinking only adds
            # 1-4 s of TTFT on models that enable it by default.
            generation_config["thinkingConfig"] = {"thinkingBudget": int(thinking_budget)}
        body: dict = {
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": generation_config,
        }
        if cached_content:
            body["cachedContent"] = cached_content
        else:
            body["system_instruction"] = {"parts": [{"text": system}]}
        return body

    def _thinking_budget(self) -> int | None:
        """Thinking budget for spoken replies, gated by an explicit capability list.

        Optional provider params follow the same rule as OpenAI's
        ``reasoning_effort`` or Anthropic's ``thinking``: only send them to
        models verified to support them. ``AGENT_GEMINI_THINKING_MODELS`` is a
        comma-separated prefix list (default: gemini-2.5-flash, verified); a
        400/404 response permanently disables it for this process as a safety
        net when the list goes stale. ``AGENT_GEMINI_THINKING_BUDGET=-1``
        restores the provider default.
        """
        if self._thinking_rejected:
            return None
        model = str(self._model or "").lower()
        configured = os.environ.get(
            "AGENT_GEMINI_THINKING_MODELS", "gemini-2.5-flash"
        ) or ""
        prefixes = tuple(p.strip().lower() for p in configured.split(",") if p.strip())
        if not prefixes or not any(model.startswith(p) for p in prefixes):
            return None
        raw = (os.environ.get("AGENT_GEMINI_THINKING_BUDGET") or "0").strip()
        try:
            value = int(raw)
        except ValueError:
            return 0
        return None if value < 0 else value

    def _cache_digest(self, system: str) -> str:
        return hashlib.sha256(f"{self._model}:{system}".encode("utf-8")).hexdigest()

    def _existing_cache(self, system: str) -> str | None:
        if not self._enable_context_cache:
            return None
        return self._context_caches.get(self._cache_digest(system))

    def _schedule_cache_creation(self, system: str) -> None:
        """Warm the explicit context cache without blocking this turn."""
        if not self._enable_context_cache or len(system or "") < 4096:
            return
        digest = self._cache_digest(system)
        if digest in self._context_caches or any(t.get_name() == digest for t in self._cache_tasks):
            return
        task = asyncio.create_task(self._ensure_cached_content(system), name=digest)
        self._cache_tasks.add(task)

        def _done(t) -> None:
            self._cache_tasks.discard(t)
            try:
                t.exception()
            except BaseException:
                pass

        task.add_done_callback(_done)

    async def stream(self, system: str, user: str) -> AsyncIterator[str]:
        self.last_usage = None
        # Never block the first token on cache creation: reuse an existing
        # cache and warm a new one in the background for the next turns.
        cached_name = self._existing_cache(system)
        if cached_name is None:
            self._schedule_cache_creation(system)
        timeout = httpx.Timeout(float(os.environ.get("AGENT_LLM_TIMEOUT_SEC", "4") or 4))
        produced = False
        for attempt in range(2):
            thinking = None if attempt else self._thinking_budget()
            try:
                async with self._client.stream(
                    "POST",
                    self._url(),
                    json=self._body(
                        system, user, self._max_output_tokens,
                        cached_content=cached_name,
                        thinking_budget=thinking,
                    ),
                    # Bounded per-attempt timeout: a stalled provider must not hold the
                    # turn for the client's full 30 s default. RoutingLLM retries the
                    # routine model once when nothing was produced.
                    timeout=timeout,
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        for payload in parse_sse_events([line]):
                            usage = parse_usage_metadata(payload)
                            if usage is not None:
                                self.last_usage = usage
                            text = extract_gemini_text(payload)
                            if text:
                                produced = True
                                yield text
                return
            except httpx.HTTPStatusError as exc:
                # A model that rejects thinkingConfig must still work: retry once
                # without it and remember that for this process.
                if (
                    attempt == 0
                    and thinking is not None
                    and not produced
                    and exc.response.status_code in (400, 404)
                ):
                    self._thinking_rejected = True
                    continue
                raise

    async def complete(self, system: str, user: str) -> str:
        return "".join([chunk async for chunk in self.stream(system, user)])

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
