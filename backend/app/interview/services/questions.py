"""Interview question generation and conversational bridging.

Extracted from ``app/interview/routes.py`` (Stage 2 of the routes split) so the
HTTP layer and the agent runtime share one implementation.
"""
from __future__ import annotations

import json

from app.interview.core.persona import INTERVIEWER_NAME, INTERVIEWER_TITLE, INTERVIEWER_STYLE
from core.context import get_current_candidate


def generate_dynamic_session_questions(session_id: str, session_doc: dict | None, req=None) -> list[dict]:
    """Build the interview arc: warm open ? rapport ? technical core (—2) ?
    behavioral ? candidate questions. Role/level-aware; never four identical
    distributed-systems prompts for every hire."""
    import app.interview.core.arc as arc

    user, resume_doc, skills = get_current_candidate(req)
    cand_name = (session_doc and (session_doc.get("candidate_name") or session_doc.get("full_name"))) or (user and (user.get("full_name") or user.get("name"))) or "Candidate"
    job_title = (session_doc and (session_doc.get("job_title") or session_doc.get("role_title"))) or (session_doc and session_doc.get("config", {}).get("job_role")) or "Software Systems Engineer"
    job_desc = (session_doc and session_doc.get("config", {}).get("job_description")) or (session_doc and session_doc.get("job_description")) or ""
    resume_text = (resume_doc and (resume_doc.get("raw_text") or resume_doc.get("extracted_text"))) or ""
    seniority = (session_doc and session_doc.get("config", {}).get("experience_level")) or "Mid"
    level = arc.starting_level(seniority)
    level_label = arc.difficulty_label(level)

    # Step 1: LLM-synthesized arc (single call). Falls back to curated templates.
    try:
        from app.interview import policy as interviewer_policy
        from app.services import llm_service
        sys_msg = (
            f"You are {INTERVIEWER_NAME}, a warm, experienced {INTERVIEWER_TITLE}. "
            "Generate the PHASES of a genuinely human 1-on-1 video interview that, as a whole, feels like an authentic conversation — not a quiz. "
            "Output ONLY a valid JSON array of exactly 6 question objects, no preamble, no markdown fences. "
            "Every line must sound like something spoken aloud by a real person — collegial, specific, never textbook. "
            f"The bar for this candidate: {level_label} engineer. Do not ask staff-level ambiguity or trade-off puzzles of a junior, and do not bore a staff engineer with trivia. "
            "Turn 1 must open warmly (greet by name, mention something specific from their resume if given) and invite a short self-intro. "
            "Turn 2 must probe ONE project they actually worked on — not a generic architecture exam. "
            "Turns 3 and 4 are the technical core, anchored in the target role and the candidate's verified skills — for a frontend role they are frontend, for infra they are infra. "
            "Turn 5 is one behavioral STAR story (conflict, failure, disagreement, or ambiguity — pick what fits the JD). "
            "Turn 6 invites the candidate's own questions for you. "
            "Keep each under 45 words. "
            + interviewer_policy.question_authoring_rules()
        )
        user_msg = f"""Target Role: {job_title}
Candidate Name: {cand_name}
Seniority bar: {level_label}
Verified Technical Skills: {', '.join(skills[:8]) if skills else 'general software engineering'}
Job Description Snippet: {job_desc[:900] if job_desc else 'Not provided — infer reasonable scope for the role.'}
Resume Context: {resume_text[:800] if resume_text else 'None provided'}

Generate exactly 6 turns with these phases (use these exact "stage" values):
1. stage "warm_open": Warm greeting + invite a two-minute intro. Reference the candidate's name.
2. stage "rapport": Probe the single most interesting project on their resume/JD for this role.
3. stage "technical_core": First deep probe — anchored in their verified skills and the JD's real domain (NOT always "distributed systems at 50k users").
4. stage "technical_core": Second probe — a different dimension (correctness of approach, trade-offs, or a failure mode in their described work).
5. stage "behavioral": One STAR prompt — conflict/failure/disagreement/ambiguity, whichever the JD signals.
6. stage "candidate_questions": Invite THEIR questions about the role, team, or how we work.

JSON format:
[
  {{"turn_index": 1, "stage": "warm_open", "prompt_text": "...", "expected_concepts": []}},
  {{"turn_index": 2, "stage": "rapport", "prompt_text": "...", "expected_concepts": ["..."]}},
  {{"turn_index": 3, "stage": "technical_core", "prompt_text": "...", "expected_concepts": ["...", "..."]}},
  {{"turn_index": 4, "stage": "technical_core", "prompt_text": "...", "expected_concepts": ["...", "..."]}},
  {{"turn_index": 5, "stage": "behavioral", "prompt_text": "...", "expected_concepts": ["ownership", "reflection"]}},
  {{"turn_index": 6, "stage": "candidate_questions", "prompt_text": "...", "expected_concepts": []}}
]"""
        raw_resp = llm_service.call_llm(user_msg, system=sys_msg, temperature=0.4)
        parsed = None
        try:
            parsed = llm_service._json_from(raw_resp) if hasattr(llm_service, "_json_from") else json.loads(raw_resp)
        except Exception:
            clean_str = raw_resp.strip()
            if "[" in clean_str and "]" in clean_str:
                s_idx, e_idx = clean_str.find("["), clean_str.rfind("]")
                parsed = json.loads(clean_str[s_idx:e_idx + 1])

        if isinstance(parsed, dict):
            for k in ["questions", "interview_questions", "turns", "items", "data"]:
                if k in parsed and isinstance(parsed[k], list):
                    parsed = parsed[k]
                    break

        if isinstance(parsed, list):
            by_stage: dict[str, dict] = {}
            for q_obj in parsed:
                if not isinstance(q_obj, dict):
                    continue
                stage = str(q_obj.get("stage") or "").strip().lower()
                if stage in ("warm_open", "rapport", "technical_core", "behavioral", "candidate_questions"):
                    by_stage.setdefault(stage, []).append(q_obj)

            assembled: list[dict] = []
            warm = (by_stage.get("warm_open") or [{}])[0]
            rapport = (by_stage.get("rapport") or [{}])[0]
            tech_core = by_stage.get("technical_core") or []
            behavioral = (by_stage.get("behavioral") or [{}])[0]
            cand_q = (by_stage.get("candidate_questions") or [{}])[0]

            def _q(obj, stage, i):
                text = str((obj or {}).get("prompt_text") or (obj or {}).get("question") or "").strip()
                return {
                    "id": f"q{i}",
                    "turn_index": i,
                    "stage": arc.PHASE_STAGE_LABELS.get(stage, stage.title()),
                    "phase": stage,
                    "prompt_text": text,
                    "expected_concepts": [str(c) for c in (obj or {}).get("expected_concepts", [])][:6],
                    "is_ai_generated": True,
                }

            assembled.append(_q(warm, "warm_open", 1))
            assembled.append(_q(rapport, "rapport", 2))
            for j in range(2):
                tech_obj = tech_core[j] if j < len(tech_core) else {}
                assembled.append(_q(tech_obj, "technical_core", 3 + j))
            assembled.append(_q(behavioral, "behavioral", 5))
            assembled.append(_q(cand_q, "candidate_questions", 6))

            if all(len(q["prompt_text"]) > 20 for q in assembled):
                return assembled
    except Exception as llm_err:
        print(f"[Arc Questions LLM Warning] {llm_err} - Falling back to curated arc templates")

    # Step 2: Curated arc templates — role-aware, warm, spoken English
    s1 = skills[0] if len(skills) > 0 else "Software Engineering"
    s2 = skills[1] if len(skills) > 1 else "over the data layer"
    lower_s1 = s1.lower()

    if any(k in lower_s1 for k in ["react", "next", "vue", "frontend", "typescript", "javascript"]):
        core3 = f"Take me inside a {s1} project you're proud of — how did you shape its component structure, data fetching, and the trickiest state bug you ever chased down?"
        core4 = f"When that same app needs to stay fast and consistent — say a slow or flaky backend behind it — how do you handle caching, invalidation, optimistic updates, and failure states in the UI?"
        c3 = [s1, "Component Architecture", "State Decisions", "Real Incidents"]
        c4 = [s2, "Caching Strategy", "Failure UX", "Trade-offs"]
    elif any(k in lower_s1 for k in ["python", "fastapi", "django", "flask", "backend"]):
        core3 = f"Walk me through a backend service you built with {s1} — how did you draw the domain boundaries, and what was the hardest correctness or consistency problem you hit in it?"
        core4 = f"Once that service was under real load, what did you do about the data layer — query plans, indexing, pooling, caching — and what broke first?"
        c3 = [s1, "Service Architecture", "Consistency", "Real Incidents"]
        c4 = [s2, "Indexing", "Pooling", "Latency"]
    else:
        core3 = f"Tell me about the most complex thing you've built with {s1} — where did the design fight back, and how did you decide what to do about it?"
        core4 = f"When that system misbehaves in production — slow, inconsistent, or failing halfway — how do you find the fault quickly, and what do you change so it doesn't come back?"
        c3 = [s1, "Design Trade-offs", "Judgment", "Real Incidents"]
        c4 = [s2, "Debugging", "Reliability"]

    return [
        {
            "id": "q1", "turn_index": 1,
            "stage": arc.PHASE_STAGE_LABELS[arc.WARM_OPEN], "phase": arc.WARM_OPEN,
            "prompt_text": f"Hi {cand_name}, I'm Sarah — I'll be your interviewer today. Before anything else, just talk me through what you're working on right now, like you're catching up with a curious friend.",
            "expected_concepts": [],
            "is_ai_generated": True,
        },
        {
            "id": "q2", "turn_index": 2,
            "stage": arc.PHASE_STAGE_LABELS[arc.RAPPORT], "phase": arc.RAPPORT,
            "prompt_text": f"That sounds meaty. Which part of it pushed you the hardest — and if you were starting it again tomorrow, what would you do differently?",
            "expected_concepts": [s1, "Ownership", "Judgment"],
            "is_ai_generated": True,
        },
        {
            "id": "q3", "turn_index": 3,
            "stage": arc.PHASE_STAGE_LABELS[arc.TECHNICAL_CORE], "phase": arc.TECHNICAL_CORE,
            "prompt_text": core3,
            "expected_concepts": c3,
            "is_ai_generated": True,
        },
        {
            "id": "q4", "turn_index": 4,
            "stage": arc.PHASE_STAGE_LABELS[arc.TECHNICAL_CORE], "phase": arc.TECHNICAL_CORE,
            "prompt_text": core4,
            "expected_concepts": c4,
            "is_ai_generated": True,
        },
        {
            "id": "q5", "turn_index": 5,
            "stage": arc.PHASE_STAGE_LABELS[arc.BEHAVIORAL], "phase": arc.BEHAVIORAL,
            "prompt_text": "Tell me about a time you genuinely disagreed with someone on your team about a technical call — what happened, and how did it resolve?",
            "expected_concepts": ["Conflict", "Communication", "Ownership", "Reflection"],
            "is_ai_generated": True,
        },
        {
            "id": "q6", "turn_index": 6,
            "stage": arc.PHASE_STAGE_LABELS[arc.CANDIDATE_QUESTIONS], "phase": arc.CANDIDATE_QUESTIONS,
            "prompt_text": "That's all from my side — and a really solid conversation. What would you like to know from me about the role, the team, or how we work here?",
            "expected_concepts": [],
            "is_ai_generated": True,
        },
    ]


