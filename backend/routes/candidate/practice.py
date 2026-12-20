from __future__ import annotations

import json
import os
import re
import time
import traceback
import uuid
from datetime import datetime, timezone, timedelta

from bson import ObjectId
from flask import request, jsonify, g, send_from_directory, Response

from core.http_utils import generic_500
from core.db import get_mongo_db
from core.security import _authenticate_request, resolve_user, require_auth, link_candidate_records_by_email
from core.context import get_current_candidate
from core.constants import BASE_DIR, UPLOAD_DIR, TECH_SKILLS_TAXONOMY
from core.wallet import get_demo_quota, get_user_wallet_balance, invalidate_demo_quota_cache
from app.interview.core.scoring import resolve_recommendation
from app.interview.session_helpers import derive_job_context, session_has_scored_answers
from core.catalog import (
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION,
    get_active_drill_by_id, get_active_drills,
    get_active_skill_names, _catalog_rows, _catalog_id,
)
from app.services.llm_service import LLMError, evaluate_answer
from routes.candidate.blueprint import candidate_bp

@candidate_bp.route("/api/candidate/practice/job-roles", methods=["GET"])
def get_practice_job_roles():
    """Fetch suggested job roles for technical interview practice."""
    return jsonify({
        "roles": [
            "Full-Stack Engineer",
            "Backend Systems Engineer",
            "Frontend Engineer",
            "Distributed Systems Architect",
            "DevOps & Cloud Engineer",
            "AI / Machine Learning Engineer",
            "Mobile App Engineer"
        ]
    }), 200


