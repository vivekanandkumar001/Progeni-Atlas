"""Production tool handlers for the interviewer agent.

Bridges the in-loop ``ToolDispatcher`` to the Flask internal agent API
(``app/interview/agent_routes.py``). One turn is committed exactly once:
``score_turn`` buffers the assessment, and the terminal tool
(``probe`` / ``next_question`` / ``end_interview``) posts it with an
idempotency key. The agent never writes interview state directly.

Env:
    AGENT_INTERNAL_API_URL   Flask base URL (default http://127.0.0.1:8406)
    AGENT_SERVICE_TOKEN      shared secret for X-Agent-Service-Token
"""
from __future__ import annotations

import os

import httpx

from agent_runtime.tools import ProbeArgs, ScoreTurnArgs, ToolDispatcher, ToolError


class AgentToolHandlers:
    def __init__(
        self,
        session_id: str,
        *,
        base_url: str | None = None,
        service_token: str | None = None,
        client=None,
    ) -> None:
        self.session_id = str(session_id)
        self.base_url = (
            base_url
            or os.environ.get("AGENT_INTERNAL_API_URL")
            or "http://127.0.0.1:8406"
        ).rstrip("/")
        self._token = (
            str(service_token)
            if service_token is not None
            else (os.environ.get("AGENT_SERVICE_TOKEN") or "").strip()
        )
        self._client = client
        self._owns_client = client is None
        self._loop = None
        self._buffer: dict = {}

    def attach(self, loop) -> None:
        """Bind the voice loop (needs its live question/transcript/turn id)."""
        self._loop = loop

    def dispatcher(self) -> ToolDispatcher:
        return ToolDispatcher({
            "score_turn": self.score_turn,
            "probe": self.probe,
            "next_question": self.next_question,
            "end_interview": self.end_interview,
            "record_proctoring": self.record_proctoring,
        })

    # ------------------------------------------------------------------ #
    # HTTP
    # ------------------------------------------------------------------ #
    async def _post(self, path: str, payload: dict) -> dict:
        if not self._token:
            raise ToolError("not_configured", "AGENT_SERVICE_TOKEN is not set")
        client = self._client or httpx.AsyncClient(timeout=10.0)
        response = None
        try:
            for attempt in range(2):
                try:
                    response = await client.post(
                        f"{self.base_url}{path}",
                        json=payload,
                        headers={"X-Agent-Service-Token": self._token},
                    )
                except httpx.HTTPError as exc:
                    if attempt == 0:
                        continue
                    raise ToolError("transport_error", str(exc)) from exc
                if response.status_code >= 500 and attempt == 0:
                    continue
                break
        finally:
            if self._owns_client:
                await client.aclose()

        status = int(getattr(response, "status_code", 0) or 0)
        if status >= 400:
            text = str(getattr(response, "text", "") or "")[:200]
            raise ToolError("http_error", f"{path}: {status} {text}")
        try:
            return response.json()
        except Exception:
            return {}

    # ------------------------------------------------------------------ #
    # Tools
    # ------------------------------------------------------------------ #
    async def score_turn(self, args: ScoreTurnArgs) -> dict:
        """Buffer only: the terminal tool performs the single commit."""
        self._buffer = {
            "intent": args.intent,
            "scores": {
                "relevance": args.relevance,
                "depth": args.depth,
                "correctness": args.correctness,
            },
            "notes": args.notes,
            "missing_concepts": args.missing_concepts,
            "red_flags": args.red_flags,
            "decision": str(args.decision or "PASS").upper(),
            "interviewer_line": args.interviewer_line,
        }
        return {"buffered": True}

    async def probe(self, args: ProbeArgs) -> dict:
        return await self._commit(
            decision="PROBE_FURTHER",
            probe={
                "question": args.question,
                "dimension": args.dimension,
                "anchored_on": args.anchored_on,
                "rationale": args.rationale,
            },
        )

    async def next_question(self, args) -> dict:
        # A clarification is not a turn: keep the same question and just speak
        # the rephrased line (the legacy route does the same).
        if str(self._buffer.get("decision") or "").upper() == "CLARIFY":
            self._buffer = {}
            return {"skipped": "clarification"}
        return await self._commit(
            decision=str(self._buffer.get("decision") or "PASS"),
            next_question_text=args.bridged_text,
        )

    async def end_interview(self, args) -> dict:
        return await self._commit(
            decision=str(self._buffer.get("decision") or "PASS"),
            finished=True,
        )

    async def record_proctoring(self, args) -> dict:
        result = await self._post(
            f"/api/internal/agent/proctoring/{self.session_id}",
            {
                "event_type": args.event_type,
                "severity": args.severity,
                "detail": args.detail,
                "ts_ms": args.ts_ms,
            },
        )
        return {
            "warningCount": int(result.get("warningCount") or 0),
            "flagged": bool(result.get("flagged")),
        }

    async def _commit(
        self,
        *,
        decision: str,
        probe: dict | None = None,
        next_question_text: str | None = None,
        finished: bool = False,
    ) -> dict:
        loop = self._loop
        if loop is None:
            raise ToolError("not_attached", "voice loop is not attached")
        turn = loop.turn
        # Persist the per-turn latency marks (endpoint, STT, LLM TTFT, TTS TTFB)
        # with the commit so the backend can track real p50/p95 instead of
        # losing them with the WebSocket event.
        metrics_summary: dict = {}
        try:
            metrics = getattr(turn, "metrics", None)
            if metrics is not None:
                metrics_summary = metrics.summary()
        except Exception:
            metrics_summary = {}
        payload = {
            "question_id": turn.question_id,
            "answer": turn.transcript,
            **self._buffer,
            "decision": decision,
            "probe": probe,
            "next_question_text": next_question_text,
            "finished": bool(finished),
            "telemetry": metrics_summary,
            "model_used": str(getattr(loop, "_routing_model", "") or ""),
            "idempotency_key": f"agent:{self.session_id}:turn:{turn.turn_id}:commit",
        }
        self._buffer = {}
        result = await self._post(
            f"/api/internal/agent/turn/{self.session_id}", payload
        )
        return {
            "committed": True,
            "finished": bool(result.get("finished")),
            "outcome": result.get("outcome"),
        }
