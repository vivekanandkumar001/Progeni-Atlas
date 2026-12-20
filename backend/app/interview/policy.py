"""
Progeni Atlas — Interviewer Policy
===================================
Single source of truth for how the AI interviewer behaves during a live
technical interview.

The policy turns a candidate turn into one structured decision:

    intent        -> answer | clarification | off_topic | insufficient
    scores        -> relevance / depth / correctness (0-10)
    decision      -> PASS | PROBE_FURTHER | SWITCH_TOPIC | CLARIFY
    interviewer   -> one natural, spoken line (never a template)
    follow_up     -> at most ONE probe that investigates the answer

Rules enforced here (and mirrored in the prompt):

 1. Never teach the candidate the answer.
 2. Never reveal a hint that effectively solves the question.
 3. Never behave like a general-purpose chatbot during an interview.
 4. Understand the context of the current question before responding.
 5. Clarify ambiguous wording without changing the expected answer.
 6. Follow-up questions come from the candidate's actual answer and the
    job's evaluation criteria.
 7. No random follow-ups just to keep the conversation going.
 8. Natural human interviewer language, never repetitive AI templates.
 9. Never penalise a genuine clarification request.
10. Keep the interview on track while allowing natural interaction.

A follow-up is NOT another question. It must investigate the depth, accuracy,
reasoning or practical experience behind the answer that was just given.
The guard rails below reject any generated probe that restates the question,
duplicates an earlier question, or leaks a hint.

If the LLM is unavailable the deterministic fallback never invents a
follow-up; it acknowledges the answer neutrally and lets the interview
continue on its prepared track.
"""

from __future__ import annotations

import logging

from app.services import llm_service
from core.text_utils import head_tail
from app.interview.core.persona import INTERVIEWER_NAME, INTERVIEWER_TITLE
from app.interview.core.rules import (
    _RULES_BLOCK,
    interviewer_system_prompt,
    question_authoring_rules,
)
from app.interview.core.schemas import (
    FOLLOW_UP_DIMENSIONS,
    MAX_FOLLOW_UP_WORDS,
    MAX_INTERVIEWER_LINE_CHARS,
    MIN_FOLLOW_UP_WORDS,
    VALID_DECISIONS,
    VALID_INTENTS,
    FollowUpProbe,
    TurnAssessment,
    _clean_interviewer_line,
    _clean_text,
    _contains_hint,
    _parse_assessment,
    _reveals_unanswered_concept,
    _string_list,
    _to_float,
    _validate_follow_up,
    default_acknowledgement,
    default_clarification_line,
    is_clarification_request,
)

logger = logging.getLogger("progeni_atlas.interviewer_policy")

# --------------------------------------------------------------------------- #
# Budgets
# --------------------------------------------------------------------------- #

MAX_FOLLOW_UPS_PER_QUESTION = 1
MAX_CLARIFICATIONS_PER_QUESTION = 2


# --------------------------------------------------------------------------- #
# Assessment
# --------------------------------------------------------------------------- #

def _build_user_message(
    *,
    question: str,
    expected_concepts: list[str],
    answer: str,
    code: str | None = None,
    code_language: str | None = None,
    job_title: str | None,
    job_description: str | None,
    candidate_name: str,
    stage: str | None,
    turn_index: int,
    is_follow_up: bool,
    follow_up_allowed: bool,
    asked_questions: list[str],
    recent_turns: list[dict],
    clarifications_used: int,
    interview_level: str | None = None,
    bridge_context: dict | None = None,
    language: str | None = None,
) -> str:
    parts = [
        f"Candidate: {candidate_name}",
        f"Target role: {job_title or 'unspecified engineering role'}",
    ]
    if interview_level:
        parts.append(f"Bar for this assessment: {interview_level} engineer. Score against THAT bar — not against principal/staff, not against an intern.")
    if job_description:
        parts.append(f"Job description (for evaluation criteria only):\n{job_description[:1200]}")
    parts.append(f"Interview stage: {stage or 'technical'}")
    if language and str(language).lower() not in ("en", "english"):
        parts.append(
            f"Candidate language: {language}. Mirror it naturally (Hinglish is fine); keep json keys in English."
        )
    parts.append(f"Turn: {turn_index}{' (follow-up)' if is_follow_up else ''}")
    parts.append(f"ACTIVE QUESTION:\n{question}")
    if expected_concepts:
        parts.append(
            "Expected concepts (grading only — never reveal, hint at, or list these): "
            + ", ".join(expected_concepts[:8])
        )
    if asked_questions:
        parts.append("Questions already asked (never repeat them):\n- " + "\n- ".join(asked_questions[-5:]))
    if recent_turns:
        recent = [
            f"Q: {_clean_text(turn.get('question'))[:160]}\nA: {_clean_text(turn.get('answer'))[:300]}"
            for turn in recent_turns[-3:]
            if turn.get("question")
        ]
        if recent:
            parts.append("Recent turns:\n" + "\n\n".join(recent))
    parts.append(f"Clarifications already requested on this question: {clarifications_used}")
    parts.append(
        "A follow-up is allowed on this turn."
        if follow_up_allowed
        else "Do NOT propose a follow-up on this turn; the follow-up budget is used up."
    )
    if code and code.strip():
        parts.append(
            f"CANDIDATE'S CURRENT CODE IN IDE ({code_language or 'code'}):\n```{code_language or ''}\n{head_tail(code, 3500)}\n```"
        )
    if bridge_context and isinstance(bridge_context, dict):
        planned = str(bridge_context.get("planned_focus") or "").strip()
        stage = str(bridge_context.get("next_stage") or "").strip()
        if planned:
            parts.append(
                "NEXT TOPIC the conversation will likely move to (for your bridged_next_question only — do NOT score the candidate on it, and do not ask it if they chose CLARIFY or are PROBE_FURTHER):\n"
                + f"Stage: {stage}\nPlanned focus: {planned}\n\n"
                "Write bridged_next_question as one natural spoken sentence (under 38 words, no stage/step/number wording) that smoothly bridges from what the candidate just said into this topic."
            )
    # 2,000 chars is enough evidence for a probe anchor; the full answer stays
    # in Mongo history. Longer prompts cost tokens on every single turn.
    parts.append(f"CANDIDATE'S LATEST MESSAGE:\n{head_tail(answer, 2000)}")
    return "\n\n".join(parts)