@candidate_bp.route("/api/candidate/practice/suggest-jd", methods=["POST"])
@require_auth
def suggest_practice_jd():
    """Dynamically generate a targeted job description for technical interview practice using LLM or live job postings."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        data = request.get_json(silent=True) or {}
        job_role = (data.get("job_role") or "Software Engineer").strip()
        _, resume_doc, skills = get_current_candidate(request)

        # 1. Check MongoDB for live matching job postings
        db = get_mongo_db()
        if db is not None:
            regex = re.compile(re.escape(job_role), re.IGNORECASE)
            live_job = db.job_postings.find_one({"$or": [{"title": regex}, {"job_title": regex}, {"role": regex}]})
            if not live_job:
                live_job = db.jobs.find_one({"$or": [{"title": regex}, {"job_title": regex}, {"role": regex}]})

            if live_job and live_job.get("description"):
                return jsonify({
                    "job_description": live_job.get("description"),
                    "source": "job_posting",
                    "job_title": live_job.get("title") or live_job.get("job_title") or job_role,
                    "company_name": live_job.get("company_name") or live_job.get("company") or "Tech Talent Solutions"
                }), 200

        # 2. Dynamically synthesize via LLM
        candidate_skills_str = ", ".join(skills[:6]) if skills else "System Architecture, Clean Code, Scalable APIs"
        sys_msg = (
            "You are a Principal Engineering Recruiter and Technical Hiring Manager. "
            "Write an authentic, highly detailed technical job description for practice interviews. "
            "Return STRICT JSON only without Markdown fences:\n"
            "{\n"
            '  "company_name": "<realistic high-growth technology company name>",\n'
            '  "job_title": "<exact standard title>",\n'
            '  "job_description": "<rich, formatted description with Overview, Key Responsibilities, Technical Requirements, and Nice-to-Haves>"\n'
            "}"
        )
        user_msg = (
            f"Generate a realistic, industry-calibrated job description for the role: '{job_role}'.\n"
            f"Contextual technical skills: {candidate_skills_str}.\n"
            f"Ensure the responsibilities and requirements are rigorous, specific, and realistic for a modern engineering team."
        )

        try:
            from app.services import llm_service
            raw_resp = llm_service.call_llm(user_msg, system=sys_msg, temperature=0.3)
            parsed = llm_service._json_from(raw_resp) if hasattr(llm_service, "_json_from") else json.loads(raw_resp)
            if isinstance(parsed, dict) and parsed.get("job_description"):
                return jsonify({
                    "job_description": parsed.get("job_description"),
                    "source": "ai_generated",
                    "job_title": parsed.get("job_title") or job_role,
                    "company_name": parsed.get("company_name") or f"{job_role.split()[0]} Systems Labs"
                }), 200
        except Exception as llm_err:
            print(f"[suggest_practice_jd LLM fallback] {llm_err}")

        # 3. Structural template fallback when live LLM generation is unavailable
        role_lower = job_role.lower()
        domain_name = "Target Hiring Organization"
        if any(w in role_lower for w in ["frontend", "react", "ui", "web"]):
            core_tech = "TypeScript, React / Next.js, Tailwind CSS, State Management, Web Vitals"
            resp_list = [
                "Architect and deliver responsive, accessible web applications with strong interaction performance.",
                "Implement modular frontend architecture and clean state management patterns.",
                "Profile and eliminate client-side rendering bottlenecks and layout shifts.",
                "Partner with product designers and backend engineers to integrate streaming APIs."
            ]
        elif any(w in role_lower for w in ["backend", "distributed", "systems", "microservices"]):
            core_tech = "Python / Go / Node.js, REST / gRPC, PostgreSQL, Redis, Distributed Tracing"
            resp_list = [
                "Design and operate reliable backend services and APIs.",
                "Build resilient background workers, caching topologies, and data pipelines.",
                "Optimize relational and NoSQL database schemas and query performance.",
                "Enforce clean observability, testing, and zero-downtime deployment patterns."
            ]
        elif any(w in role_lower for w in ["ai", "machine learning", "ml", "data science"]):
            core_tech = "Python, PyTorch, Vector Indexing, LLM Evaluation & Guardrails, Docker"
            resp_list = [
                "Design and deploy low-latency ML/LLM inference pipelines and retrieval workflows.",
                "Evaluate model quality, token budgets, and structured output reliability.",
                "Build scalable data pipelines and evaluation harnesses."
            ]
        elif any(w in role_lower for w in ["devops", "cloud", "infra", "sre", "platform"]):
            core_tech = "Terraform, Kubernetes, Cloud IAM, CI/CD, Prometheus/Grafana, Linux"
            resp_list = [
                "Automate cloud infrastructure using declarative Infrastructure as Code.",
                "Scale container orchestration clusters and ingress controllers reliably.",
                "Implement observability, SLO/SLA alerting budgets, and failover procedures."
            ]
        else:
            core_tech = f"{skills[0] if skills else 'Core CS'}, {skills[1] if len(skills) > 1 else 'System Architecture'}, Automated Testing"
            resp_list = [
                f"Own end-to-end design, implementation, and maintenance of systems for {job_role}.",
                "Write clean, idiomatic, and thoroughly tested production code.",
                "Collaborate cross-functionally across engineering teams and review architecture decisions."
            ]

        responsibilities_text = "\n".join(f"- {r}" for r in resp_list)
        fallback_jd = (
            f"### Role Overview ({job_role})\n"
            f"We are seeking a **{job_role}** to contribute to core engineering systems and product delivery.\n\n"
            f"### Key Responsibilities\n"
            f"{responsibilities_text}\n\n"
            f"### Technical Requirements & Skills\n"
            f"- Practical proficiency in **{core_tech}**.\n"
            f"- Understanding of algorithmic complexity, debugging, and automated testing."
        )

        return jsonify({
            "job_description": fallback_jd,
            "source": "template_fallback",
            "job_title": job_role,
            "company_name": domain_name
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500




@candidate_bp.route("/api/candidate/practice-interview", methods=["POST"])
@candidate_bp.route("/api/candidate/practice", methods=["POST"])
@require_auth
def create_candidate_practice_interview():
    """Create a new technical practice interview session tailored to the candidate's target role and JD."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({
                "success": False,
                "error": "Authentication required to start a practice interview. Please sign in.",
                "error_code": "AUTH_REQUIRED"
            }), 401
        _, resume_doc, skills = get_current_candidate(request)
        candidate_id = str(user.get("id") or user.get("_id"))
        candidate_name = user.get("full_name") or user.get("name") or "Candidate"
        candidate_email = user.get("email") or ""

        # One quota decision for creation, settlement and every display surface.
        db = get_mongo_db()
        demo_quota = get_demo_quota(user, db) if db is not None else None
        demo_remaining = int((demo_quota or {}).get("remaining") or 0)
        demo_used = int((demo_quota or {}).get("completed") or 0)
        is_demo = demo_remaining > 0

        # A free demo does not need wallet credits. Paid practice does.
        cand_bal = get_user_wallet_balance(candidate_id)
        if cand_bal <= 0 and not is_demo:
            return jsonify({
                "success": False,
                "error": "Insufficient balance. Your wallet balance is 0 credits. You cannot start a practice interview with zero balance. Please recharge your wallet to proceed.",
                "error_code": "INSUFFICIENT_CREDITS",
                "availableCredits": 0.0
            }), 402

        job_role = ""
        job_description = ""
        content_type = request.headers.get("content-type", "").lower()

        if "multipart/form-data" in content_type:
            job_role = request.form.get("job_role") or request.form.get("jobRole") or ""
            job_description = request.form.get("job_description") or request.form.get("jobDescription") or ""
            file = request.files.get("file") or request.files.get("jd_file")
            if file and not job_description:
                job_description = file.read().decode("utf-8", errors="ignore")
        else:
            data = request.get_json(silent=True) or {}
            job_role = data.get("job_role") or data.get("jobRole") or ""
            job_description = data.get("job_description") or data.get("jobDescription") or ""

        target_role = str(job_role).strip() or (skills[0] + " Engineer" if skills else "Full-Stack Software Engineer")
        target_jd = str(job_description).strip() or f"Practice technical screening for {target_role} role focusing on core architectures, data structures, and engineering problem solving."

        session_id = str(uuid.uuid4())
        job_id = "job-" + uuid.uuid4().hex[:8]
        now = datetime.now(timezone.utc)

        session_record = {
            "id": session_id,
            "session_id": session_id,
            "job_id": job_id,
            "org_id": "org-progeni-atlas-default",
            "candidate_id": candidate_id,
            "candidate_name": candidate_name,
            "candidate_email": candidate_email,
            "job_title": target_role,
            "role_title": target_role,
            "company_name": "Progeni Atlas Assessment Drive",
            "session_type": "mock",
            "status": "scheduled",
            "current_stage": "intro",
            "agent_state": "ready",
            "scheduled_at": now.isoformat(),
            "scheduled_time": "Immediate Practice",
            "duration_minutes": 10,
            "config": {
                "is_practice": True,
                # Recorded once at creation: this is what quota, settlement
                # and the per-interview "Demo" badge all read back.
                "is_demo": is_demo,
                **({"demo_number": demo_used + 1} if is_demo else {}),
                "job_role": target_role,
                "job_description": target_jd[:2500]
            },
            "created_at": now.isoformat(),
            "updated_at": now.isoformat()
        }

        if db is not None:
            db.interview_sessions.insert_one(session_record)
            invalidate_demo_quota_cache(user_id=candidate_id, email=candidate_email)

        return jsonify({
            "session_id": session_id,
            "job_id": job_id,
            "target_url": f"/candidate/interview/{session_id}/lobby",
            "status": "ready",
            "is_demo": is_demo,
            "free_demos_remaining": max(0, demo_remaining - 1) if is_demo else demo_remaining,
        }), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500