def synthesize_conversational_next_question(
    *,
    cand_name: str,
    previous_answer: str,
    acknowledgement: str,
    next_stage: str,
    planned_focus: str,
    job_title: str
) -> str:
    """Dynamically bridge from the candidate's last answer into the next planned stage like a human interviewer."""
    try:
        from app.services import llm_service
        sys_msg = (
            f"You are {INTERVIEWER_NAME}, {INTERVIEWER_TITLE}, in a live 1-on-1 technical conversation on video. "
            f"You are {INTERVIEWER_STYLE} — speaking naturally to an engineering peer. "
            "Never use robotic transition phrases like 'Moving to stage 2', 'Now for the next question', or 'I have recorded your answer'. "
            "Your question must sound spoken aloud (under 38 words), bridging organically from what the candidate just discussed into the next focus."
        )
        user_msg = (
            f"Candidate: {cand_name}\n"
            f"Target Role: {job_title}\n"
            f"What candidate just shared: \"{previous_answer[:400]}\"\n"
            f"Sarah's immediate acknowledgement: \"{acknowledgement[:180]}\"\n\n"
            f"Next Topic Target:\n"
            f"Stage: {next_stage}\n"
            f"Planned Question/Focus: {planned_focus}\n\n"
            "Generate ONLY the single question to speak next aloud. "
            "Bridge smoothly from their previous points (e.g., 'Building on how you handled...', 'Shifting gears to the data layer...', 'To take that scale a step further...'). "
            "Keep it under 38 words. Output ONLY the plain text of the question, no JSON, no quotes."
        )
        resp = llm_service.call_llm(user_msg, system=sys_msg, temperature=0.3)
        clean = resp.strip().strip('"').strip("'").strip()
        if len(clean) > 20 and ("?" in clean or len(clean.split()) >= 6):
            return clean
    except Exception as err:
        print(f"[Conversational Bridge Warning] {err}")
    return planned_focus