def assess_turn(
    *,
    question: str,
    answer: str,
    code: str | None = None,
    code_language: str | None = None,
    expected_concepts: list[str] | None = None,
    job_title: str | None = None,
    job_description: str | None = None,
    candidate_name: str = "the candidate",
    stage: str | None = None,
    turn_index: int = 1,
    is_follow_up: bool = False,
    follow_up_allowed: bool = True,
    asked_questions: list[str] | None = None,
    recent_turns: list[dict] | None = None,
    recent_lines: list[str] | None = None,
    clarifications_used: int = 0,
    interview_level: str | None = None,
    bridge_context: dict | None = None,
) -> TurnAssessment:
    """Assess one candidate turn with the LLM, falling back deterministically."""
    expected = [str(item) for item in (expected_concepts or []) if str(item).strip()]
    asked = [str(item) for item in (asked_questions or []) if str(item).strip()]
    recent = recent_turns or []
    lines = recent_lines or []

    system = interviewer_system_prompt(job_title=job_title, candidate_name=candidate_name, include_bridge=bool(bridge_context))
    user = _build_user_message(
        question=question,
        expected_concepts=expected,
        answer=answer,
        code=code,
        code_language=code_language,
        job_title=job_title,
        job_description=job_description,
        candidate_name=candidate_name,
        stage=stage,
        turn_index=turn_index,
        is_follow_up=is_follow_up,
        follow_up_allowed=follow_up_allowed,
        asked_questions=asked,
        recent_turns=recent,
        clarifications_used=clarifications_used,
        interview_level=interview_level,
        bridge_context=bridge_context,
    )

    try:
        llm_service.set_operation("interviewer")
        content, model_used = llm_service._chat(system, user, temperature=0.2)
        payload = llm_service._json_from(content)
        return _parse_assessment(
            payload,
            question=question,
            answer=answer,
            asked_questions=asked,
            recent_lines=lines,
            follow_up_allowed=follow_up_allowed,
            expected_concepts=expected,
            model_used=model_used,
        )
    except Exception as exc:  # noqa: BLE001 - provider failures must degrade, never break the turn
        logger.warning("Interviewer policy LLM call failed (%s); using deterministic fallback", exc)
        return fallback_assessment(
            question=question,
            answer=answer,
            expected_concepts=expected,
            recent_lines=lines,
        )


