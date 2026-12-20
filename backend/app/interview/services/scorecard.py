"""Interview scorecard synthesis.

Extracted from ``app/interview/routes.py`` (Stage 2 of the routes split).
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from core.context import get_current_candidate
from core.db import get_mongo_db
from core.security import send_interview_completion_email_smtp

from app.interview.core.scoring import confidence_band_90, resolve_recommendation
from app.interview.session_helpers import (
    _candidate_evidence_snippet,
    _drop_no_answer_evidence,
    _is_no_answer_text,
    _scored_history_turns,
    session_has_scored_answers,
)

from core.constants import DISCLOSED_PROCTORING_EVENTS

logger = logging.getLogger("progeni_atlas.interview_scorecard")

# Maximum allowed gap between the LLM judge's overall score and the
# evidence-weighted aggregate from per-turn scores. Wider gaps are flagged for
# human review; the aggregate is kept.
SCORECARD_LLM_MAX_DEVIATION = 10.0

# Below this many scored turns the dossier is flagged for human review: a
# one-turn interview is not enough evidence for a hiring-facing recommendation.
MIN_SCORED_TURNS_FOR_RECOMMENDATION = 3


def generate_dynamic_scorecard(session_id, session_doc=None, req=None):
    """Dynamically compute assessment scorecard, parameter marks, and competency pillars from candidate history."""
    db = get_mongo_db()
    if session_doc is None and db is not None:
        session_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
    try:
        from app.services import llm_service as _llm_ctx
        _llm_ctx.set_session_context(
            session_id=session_id,
            organization_id=(session_doc or {}).get("org_id") or (session_doc or {}).get("organization_id"),
            user_id=(session_doc or {}).get("candidate_id"),
        )
    except Exception as exc:
        logger.warning("generate_dynamic_scorecard: set_session_context failed: %s", exc)

    all_history = (session_doc and session_doc.get("history")) or []
    # Timeouts / no-answer placeholders are absence of evidence, not a 1/10
    # answer. Everything below (averages, transcript, LLM input and heuristic
    # fallbacks) sees scored answers only.
    history = _scored_history_turns(all_history)
    user, _, skills = get_current_candidate(req)
    cand_name = (session_doc and (session_doc.get("candidate_name") or session_doc.get("full_name"))) or (user and user.get("full_name")) or "Candidate"
    job_title = (session_doc and (session_doc.get("job_title") or session_doc.get("role_title"))) or "Backend Systems Engineer"
    config = (session_doc and session_doc.get("config")) or {"is_practice": True}
    if not isinstance(config, dict):
        config = {}

    relevance_scores = []
    depth_scores = []
    correctness_scores = []
    transcript = []
    evaluations = []

    for h in history:
        transcript.append({
            "question": h.get("question", ""),
            "answer": h.get("answer", "")
        })
        scores = (h.get("scores") or {})
        r = scores.get("relevance")
        d = scores.get("depth")
        c = scores.get("correctness")
        if r is not None:
            relevance_scores.append(float(r))
        if d is not None:
            depth_scores.append(float(d))
        if c is not None:
            correctness_scores.append(float(c))
        evaluator_notes = h.get("evaluator_feedback") or ""
        evaluations.append({
            "turn_index": h.get("turn_index", 1),
            "relevance": r,
            "depth": d,
            "correctness": c,
            "stage": h.get("stage", "Technical Stage"),
            "question": h.get("question", ""),
            "missing_concepts": h.get("missing_concepts", []),
            "evaluator_feedback": evaluator_notes,
            "notes": evaluator_notes,
        })

    # Same gate as /finish and /report: no real scored answers means no score,
    # no recommendation, and no question text masquerading as candidate praise.
    has_data = session_has_scored_answers(session_doc)
    has_no_answer_turns = any(
        isinstance(h, dict) and (_is_no_answer_text(h.get("answer")) or bool(h.get("is_timeout")))
        for h in all_history
    )

    # A cached scorecard written before timeout handling existed may quote those
    # placeholders as evidence. Rebuild it from scored turns instead of trusting
    # the cache whenever such turns are present.
    # Return cached dynamic scorecard only after sanitising stale contradictions.
    if session_doc and isinstance(session_doc.get("scorecard"), dict) and not has_no_answer_turns:
        cached_sc = dict(session_doc["scorecard"])
        if cached_sc.get("overall_parameter_scores") and len(cached_sc["overall_parameter_scores"]) >= 3:
            if not cached_sc.get("strengths_sanitized"):
                try:
                    from app.services import llm_service as _llm_filter
                    original_strengths = cached_sc.get("strengths") or []
                    if original_strengths:
                        cached_sc["strengths"] = _llm_filter.filter_scorecard_strengths(
                            original_strengths,
                            transcript=transcript,
                            evaluations=evaluations,
                            questions=session_doc.get("questions"),
                        )
                except Exception as exc:
                    logger.warning("generate_dynamic_scorecard: filter_scorecard_strengths failed: %s", exc)
                cached_sc["strengths"] = _drop_no_answer_evidence(
                    cached_sc.get("strengths") or [], all_history
                )
                cached_sc["strengths_sanitized"] = True
            if not has_data:
                cached_sc["overall_score"] = None
                for param in cached_sc.get("overall_parameter_scores") or []:
                    if isinstance(param, dict):
                        param["score"] = None
                        param["percentage"] = None
                cached_sc["executive_summary"] = (
                    f"{cand_name} did not complete any interactive stages for the {job_title} role — "
                    f"no answers were recorded. This session was not scored, no evaluation was produced, "
                    f"and no hiring recommendation was issued."
                )
                cached_sc["strengths"] = []
                cached_sc["concerns"] = []
                cached_sc["competencies"] = []
            if not has_data:
                cached_rec = "NOT_EVALUATED"
            elif cached_sc.get("overall_score") is not None:
                cached_rec = resolve_recommendation(cached_sc["overall_score"], source=session_doc)
            else:
                cached_rec = cached_sc.get("recommendation") or "NOT_EVALUATED"
            changed = (
                cached_sc.get("recommendation") != cached_rec
                or cached_sc.get("strengths") != (session_doc["scorecard"].get("strengths") or [])
                or cached_sc.get("strengths_sanitized") != session_doc["scorecard"].get("strengths_sanitized")
                or cached_sc.get("executive_summary") != session_doc["scorecard"].get("executive_summary")
                or cached_sc.get("competencies") != (session_doc["scorecard"].get("competencies") or [])
                or cached_sc.get("overall_score") != session_doc["scorecard"].get("overall_score")
            )
            cached_sc["recommendation"] = cached_rec
            # Re-apply the unified experience gate: capability events may have
            # arrived after this scorecard was cached (e.g. on session expiry).
            try:
                from core.experience import (
                    apply_experience_gate,
                    build_experience_report,
                    stage_from_session,
                )

                exp_report = build_experience_report(
                    db, session_id, stage=stage_from_session(session_doc)
                )
                gated, exp_report = apply_experience_gate(
                    cached_sc.get("overall_score"), exp_report
                )
                previous_gate = cached_sc.get("experience_gate") or {}
                if (
                    previous_gate.get("gate"),
                    previous_gate.get("scoreMultiplier"),
                    previous_gate.get("blockedBy"),
                ) != (
                    exp_report.get("gate"),
                    exp_report.get("scoreMultiplier"),
                    exp_report.get("blockedBy"),
                ):
                    changed = True
                cached_sc["experience_gate"] = exp_report
                if gated != cached_sc.get("overall_score"):
                    cached_sc["overall_score"] = gated
                    cached_sc["recommendation"] = "NOT_EVALUATED"
                    cached_sc["needs_human_review"] = True
                    reasons = list(cached_sc.get("review_reasons") or [])
                    reasons.append(
                        "Experience gate closed: "
                        + ", ".join(exp_report.get("blockedBy") or ["critical capability"])
                    )
                    cached_sc["review_reasons"] = reasons
                    changed = True
            except Exception as cache_gate_err:
                logger.warning(
                    "[Scorecard] cached experience gate failed: %s", cache_gate_err
                )
            if changed and db is not None:
                try:
                    db.interview_sessions.update_one(
                        {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                        {"$set": {
                            "scorecard": cached_sc,
                            "overall_score": cached_sc.get("overall_score"),
                            "final_recommendation": cached_sc.get("recommendation"),
                            "recommendation": cached_sc.get("recommendation"),
                        }},
                        upsert=False,
                    )
                except Exception as cache_err:
                    logger.warning("[Scorecard] cached sanitisation write failed: %s", cache_err)
            return cached_sc

    avg_rel = round(sum(relevance_scores) / len(relevance_scores), 1) if has_data else 0.0
    avg_dep = round(sum(depth_scores) / len(depth_scores), 1) if has_data else 0.0
    avg_cor = round(sum(correctness_scores) / len(correctness_scores), 1) if has_data else 0.0

    overall_params = [
        {
            "name": "Relevance",
            "score": avg_rel if has_data else None,
            "max_score": 10,
            "percentage": round(avg_rel * 10, 1) if has_data else None,
            "description": "Alignment with question prompts, directness, and comprehensive intent coverage across all turns."
        },
        {
            "name": "Technical Depth",
            "score": avg_dep if has_data else None,
            "max_score": 10,
            "percentage": round(avg_dep * 10, 1) if has_data else None,
            "description": "Architectural mechanics, edge case handling, scalability design, and production tradeoffs."
        },
        {
            "name": "Correctness & Accuracy",
            "score": avg_cor if has_data else None,
            "max_score": 10,
            "percentage": round(avg_cor * 10, 1) if has_data else None,
            "description": "Factual accuracy of technical syntax, tools, logic, algorithmic rigor, and best practices."
        }
    ]

    if has_data:
        overall_score = round(((avg_rel * 0.35) + (avg_dep * 0.35) + (avg_cor * 0.30)) * 10, 1)
    else:
        overall_score = None
    # Reproducible, evidence-weighted aggregate. The LLM judge may only nudge
    # it inside a bounded band; anything wider is flagged, never applied.
    rubric_overall_score = overall_score
    llm_overall_score = None

    executive_summary = ""
    recommendation = None
    strengths = []
    concerns = []
    competencies = []
    scorecard_model_used = "heuristic-fallback (LLM unavailable)"
    needs_human_review = False
    review_reasons: list[str] = []

    # Cross-turn judge consistency: different models or degraded heuristics
    # make the average non-comparable, so a human must see the dossier.
    judge_models = sorted({
        str(h.get("model_used")).strip()
        for h in history
        if str(h.get("model_used") or "").strip()
    })
    if len(judge_models) > 1:
        needs_human_review = True
        review_reasons.append(
            f"Mixed judge models across turns ({', '.join(judge_models)}): scores may not be comparable."
        )
    degraded_turns = sum(1 for h in history if h.get("degraded"))
    if degraded_turns:
        needs_human_review = True
        review_reasons.append(
            f"{degraded_turns} turn(s) were scored by the degraded heuristic judge (LLM unavailable)."
        )

    executive_summary = ""
    recommendation = None
    strengths = []
    concerns = []
    competencies = []
    scorecard_model_used = "heuristic-fallback (LLM unavailable)"

    # Attempt AI synthesis through LLM service only when real answers were scored.
    if transcript and has_data:
        # Real proctoring evidence, not zeros: integrity context must reach the
        # evaluator instead of being hardcoded away.
        proctoring_summary = {"warning_count": 0, "flagged": False}
        if db is not None:
            try:
                warning_count = db.proctoring_events.count_documents({
                    "session_id": session_id,
                    "event_type": {"$in": list(DISCLOSED_PROCTORING_EVENTS)},
                })
                proctoring_summary = {"warning_count": int(warning_count), "flagged": warning_count >= 5}
            except Exception as proc_err:
                logger.warning("[Scorecard] proctoring summary unavailable: %s", proc_err)
        try:
            from app.services import llm_service
            sc_gen = llm_service.generate_scorecard(
                job_title=job_title,
                candidate_name=cand_name,
                config=config,
                transcript=transcript,
                evaluations=evaluations,
                proctoring_summary=proctoring_summary
            )
            if sc_gen.overall_score is not None:
                llm_overall_score = round(float(sc_gen.overall_score), 1)
                if overall_score is None:
                    overall_score = llm_overall_score
                else:
                    deviation = round(llm_overall_score - overall_score, 1)
                    if abs(deviation) > SCORECARD_LLM_MAX_DEVIATION:
                        needs_human_review = True
                        review_reasons.append(
                            f"Judge score {llm_overall_score} deviates {deviation:+.1f} from the evidence-weighted "
                            f"aggregate {overall_score}; the aggregate was kept."
                        )
                    else:
                        overall_score = llm_overall_score
            # The LLM's recommendation is advisory at best: re-derive from the
            # score so a high score can never be published as REJECT.
            executive_summary = sc_gen.executive_summary
            strengths = sc_gen.strengths or []
            concerns = sc_gen.concerns or []
            competencies = sc_gen.competencies or []
            scorecard_model_used = sc_gen.model_used or "unknown"
        except Exception as llm_err:
            print(f"[Scorecard Synthesis Fallback] {llm_err}")

    if has_data:
        recommendation = resolve_recommendation(overall_score, source=session_doc)
    else:
        recommendation = "NOT_EVALUATED"

    # ---- Evidence sufficiency + confidence band (scored turns only) ----
    evidence_composites: list[float] = []
    for h in history:
        h_scores = h.get("scores") if isinstance(h.get("scores"), dict) else {}
        vals = [float(h_scores[k]) for k in ("relevance", "depth", "correctness") if h_scores.get(k) is not None]
        if vals:
            evidence_composites.append(round(sum(vals) / len(vals) * 10.0, 1))
    confidence_band = confidence_band_90(evidence_composites)
    if 0 < len(evidence_composites) < MIN_SCORED_TURNS_FOR_RECOMMENDATION:
        needs_human_review = True
        review_reasons.append(
            f"Only {len(evidence_composites)} scored turn(s): evidence is below the minimum "
            f"({MIN_SCORED_TURNS_FOR_RECOMMENDATION}) for a hiring-facing recommendation."
        )

    # Dynamic evidence-based synthesis from actual turns & evaluations (no hardcoded static strings)
    if not executive_summary or not strengths or not concerns or not competencies:
        # Extract turn data
        all_missing = []
        for h in history:
            for mc in h.get("missing_concepts", []):
                if mc and mc not in all_missing:
                    all_missing.append(mc)

        scored_turns = []
        for h in history:
            sc_dict = (h.get("scores") or {})
            t_score = (float(sc_dict.get("depth", 0) or 0) + float(sc_dict.get("correctness", 0) or 0)) / 2.0
            scored_turns.append((t_score, h))
        scored_turns.sort(key=lambda x: -x[0])

        stages_seen = list(dict.fromkeys([
            str(h.get("stage", "Technical Stage")).replace("_", " ").title()
            for h in history if h.get("stage")
        ]))
        topics_str = ", ".join(stages_seen[:3]) if stages_seen else f"{skills[0] if skills else 'System'} Architecture"

        score_for_status = overall_score if overall_score is not None else 0.0
        if not executive_summary:
            status_desc = (
                "exceptional technical depth and clear systems intuition" if score_for_status >= 85
                else "practical engineering competence across core topics" if score_for_status >= 70
                else "foundational knowledge with room for architectural growth" if score_for_status >= 55
                else "insufficient technical depth for the target role requirements"
            )
            executive_summary = (
                f"{cand_name} completed {len(history)} interactive technical interview stages for the {job_title} role, "
                f"covering {topics_str}. Candidate demonstrated {status_desc}. "
                f"Assessed dimensions — Relevance {avg_rel}/10, Technical Depth {avg_dep}/10, Correctness {avg_cor}/10."
            )

        if not strengths:
            # Evidence is the candidate's own answer or evaluator feedback.
            # Interviewer prompts and stage labels are never candidate evidence.
            if scored_turns and scored_turns[0][0] > 0:
                best_score, best_turn = scored_turns[0]
                best_evidence = _candidate_evidence_snippet(best_turn)
                if best_evidence:
                    strengths.append(
                        f"Strong evidence: \"{best_evidence}\" "
                        f"(depth/correctness score {round(best_score * 10)}%)."
                    )
            if len(scored_turns) > 1 and scored_turns[1][0] > 0:
                second_score, second_turn = scored_turns[1]
                second_evidence = _candidate_evidence_snippet(second_turn)
                if second_evidence:
                    strengths.append(
                        f"Additional evidence: \"{second_evidence}\" "
                        f"(depth/correctness score {round(second_score * 10)}%)."
                    )
            if avg_rel >= 7.0:
                strengths.append(f"Answer relevance: responses stayed focused and directly addressed the task ({avg_rel}/10).")
            if avg_cor >= 7.0:
                strengths.append(f"Factual correctness: demonstrated accurate technical knowledge of protocols and tools ({avg_cor}/10).")

        if not concerns:
            if all_missing:
                concerns.append(f"Identified conceptual gaps during interview: did not thoroughly address {', '.join(all_missing[:3])}.")
            if scored_turns and scored_turns[-1][0] < 7.0:
                low_score, low_turn = scored_turns[-1]
                low_stage = str(low_turn.get("stage", "Technical")).replace("_", " ").title()
                low_q = str(low_turn.get("question", "")).strip()[:70]
                concerns.append(
                    f"Growth opportunity in {low_stage} ('{low_q}...'): "
                    f"expand explanations to cover edge cases, failure recovery, and architectural tradeoffs."
                )
            if avg_dep < 7.0 and not concerns:
                concerns.append(f"System architecture depth: provide deeper justification for design decisions and scaling limits ({avg_dep}/10).")

        if not competencies:
            # Dynamically compute stage competencies from turns
            stage_groups = {}
            for h in history:
                st = str(h.get("stage", "System Architecture")).replace("_", " ").title()
                sc_dict = (h.get("scores") or {})
                t_score = (float(sc_dict.get("depth", avg_dep) or avg_dep) + float(sc_dict.get("correctness", avg_cor) or avg_cor)) * 5.0
                stage_groups.setdefault(st, []).append(t_score)

            competencies = []
            for st_name, scores_list in stage_groups.items():
                avg_st = round(sum(scores_list) / len(scores_list), 1)
                competencies.append({
                    "competency": st_name,
                    "score": avg_st,
                    "weight": max(15, round(100 / max(1, len(stage_groups)))),
                    "evidence": f"Evaluated directly from candidate answers in {st_name} (average {round(avg_st / 10, 1)}/10)."
                })

            # Ensure baseline competencies exist
            if not competencies:
                s1 = skills[0] if skills else "Distributed Systems"
                s2 = skills[1] if len(skills) > 1 else "Database Architecture"
                competencies = [
                    {"competency": f"{s1} & Architecture", "score": round(avg_dep * 10, 1), "weight": 35, "evidence": f"Based on candidate systems depth ({avg_dep}/10)."},
                    {"competency": f"{s2} & Problem Solving", "score": round(avg_cor * 10, 1), "weight": 35, "evidence": f"Based on correctness and technical reasoning ({avg_cor}/10)."},
                    {"competency": "Technical Communication", "score": round(avg_rel * 10, 1), "weight": 30, "evidence": f"Based on prompt relevance and structure ({avg_rel}/10)."}
                ]

    # Defensive final filter: no interviewer prompt/intro/stage label may reach
    # persistence, even when it came from an older prompt or a fallback path.
    try:
        from app.services import llm_service as _strength_filter
        strengths = _strength_filter.filter_scorecard_strengths(
            strengths,
            transcript=transcript,
            evaluations=evaluations,
            questions=(session_doc or {}).get("questions"),
        )
    except Exception as filter_err:
        logger.warning("[Scorecard] strength filter unavailable: %s", filter_err)
    strengths = _drop_no_answer_evidence(strengths, all_history)

    if not has_data:
        # Zero answered turns ? this was never an interview. Never score, never
        # issue a hiring recommendation. Report must show "Not evaluated".
        recommendation = "NOT_EVALUATED"
        overall_score = None
        executive_summary = (
            f"{cand_name} did not complete any interactive stages for the {job_title} role — "
            f"no answers were recorded. This session was not scored, no evaluation was produced, "
            f"and no hiring recommendation was issued."
        )
        strengths = []
        concerns = []
        competencies = []

    # ---- Adversarial second pass (on by default; SECOND_PASS_JUDGING=false disables) ----
    # Re-checks the two weakest dimensions with an independent call; a >=15-point
    # swing flags the dossier for human review. Never fatal: the primary
    # scorecard stands alone on any failure.
    second_pass_report = None
    if transcript and has_data and (os.environ.get("SECOND_PASS_JUDGING", "true").strip().lower() in ("1", "true", "yes", "on")):
        try:
            from app.services import llm_service as _llm2
            dims, sp_model = _llm2.generate_scorecard_second_pass(
                job_title=job_title,
                candidate_name=cand_name,
                transcript=transcript,
                competencies=competencies,
            )
            comparisons = []
            sp_needs_review = False
            comp_index = {str(c.get("competency") or "").lower(): c for c in competencies}
            for dim, sp in dims.items():
                orig = comp_index.get(str(dim).lower())
                orig_score = orig.get("score") if isinstance(orig, dict) else None
                delta = None
                try:
                    if orig_score is not None:
                        delta = round(float(orig_score) - float(sp.get("score", 0.0)), 1)
                except (TypeError, ValueError):
                    delta = None
                comparisons.append({"dimension": dim, "primary_score": orig_score, "second_pass_score": sp.get("score"), "delta": delta, "rationale": sp.get("rationale")})
                if delta is not None and abs(delta) >= 15.0:
                    sp_needs_review = True
                    who = "over-scored" if delta > 0 else "under-scored"
                    review_reasons.append(f"{dim}: {abs(delta)}-point swing ({who}) on adversarial re-check")
            if sp_needs_review:
                needs_human_review = True
            second_pass_report = {
                "dimensions": comparisons,
                "model_used": sp_model,
                "needs_human_review": sp_needs_review,
            }
        except Exception as sp_err:
            print(f"[Scorecard Second Pass] skipped (non-fatal): {sp_err}")

    # ---- Unified interviewer experience gate (all-or-nothing) ----
    # Voice, media, proctoring and sandbox are capabilities of ONE interviewer.
    # If a critical capability is failed and unrecovered, the experience score
    # is 0 and the candidate score is zeroed - but the technical score stays
    # visible and the dossier is routed to a human instead of auto-rejected.
    experience_report: dict = {}
    try:
        from core.experience import (
            apply_experience_gate,
            build_experience_report,
            stage_from_session,
        )

        experience_report = build_experience_report(
            db, session_id, stage=stage_from_session(session_doc)
        )
        gated_score, experience_report = apply_experience_gate(
            overall_score, experience_report
        )
        if gated_score != overall_score:
            needs_human_review = True
            review_reasons.append(
                "Experience gate closed: "
                + ", ".join(experience_report.get("blockedBy") or ["critical capability"])
            )
            recommendation = "NOT_EVALUATED"
        overall_score = gated_score
    except Exception as exp_err:
        logger.warning("[Scorecard] experience gate unavailable: %s", exp_err)
        experience_report = {
            "gate": "open",
            "scoreMultiplier": 1.0,
            "experienceScore": 100,
        }

    scorecard_payload = {
        "id": f"sc-{session_id[:8]}",
        "session_id": session_id,
        "status": "COMPLETED",
        "overall_score": overall_score,
        "rubric_overall_score": rubric_overall_score,
        "llm_overall_score": llm_overall_score,
        "judge_models": judge_models,
        "confidence_band": confidence_band,
        "evidence_turns": len(evidence_composites),
        "recommendation": recommendation,
        "executive_summary": executive_summary,
        "strengths": strengths,
        "strengths_sanitized": True,
        "concerns": concerns,
        "model_used": scorecard_model_used,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "competencies": competencies,
        "overall_parameter_scores": overall_params,
        "needs_human_review": needs_human_review,
        "review_reasons": review_reasons,
        "second_pass": second_pass_report,
        "experience_gate": experience_report,
    }

    if db is not None:
        try:
            db.interview_sessions.update_one(
                {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                {"$set": {
                    "scorecard": scorecard_payload,
                    "overall_score": overall_score,
                    "final_recommendation": recommendation,
                    "recommendation": recommendation,
                }}
            )
            # Auto-trigger candidate feedback email — fire-and-forget so a slow
            # SMTP never stalls the interview request path (Sapia-style
            # feedback-for-all; deliberately no score/verdict rendered).
            sess_doc = session_doc or db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
            if sess_doc:
                c_mail = sess_doc.get("candidate_email") or sess_doc.get("email") or ""
                c_name = sess_doc.get("candidate_name") or sess_doc.get("name") or "Candidate"
                j_title = sess_doc.get("job_title") or sess_doc.get("target_position") or "Technical Assessment"
                comp_name = sess_doc.get("company_name") or "Progeni Atlas"
                _tip = (concerns[0] if concerns else "") or ""
                _strengths = [str(s) for s in (strengths or [])][:4]
                if c_mail and has_data:
                    import threading as _threading

                    def _send_feedback_email():
                        try:
                            send_interview_completion_email_smtp(
                                to_email=c_mail,
                                candidate_name=c_name,
                                role=j_title,
                                company_name=comp_name,
                                overall_score=None,
                                strengths=_strengths,
                                coaching_tip=_tip or None,
                            )
                        except Exception as mail_err:
                            print(f"[Email] feedback email failed (non-fatal): {mail_err}")

                    _threading.Thread(target=_send_feedback_email, daemon=True).start()
        except Exception as db_err:
            print(f"[Scorecard DB Save Warning] {db_err}")

    return scorecard_payload