@candidate_bp.route("/api/candidate/practice/generate-drill", methods=["POST"])
@require_auth
def candidate_generate_drill():
    """Dynamically generate an authentic practice drill for any technology or topic on demand."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        data = request.get_json(silent=True) or {}
        skill = (data.get("skill") or data.get("skill_name") or data.get("topic") or "System Architecture").strip()
        category = data.get("category")
        difficulty = data.get("difficulty", "INTERMEDIATE")
        drill = generate_dynamic_drill(skill, target_category=category, difficulty=difficulty)
        return jsonify({
            "success": True,
            "drill": drill
        }), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


PRACTICE_MONGO_COLLECTION = "practice_sessions"
PRACTICE_MAX_TURNS = 2


def generate_dynamic_drill(skill_name: str, target_category: str = None, difficulty: str = "INTERMEDIATE") -> dict:
    """Dynamically synthesize a new practice drill for a technical skill using LLM or domain synthesis and persist to MongoDB."""
    skill_clean = str(skill_name).strip()
    slug = re.sub(r'[^a-z0-9]+', '-', skill_clean.lower()).strip('-')
    drill_id = f"drill-gen-{slug}"

    db = get_mongo_db()
    if db is not None:
        try:
            existing = db[DRILL_CATALOG_COLLECTION].find_one({"$or": [{"id": drill_id}, {"match_skills": skill_clean.lower()}]})
            if existing:
                existing.pop("_id", None)
                return existing
        except Exception:
            pass

    drill_data = None
    try:
        from app.services import llm_service
        sys_msg = (
            "You are a Principal Engineering Interviewer and Staff Curriculum Architect. "
            "Generate an authentic, highly rigorous practice interview drill for the given technical skill. "
            "Return STRICT JSON only without Markdown fences:\n"
            "{\n"
            f'  "id": "{drill_id}",\n'
            '  "title": "<Concise, professional drill title>",\n'
            '  "category": "SYSTEM_DESIGN" | "BACKEND" | "FRONTEND" | "DATABASE_INTERNALS" | "DISTRIBUTED_SYSTEMS" | "DEVOPS" | "AI_ML" | "DATA_STRUCTURES",\n'
            f'  "difficulty": "{difficulty}",\n'
            '  "estimatedMinutes": 10,\n'
            '  "coreSkillsTested": ["<Skill 1>", "<Skill 2>", "<Skill 3>"],\n'
            '  "description": "<1-2 sentence real-world production engineering description>",\n'
            '  "sampleStarterQuestion": "<Probing, scenario-based interview question testing deep architecture and tradeoffs>"\n'
            "}"
        )
        user_msg = f"Generate an in-depth practice drill for the technical skill: '{skill_clean}'. Category hint: {target_category or 'TECHNICAL'}."
        raw_resp = llm_service.call_llm(user_msg, system=sys_msg, temperature=0.3)
        parsed = llm_service._json_from(raw_resp) if hasattr(llm_service, "_json_from") else json.loads(raw_resp)
        if isinstance(parsed, dict) and parsed.get("title") and parsed.get("sampleStarterQuestion"):
            drill_data = parsed
    except Exception as llm_err:
        print(f"[generate_dynamic_drill LLM fallback] {llm_err}")

    if not drill_data:
        cat = target_category or "SYSTEM_DESIGN"
        drill_data = {
            "id": drill_id,
            "title": f"{skill_clean} Architecture, Protocols & Production Scaling",
            "category": cat,
            "difficulty": difficulty,
            "estimatedMinutes": 10,
            "coreSkillsTested": [skill_clean, "Concurrency & Latency", "Failure Modes & Edge Cases"],
            "description": f"Deep architectural exploration of {skill_clean} under high-throughput production workloads, fault tolerance, and concurrency.",
            "sampleStarterQuestion": f"In a mission-critical system leveraging {skill_clean}, walk me through how you design for high concurrency, handle network partition failures, and minimize tail latency.",
        }

    drill_data["match_skills"] = [skill_clean.lower(), slug]
    drill_data["recommendedReason"] = f"Dynamically synthesized for your {skill_clean} background"
    drill_data["active"] = True
    now = datetime.now(timezone.utc)
    drill_data["created_at"] = now
    drill_data["updated_at"] = now

    if db is not None:
        try:
            db[DRILL_CATALOG_COLLECTION].update_one({"id": drill_data["id"]}, {"$set": drill_data}, upsert=True)
            skill_id = _catalog_id(skill_clean)
            if skill_id:
                db[SKILL_CATALOG_COLLECTION].update_one(
                    {"id": skill_id},
                    {"$setOnInsert": {
                        "id": skill_id,
                        "name": skill_clean,
                        "category": drill_data.get("category", "General"),
                        "aliases": [slug],
                        "active": True,
                        "created_at": now,
                        "updated_at": now
                    }},
                    upsert=True
                )
        except Exception as save_err:
            print(f"[save dynamic drill error] {save_err}")

    drill_data.pop("_id", None)
    if isinstance(drill_data.get("created_at"), datetime):
        drill_data["created_at"] = drill_data["created_at"].isoformat()
    if isinstance(drill_data.get("updated_at"), datetime):
        drill_data["updated_at"] = drill_data["updated_at"].isoformat()

    return drill_data


def build_personalized_drills_for_candidate(
    skills: list[str], resume_doc: dict = None, past_sessions: list = None,
    drill_catalog: list[dict] | None = None,
) -> list[dict]:
    """Select drills from the live catalog using candidate skills and growth areas, dynamically synthesizing missing drills."""
    skills_lower = {str(s).lower().strip() for s in (skills or []) if s}
    active_catalog = drill_catalog if drill_catalog is not None else get_active_drills()

    # Track past growth areas where user scored < 80
    weak_categories = set()
    if past_sessions:
        for s in past_sessions:
            score = s.get("score")
            cat = s.get("category")
            if cat and isinstance(score, (int, float)) and score < 80:
                weak_categories.add(cat)

    selected = []
    seen_ids = set()

    # Dynamically synthesize drills for candidate skills that have no matches in the catalog
    unmatched_skills = [
        sk for sk in (skills or [])
        if sk and not any(
            str(sk).lower().strip() in [ms.lower() for ms in d.get("match_skills", [])]
            for d in active_catalog
        )
    ]
    for un_skill in unmatched_skills[:2]:
        try:
            gen_drill = generate_dynamic_drill(un_skill)
            if gen_drill and gen_drill.get("id") not in seen_ids:
                selected.append(gen_drill)
                seen_ids.add(gen_drill["id"])
        except Exception:
            pass

    # Score each catalog drill based on how well it matches the candidate's skills
    scored_drills = []
    for drill in active_catalog:
        match_count = 0
        matched_skill_name = None
        for ms in drill.get("match_skills", []):
            if ms in skills_lower or any(ms in sk for sk in skills_lower):
                match_count += 1
                if not matched_skill_name:
                    matched_skill_name = ms.title()

        # Bonus if in a category the candidate previously struggled with
        if drill.get("category") in weak_categories:
            match_count += 2

        scored_drills.append((match_count, matched_skill_name, drill))

    # Sort descending by match relevance
    scored_drills.sort(key=lambda x: -x[0])

    # Guarantee at least 1 drill per major category for balanced readiness
    category_drills = {}
    for match_count, matched_skill, drill in scored_drills:
        cat = drill.get("category")
        if cat not in category_drills:
            category_drills[cat] = (matched_skill, drill)

    for cat, (matched_skill, drill) in category_drills.items():
        if drill["id"] not in seen_ids:
            item = dict(drill)
            if cat in weak_categories:
                item["recommendedReason"] = f"Triggered by your recent interview growth area in {cat.replace('_', ' ').title()}"
            elif matched_skill:
                item["recommendedReason"] = f"Customized for your {matched_skill} resume background"
            selected.append(item)
            seen_ids.add(drill["id"])

    # Fill up to 7-9 drills from the highest-matching remaining items
    for match_count, matched_skill, drill in scored_drills:
        if drill["id"] not in seen_ids and len(selected) < 9:
            item = dict(drill)
            if matched_skill:
                item["recommendedReason"] = f"Matched to your {matched_skill} experience"
            selected.append(item)
            seen_ids.add(drill["id"])

    return selected


def get_candidate_personalized_drills(user_id: str, force_refresh: bool = False) -> list[dict]:
    """Build personalized drills from the current catalog (no stale per-user cache)."""
    db = get_mongo_db()

    # Resolve candidate profile & active resume
    user = None
    resume_doc = None
    if db is not None:
        try:
            user = db.users.find_one({"$or": [{"_id": user_id}, {"id": user_id}]})
            resume_doc = db.candidate_resumes.find_one({"candidate_id": user_id, "is_active": True})
        except Exception:
            pass

    skills = []
    if user and user.get("skills_summary"):
        skills.extend(user.get("skills_summary"))
    if resume_doc and resume_doc.get("extracted_skills"):
        skills.extend(resume_doc.get("extracted_skills"))

    past_sessions = _load_practice_sessions(user_id)
    return build_personalized_drills_for_candidate(
        skills,
        resume_doc=resume_doc,
        past_sessions=past_sessions,
        drill_catalog=get_active_drills(),
    )




def _get_mongo_collection():
    """Return the practice_sessions collection using the shared MongoClient."""
    db = get_mongo_db()
    if db is None:
        return None
    return db[PRACTICE_MONGO_COLLECTION]


def _load_practice_sessions(user_id: str) -> list[dict]:
    """All persisted sessions for a candidate, newest first. Memoized per request."""
    cache_key = f"_practice_sessions_{user_id}"
    cached = getattr(g, cache_key, None)
    if cached is not None:
        return cached
    col = _get_mongo_collection()
    if col is None:
        result = []
    else:
        try:
            cursor = col.find({"userId": user_id}).sort("completedAt", -1)
            result = list(cursor)
        except Exception:
            traceback.print_exc()
            result = []
    try:
        setattr(g, cache_key, result)
    except Exception:
        pass
    return result


def _build_practice_stats(sessions: list[dict]) -> dict:
    """Derive candidate stats from persisted sessions only.

    Returns zeroes rather than placeholder numbers when there is no history,
    so the UI never displays invented performance data.
    """
    if not sessions:
        return {
            "totalDrillsCompleted": 0,
            "averageScore": 0,
            "totalPracticeMinutes": 0,
            "readinessPercentage": 0,
            "categoryBreakdown": {},
        }

    scores = [s.get("score") for s in sessions if isinstance(s.get("score"), (int, float))]
    total_minutes = sum(s.get("durationSeconds", 0) or 0 for s in sessions) / 60.0

    category_totals: dict[str, float] = {}
    for s in sessions:
        category = s.get("category")
        score = s.get("score")
        if category and isinstance(score, (int, float)):
            category_totals[category] = category_totals.get(category, 0.0) + score

    total_scored = sum(category_totals.values())
    breakdown = {
        category: round(total / total_scored * 100)
        for category, total in sorted(category_totals.items(), key=lambda kv: -kv[1])
    }

    average = round(sum(scores) / len(scores)) if scores else 0
    return {
        "totalDrillsCompleted": len(sessions),
        "averageScore": average,
        "totalPracticeMinutes": round(total_minutes),
        "readinessPercentage": average,
        "categoryBreakdown": breakdown,
    }


@candidate_bp.route("/api/v1/practice/drills", methods=["GET"])
@require_auth
def get_practice_drills():
    """List personalized practice drills dynamically generated for caller's resume & skills."""
    try:
        category = request.args.get("category", "ALL").upper()
        difficulty = request.args.get("difficulty", "ALL").upper()
        search = request.args.get("search", "").strip().lower()
        force_refresh = request.args.get("refresh", "false").lower() in ("true", "1")

        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401

        user_id = str(user.get("id") or user.get("_id"))
        sessions = _load_practice_sessions(user_id)

        # Retrieve or synthesize drills tailored to this student's skills & resume
        candidate_drills = get_candidate_personalized_drills(user_id, force_refresh=force_refresh)

        filtered = list(candidate_drills)
        if category != "ALL":
            filtered = [d for d in filtered if d.get("category") == category]
        if difficulty != "ALL":
            filtered = [d for d in filtered if d.get("difficulty") == difficulty]
        if search:
            def matches(drill: dict) -> bool:
                haystack = " ".join(
                    [
                        str(drill.get("title", "")),
                        str(drill.get("description", "")),
                        " ".join(drill.get("coreSkillsTested", []) or []),
                        " ".join(drill.get("match_skills", []) or []),
                    ]
                ).lower()
                return search in haystack

            filtered = [d for d in filtered if matches(d)]
            if not filtered and category == "ALL" and difficulty == "ALL" and len(search) > 1:
                # Skill-specific deep links (/candidate/practice?skill=React) can
                # hit zero matches even though the candidate would benefit from a
                # drill. Synthesize one on demand — generate_dynamic_drill is
                # cached in the catalog, so the cost is paid once per skill.
                try:
                    dynamic = generate_dynamic_drill(search)
                    if dynamic:
                        filtered = [dynamic]
                except Exception:
                    traceback.print_exc()

        best_by_drill: dict[str, float] = {}
        for session in sessions:
            drill_id = session.get("drillId")
            score = session.get("score")
            if not drill_id or not isinstance(score, (int, float)):
                continue
            best_by_drill[drill_id] = max(best_by_drill.get(drill_id, 0), float(score))

        # Recommend the weakest attempted drill the candidate has not mastered.
        attempted_scores = [
            s["score"] for s in sessions if isinstance(s.get("score"), (int, float))
        ]
        target_score = (
            round(sum(attempted_scores) / len(attempted_scores)) if attempted_scores else 80
        )

        drills = []
        for drill in filtered:
            item = {
                k: v for k, v in drill.items()
                if k not in (
                    "userBestScore", "recommendedReason", "candidate_id", "_id",
                    "active", "created_at", "updated_at", "updated_by",
                )
            }
            best = best_by_drill.get(drill["id"])
            if best is not None:
                item["userBestScore"] = round(best)
            if best is not None and best < target_score:
                item["recommendedReason"] = f"Strengthen identified growth area in {drill.get('title')}"
            else:
                item["recommendedReason"] = drill.get("recommendedReason") or "Targeted for your career growth"
            drills.append(item)

        return jsonify({
            "success": True,
            "drills": drills,
            "stats": _build_practice_stats(sessions),
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@candidate_bp.route("/api/v1/practice/sessions/evaluate-turn", methods=["POST"])
@require_auth
def evaluate_practice_turn():
    """Score a candidate answer with the real LLM and return a follow-up question.

    No heuristic fallback: if every configured LLM provider fails this returns
    502 rather than a fabricated score, consistent with app/services/llm_service.py.
    """
    try:
        from app.services.llm_service import LLMError, evaluate_answer
    except ImportError as exc:
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": "Evaluation service unavailable",
            "detail": str(exc),
        }), 503

    data = request.get_json(silent=True) or {}

    user = getattr(g, "user", None)
    if not user:
        user, _, _ = get_current_candidate(request)
    user_id = str(user.get("id") or user.get("_id")) if user else None
    if user_id and get_user_wallet_balance(user_id) <= 0:
        return jsonify({
            "success": False,
            "error": "Insufficient wallet balance. Your balance is 0 credits. Please recharge your wallet to continue practice.",
            "error_code": "INSUFFICIENT_CREDITS",
            "availableCredits": 0.0
        }), 402

    drill_id = data.get("drillId")
    drill = get_active_drill_by_id(drill_id) if drill_id else None
    if drill is None:
        return jsonify({"success": False, "error": f"Unknown drill '{drill_id}'"}), 404

    turn_index = data.get("turnIndex", 1)
    try:
        turn_index = int(turn_index)
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "turnIndex must be an integer"}), 400

    if turn_index < 1 or turn_index > PRACTICE_MAX_TURNS:
        return jsonify({
            "success": False,
            "error": f"turnIndex must be between 1 and {PRACTICE_MAX_TURNS}",
        }), 400

    answer = str(data.get("candidateAnswer", "") or "").strip()
    if not answer:
        return jsonify({"success": False, "error": "candidateAnswer is required"}), 400

    question = str(data.get("questionContext", "") or "").strip() or drill["sampleStarterQuestion"]

    try:
        evaluation = evaluate_answer(
            question=question,
            expected_concepts=list(drill.get("coreSkillsTested", []) or []),
            answer=answer,
            job_description=drill.get("description"),
            turn_index=turn_index,
        )
    except LLMError as exc:
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": "Scoring model is unavailable. Please retry shortly.",
            "detail": str(exc),
        }), 502
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "Failed to evaluate answer"}), 500

    is_final_turn = turn_index >= PRACTICE_MAX_TURNS
    follow_up = None if is_final_turn else evaluation.recommended_follow_up
    if follow_up:
        follow_up = str(follow_up).strip()

    feedback = evaluation.evaluator_notes or ""
    if evaluation.missing_concepts:
        feedback = f"{feedback}\n\nNot yet covered: {', '.join(evaluation.missing_concepts)}."

    return jsonify({
        "success": True,
        "evaluation": {
            "turnIndex": turn_index,
            "question": question,
            "userAnswer": answer,
            "scores": {
                "relevance": round(evaluation.relevance_score, 1),
                "depth": round(evaluation.depth_score, 1),
                "correctness": round(evaluation.correctness_score, 1),
            },
            "feedback": feedback,
            "followUpQuestion": follow_up,
            "isFinalTurn": is_final_turn,
            "modelUsed": evaluation.model_used,
        },
    }), 200


