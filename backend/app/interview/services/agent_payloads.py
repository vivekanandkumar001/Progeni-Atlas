"""Typed boundary for what the realtime agent commits through the internal API.

The session document stays schemaless Mongo, but every turn commit is checked
against these models first. That matters most for the fields the route branches
on with ``isinstance`` checks: an agent bug that sends ``scores`` as a list used
to be silently treated as "no scores" (the turn lost its evidence); now it is a
400 at the boundary.

Deliberately permissive about VALUES (``extra="allow"``, no range or enum
checks): this boundary catches shape drift, it must never reject a payload the
route accepted before.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TurnScores(BaseModel):
    """The three raw turn dimensions; unknown keys are preserved."""

    model_config = ConfigDict(extra="allow")

    relevance: float | None = None
    depth: float | None = None
    correctness: float | None = None


class ProbePayload(BaseModel):
    """An anchored follow-up probe; unknown keys are preserved."""

    model_config = ConfigDict(extra="allow")

    id: str | None = None
    question: str = ""
    dimension: str = "depth"
    anchored_on: str = ""
    rationale: str = ""


class AgentTurnPayload(BaseModel):
    """Shape-checked subset of POST /api/internal/agent/turn/<session_id>.

    Only the container types the route relies on are validated; everything else
    is ignored so the agent can add fields without a backend release.
    """

    model_config = ConfigDict(extra="ignore")

    scores: TurnScores | None = None
    probe: ProbePayload | None = None
    missing_concepts: list[Any] = Field(default_factory=list)
    red_flags: list[Any] = Field(default_factory=list)
    telemetry: dict[str, Any] | None = None
    model_used: str | None = None
