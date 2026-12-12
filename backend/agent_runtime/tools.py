"""In-loop tools for the interviewer agent.

One streaming assessment produces a deterministic tool sequence:

    score_turn (always)
    probe        (only PROBE_FURTHER + budget + a valid anchored probe)
    next_question (only when advancing and not the last turn)
    end_interview (only after the last turn)

Arguments are validated with pydantic before any handler runs, and each call
carries an idempotency key so a retried turn never executes twice.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, Field, ValidationError


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ScoreTurnArgs(BaseModel):
    turn_id: int = Field(ge=1)
    intent: str = "answer"
    relevance: float = Field(default=0.0, ge=0, le=10)
    depth: float = Field(default=0.0, ge=0, le=10)
    correctness: float = Field(default=0.0, ge=0, le=10)
    notes: str = ""
    missing_concepts: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    decision: str = "PASS"
    interviewer_line: str = ""


class NextQuestionArgs(BaseModel):
    turn_id: int = Field(ge=1)
    next_turn_index: int = Field(ge=1)
    bridged_text: str | None = None


class ProbeArgs(BaseModel):
    turn_id: int = Field(ge=1)
    question: str = Field(min_length=5)
    dimension: str = "depth"
    anchored_on: str = ""
    rationale: str = ""


class RecordProctoringArgs(BaseModel):
    event_type: str
    severity: str = "low"
    detail: str = ""
    ts_ms: int = 0


class EndInterviewArgs(BaseModel):
    turn_id: int = Field(ge=1)
    reason: str = "completed"


TOOL_MODELS: dict[str, type[BaseModel]] = {
    "score_turn": ScoreTurnArgs,
    "next_question": NextQuestionArgs,
    "probe": ProbeArgs,
    "record_proctoring": RecordProctoringArgs,
    "end_interview": EndInterviewArgs,
}


@dataclass
class ToolResult:
    ok: bool
    name: str
    detail: dict = field(default_factory=dict)
    error: str | None = None
    cached: bool = False


def parse_arguments(name: str, raw: dict) -> BaseModel:
    model = TOOL_MODELS.get(name)
    if model is None:
        raise ToolError("unknown_tool", f"unknown tool: {name}")
    try:
        return model.model_validate(raw or {})
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ToolError("invalid_args", f"{name}.{first['loc'][0]}: {first['msg']}") from exc


def stable_key(*parts: Any) -> str:
    digest = hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).hexdigest()
    return digest[:32]


Handler = Callable[[BaseModel], Awaitable[dict]]


class ToolDispatcher:
    """Validate, execute and memoise tool calls for one session."""

    def __init__(self, handlers: dict[str, Handler] | None = None) -> None:
        self._handlers = dict(handlers or {})
        self._executed: dict[str, ToolResult] = {}

    def register(self, name: str, handler: Handler) -> None:
        if name not in TOOL_MODELS:
            raise ToolError("unknown_tool", f"cannot register unknown tool: {name}")
        self._handlers[name] = handler

    async def dispatch(self, name: str, raw: dict, *, idempotency_key: str | None = None) -> ToolResult:
        if idempotency_key and idempotency_key in self._executed:
            cached = self._executed[idempotency_key]
            return ToolResult(
                ok=cached.ok, name=cached.name, detail=dict(cached.detail),
                error=cached.error, cached=True,
            )
        try:
            args = parse_arguments(name, raw)
        except ToolError as exc:
            return ToolResult(ok=False, name=name, error=f"{exc.code}: {exc.message}")
        handler = self._handlers.get(name)
        if handler is None:
            return ToolResult(ok=False, name=name, error="no_handler")
        try:
            detail = await handler(args)
            result = ToolResult(ok=True, name=name, detail=detail or {})
        except ToolError as exc:
            result = ToolResult(ok=False, name=name, error=f"{exc.code}: {exc.message}")
        except Exception as exc:  # a tool failure must never kill the turn
            result = ToolResult(ok=False, name=name, error=str(exc))
        if idempotency_key:
            self._executed[idempotency_key] = result
        return result


def decide_tool_calls(
    assessment: dict,
    *,
    turn_id: int,
    next_turn_index: int,
    is_last_turn: bool,
    probe_allowed: bool,
) -> list[tuple[str, dict]]:
    """Map one parsed assessment to the deterministic tool sequence."""
    calls: list[tuple[str, dict]] = [(
        "score_turn",
        {
            "turn_id": turn_id,
            "intent": assessment.get("intent") or "answer",
            "relevance": assessment.get("relevance") or 0,
            "depth": assessment.get("depth") or 0,
            "correctness": assessment.get("correctness") or 0,
            "notes": assessment.get("notes") or "",
            "missing_concepts": assessment.get("missing_concepts") or [],
            "red_flags": assessment.get("red_flags") or [],
            "decision": assessment.get("decision") or "PASS",
            "interviewer_line": assessment.get("interviewer_line") or "",
        },
    )]
    follow_up = assessment.get("follow_up")
    if (
        str(assessment.get("decision") or "").upper() == "PROBE_FURTHER"
        and probe_allowed
        and isinstance(follow_up, dict)
        and str(follow_up.get("question") or "").strip()
    ):
        calls.append((
            "probe",
            {
                "turn_id": turn_id,
                "question": str(follow_up.get("question") or "").strip(),
                "dimension": follow_up.get("dimension") or "depth",
                "anchored_on": follow_up.get("anchored_on") or "",
                "rationale": follow_up.get("rationale") or "",
            },
        ))
        return calls
    if is_last_turn:
        calls.append(("end_interview", {"turn_id": turn_id, "reason": "completed"}))
    else:
        calls.append((
            "next_question",
            {
                "turn_id": turn_id,
                "next_turn_index": next_turn_index,
                "bridged_text": assessment.get("bridged_next_question") or None,
            },
        ))
    return calls