@candidate_bp.route("/api/v1/practice/sessions/finalize", methods=["POST"])
@require_auth
def finalize_practice_session():
    """Persist a completed drill session and return the updated stats."""
    data = request.get_json(silent=True) or {}
    drill_id = data.get("drillId")
    drill = get_active_drill_by_id(drill_id) if drill_id else None
    if drill is None:
        return jsonify({"success": False, "error": f"Unknown drill '{drill_id}'"}), 404

    turns = data.get("turns") or []
    if not isinstance(turns, list):
        return jsonify({"success": False, "error": "turns must be a list"}), 400

    scores = [
        t.get("scores", {}).get(k)
        for t in turns
        if isinstance(t, dict)
        for k in ("relevance", "depth", "correctness")
        if isinstance(t.get("scores", {}).get(k), (int, float))
    ]
    if not scores:
        return jsonify({
            "success": False,
            "error": "Cannot finalize a session with no scored turns",
        }), 400

    # LLM scores are 0-10; the UI presents them as a 0-100 percentage.
    overall = round(sum(scores) / len(scores) * 10)
    duration_seconds = max(0, int(data.get("durationSeconds") or 0))

    session_doc = {
        "userId": str(g.user["id"]),
        "userEmail": g.user.get("email"),
        "drillId": drill_id,
        "drillTitle": drill.get("title"),
        "category": drill.get("category"),
        "difficulty": drill.get("difficulty"),
        "score": overall,
        "durationSeconds": duration_seconds,
        "turns": turns,
        "completedAt": datetime.now(timezone.utc),
    }

    collection = _get_mongo_collection()
    if collection is None:
        return jsonify({
            "success": False,
            "error": "Practice storage is unavailable; this session was not saved.",
        }), 503

    try:
        collection.insert_one(session_doc)
    except Exception:
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": "Failed to save practice session",
        }), 500

    sessions = _load_practice_sessions(str(g.user["id"]))
    return jsonify({
        "success": True,
        "message": "Practice session finalized and readiness score updated.",
        "drillId": drill_id,
        "score": overall,
        "turnsProcessed": len(turns),
        "stats": _build_practice_stats(sessions),
    }), 200