def answer_candidate_question(
    *,
    question: str,
    job_title: str | None,
    company_name: str | None = None,
    job_description: str | None = None,
    recent_lines: list[str] | None = None,
    candidate_name: str = "the candidate",
) -> TurnAssessment:
    """The candidate asked US a question. Answer it like a human interviewer.

    Honest by construction: only facts present in (job_title, company_name,
    job_description) plus universally-true statements about THIS process.
    Anything else is "I'd rather confirm that than guess — the team will
    follow up." Never fabricate people, salaries, or policies.
    """
    facts = [f"Role: {job_title or 'this position'}"]
    if company_name:
        facts.append(f"Company: {company_name}")
    if job_description:
        facts.append(f"Job description (the only source of role truth):\n{job_description[:1500]}")
    facts.append(
        "Process facts you may state: this AI conversation is the first screen; "
        "a human from the hiring team reviews the evidence afterwards; candidates "
        "hear back within a few business days; compensation is benchmarked and "
        "discussed at offer stage with the People team."
    )
    system = (
        f"You are {INTERVIEWER_NAME}, {INTERVIEWER_TITLE}. "
        "The candidate just asked you a question. Answer it warmly, specifically, and briefly (under 70 words), "
        "using ONLY the facts below. If the facts do not contain the answer, say so plainly and promise a follow-up — never invent. "
        "No markdown. Speak aloud. Do not gush or hedge more than once.\n\n"
        + "\n\n".join(facts)
    )
    user = f"Candidate ({candidate_name}) asked:\n{_clean_text(question)[:600]}"

    try:
        llm_service.set_operation("candidate_qa")
        content, model_used = llm_service._chat(system, user, temperature=0.4, max_tokens=220)
        line = _clean_interviewer_line(
            content,
            question="",
            recent_lines=recent_lines or [],
            allow_question=False,
            answer=question,
            expected_concepts=[],
        )
    except Exception as exc:
        logger.warning("Candidate Q&A LLM call failed (%s); using honest fallback", exc)
        line = ""

    if not line:
        # Deterministic honest fallback, zero fabrication risk
        lowered = _clean_text(question).lower()
        if any(k in lowered for k in ("salary", "compensation", "pay", "ctc", "offer")):
            line = "Honestly, comp here is benchmarked and discussed at the offer stage with our People team — I can't quote a number today, but I can tell you it's reviewed against the market."
        elif any(k in lowered for k in ("remote", "location", "office", "hybrid", "wfh")):
            line = "I'd rather not guess and get it wrong — the recruiter has the exact location and flexibility policy, and I'll make sure they cover it whenever we connect."
        elif any(k in lowered for k in ("team", "size", "who", "manager")):
            line = "You'd be working with a focused product team — I don't want to invent names and sizes for you. The hiring manager can walk you through the org in the follow-up."
        elif any(k in lowered for k in ("stack", "tech", "tools", "language", "framework")):
            line = "The tech is laid out in the job description — and the team cares more about how you think than whether you've memorized our exact stack."
        elif any(k in lowered for k in ("next", "process", "after", "timeline", "happen")):
            line = "After this, a human from the team reviews everything and reaches out within a few business days — either way, you'll hear from us. That's my commitment."
        else:
            line = "That's a fair question — I'd rather confirm it for you than guess. I'll make sure the team covers it in the follow-up, I promise it won't get lost."

    return TurnAssessment(
        intent="answer",
        decision="PASS",
        interviewer_line=line,
        notes=f"Candidate question answered by AI hiring lead from role facts. Question: {_clean_text(question)[:240]}",
        model_used="candidate-qa",
        unscored=True,
    )


def fallback_assessment(
    *,
    question: str,
    answer: str,
    expected_concepts: list[str] | None = None,
    recent_lines: list[str] | None = None,
) -> TurnAssessment:
    """Heuristic assessment used when no LLM is reachable.

    Never proposes a follow-up: without a model we cannot anchor a probe on the
    candidate's answer, and rule 7 forbids random ones.
    """
    expected = [str(item) for item in (expected_concepts or []) if str(item).strip()]
    cleaned = _clean_text(answer)

    if is_clarification_request(cleaned):
        return TurnAssessment(
            intent="clarification",
            decision="CLARIFY",
            interviewer_line=default_clarification_line(question),
        )

    words = cleaned.split()
    if len(words) < 3:
        return TurnAssessment(
            intent="insufficient",
            relevance=1.0,
            depth=1.0,
            correctness=1.0,
            notes="Candidate provided no substantive technical response.",
            missing_concepts=expected,
            decision="SWITCH_TOPIC",
            interviewer_line=default_acknowledgement(cleaned, recent_lines),
        )

    lowered = cleaned.lower()
    matched = [concept for concept in expected if concept.lower() in lowered]
    match_ratio = len(matched) / max(1, len(expected)) if expected else 0.5

    # Concept coverage is the only evidence the heuristic actually has.
    # Length and fluency are deliberately ignored - verbosity is a known
    # LLM-judge bias and must not sneak in through the fallback - and scores
    # are capped at 7.0 so a degraded judge can never mint a strong-hire signal.
    coverage = match_ratio if expected else 0.0
    relevance = round(min(7.0, 4.0 + coverage * 3.0), 1)
    depth = round(min(6.5, 3.5 + coverage * 3.0), 1)
    correctness = round(min(7.0, 4.0 + coverage * 3.0), 1)

    return TurnAssessment(
        intent="answer",
        relevance=relevance,
        depth=depth,
        correctness=correctness,
        notes=(
            "Heuristic assessment (LLM unavailable) - low-confidence scores, flagged for "
            "human review. Concepts covered: "
            + (", ".join(matched[:3]) if matched else "none of the expected concepts")
        ),
        missing_concepts=[concept for concept in expected if concept not in matched],
        decision="PASS",
        interviewer_line=default_acknowledgement(cleaned, recent_lines),
        degraded=True,
    )


def insufficient_assessment(answer: str, *, recent_lines: list[str] | None = None) -> TurnAssessment:
    """Explicit no-answer / timeout result.

    A timeout is an absence of evidence, not a 1/10 answer. It is never scored,
    never counted as an answered turn and never used as a hiring signal.
    """
    return TurnAssessment(
        intent="insufficient",
        relevance=0.0,
        depth=0.0,
        correctness=0.0,
        notes="No substantive response was recorded; this turn is not assessed.",
        decision="SWITCH_TOPIC",
        interviewer_line=default_acknowledgement(answer, recent_lines),
        degraded=True,
        unscored=True,
    )