@candidate_bp.route("/api/candidate/practice/history", methods=["GET"])
@require_auth
def get_candidate_practice_history():
    """Retrieve all past practice sessions and drills with evaluation scores for the logged-in candidate."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        user_id = str(user.get("id") or user.get("_id"))
        
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": True, "attempts": [], "practice_interviews": [], "stats": {}}), 200

        # 1. Fetch practice drills from practice_sessions collection
        cursor = db.practice_sessions.find({
            "$or": [{"userId": user_id}, {"userId": str(user_id)}, {"candidateId": user_id}, {"candidate_id": user_id}]
        }).sort("completedAt", -1).limit(50)
        
        attempts = []
        for doc in cursor:
            completed_val = doc.get("completedAt")
            if hasattr(completed_val, "isoformat"):
                c_str = completed_val.isoformat()
            else:
                c_str = str(completed_val or "")
            attempts.append({
                "id": str(doc.get("_id") or doc.get("id")),
                "drillId": doc.get("drillId"),
                "drillTitle": doc.get("drillTitle") or "Technical Practice Drill",
                "category": doc.get("category") or "TECHNICAL",
                "difficulty": doc.get("difficulty") or "MEDIUM",
                "score": doc.get("score") or 0,
                "durationSeconds": doc.get("durationSeconds") or 0,
                "turns": doc.get("turns") or [],
                "completedAt": c_str
            })
        
        # 2. Fetch practice mock interviews from interview_sessions
        mock_cursor = db.interview_sessions.find({
            "$or": [
                {"candidate_id": user_id, "session_type": "mock"},
                {"candidate_id": user_id, "config.is_practice": True},
                {"userId": user_id, "session_type": "mock"},
                {"userId": user_id, "config.is_practice": True}
            ]
        }).sort("created_at", -1).limit(20)
        
        practice_interviews = []
        for m in mock_cursor:
            m_id = str(m.get("id") or m.get("_id"))
            score = m.get("total_score") or m.get("score")
            practice_interviews.append({
                "sessionId": m_id,
                "roleTitle": m.get("role_title") or m.get("job_title") or "Technical Practice Interview",
                "companyName": m.get("company_name") or "Progeni Atlas Practice Drive",
                "status": m.get("status") or "scheduled",
                "scheduledAt": m.get("scheduled_at") or m.get("created_at"),
                "completedAt": m.get("completed_at") or m.get("ended_at"),
                "score": round(float(score)) if score is not None else None,
                "recommendation": m.get("final_recommendation"),
                "reportUrl": f"/candidate/interview/{m_id}/report",
                "lobbyUrl": f"/candidate/interview/{m_id}/lobby",
                "durationMinutes": m.get("duration_minutes", 10)
            })
        
        # 3. Calculate practice stats
        sessions_list = _load_practice_sessions(user_id)
        stats = _build_practice_stats(sessions_list)
        
        return jsonify({
            "success": True,
            "attempts": attempts,
            "practice_interviews": practice_interviews,
            "stats": stats
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500

