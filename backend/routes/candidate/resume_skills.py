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

from app.services.object_store import S3ObjectStore, resume_store_from_env
from core.http_utils import generic_500
from core.db import get_mongo_db
from core.security import _authenticate_request, resolve_user, require_auth, link_candidate_records_by_email
from core.simple_limiter import allow as _rate_allow, client_ip as _client_ip
from core.context import get_current_candidate
from core.constants import BASE_DIR, UPLOAD_DIR, TECH_SKILLS_TAXONOMY
from core.wallet import get_demo_quota, get_user_wallet_balance
from app.interview.core.scoring import resolve_recommendation
from app.interview.session_helpers import derive_job_context, session_has_scored_answers
from core.catalog import (
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION,
    get_active_drill_by_id, get_active_drills,
    get_active_skill_names, _catalog_rows, _catalog_id,
)
from app.services.llm_service import LLMError, evaluate_answer
from routes.candidate.blueprint import candidate_bp

from routes.candidate.dashboard_profile import (
    _candidate_owner_filter,
    _candidate_session_item,
    _find_authorized_resume,
    resume_proxy_url,
)
from routes.candidate.practice import (
    _build_practice_stats,
    _load_practice_sessions,
    get_candidate_personalized_drills,
)

# ------------------------------------------------------------------------------
# RESUME PARSER & SKILL EXTRACTION ENGINE
# ------------------------------------------------------------------------------

# Uses canonical TECH_SKILLS_TAXONOMY from core.constants

@candidate_bp.route("/api/candidate/skills/suggestions", methods=["GET"])
def get_skills_suggestions():
    """Return the active, database-managed skill catalog."""
    return jsonify({
        "success": True,
        "suggestions": get_active_skill_names()
    }), 200

def extract_skills_from_text(text: str) -> list[str]:
    if not text:
        return []
    found = []
    text_lower = text.lower()
    for skill in _catalog_rows("skills", active_only=True):
        name = str(skill.get("name", "")).strip()
        terms = [name, *(skill.get("aliases") or [])]
        if any(
            re.search(
                r'(?<![a-zA-Z0-9_\-\.])' + re.escape(str(term).lower()) + r'(?![a-zA-Z0-9_\-\.])',
                text_lower,
            )
            for term in terms
            if term
        ):
            display_name = "React" if name == "React.js" else ("Next.js" if name == "Next.js" else name)
            if display_name and display_name not in found:
                found.append(display_name)

    # Dynamic LLM skill discovery for niche or emergent engineering technologies
    if len(text.split()) > 30:
        try:
            from app.services import llm_service
            sys_msg = (
                "Extract technical software skills, languages, tools, databases, or frameworks explicitly stated in the text. "
                "Return a JSON array of strings only, e.g. [\"Rust\", \"Kafka\", \"GraphQL\"]."
            )
            prompt = f"Extract verified technical engineering skills from this resume text:\n{text[:2500]}"
            raw = llm_service.call_llm(prompt, system=sys_msg, temperature=0.1)
            parsed = llm_service._json_from(raw) if hasattr(llm_service, "_json_from") else json.loads(raw)
            if isinstance(parsed, list):
                db = get_mongo_db()
                now = datetime.now(timezone.utc)
                for sk in parsed:
                    if isinstance(sk, str) and len(sk.strip()) > 1:
                        clean_sk = sk.strip()
                        if clean_sk not in found:
                            found.append(clean_sk)
                            # Dynamically add to live skill catalog
                            if db is not None:
                                s_id = _catalog_id(clean_sk)
                                if s_id:
                                    db[SKILL_CATALOG_COLLECTION].update_one(
                                        {"id": s_id},
                                        {"$setOnInsert": {
                                            "id": s_id,
                                            "name": clean_sk,
                                            "category": "Discovered",
                                            "aliases": [],
                                            "active": True,
                                            "created_at": now,
                                            "updated_at": now
                                        }},
                                        upsert=True
                                    )
        except Exception:
            pass

    return found

def extract_text_and_skills_from_file(file_path: str, filename: str) -> tuple[str, list[str]]:
    text = ""
    lower_fn = filename.lower()
    try:
        if lower_fn.endswith(".pdf"):
            import pymupdf
            doc = pymupdf.open(file_path)
            pages = [page.get_text() for page in doc]
            text = "\n".join(pages)
        elif lower_fn.endswith((".docx", ".doc")):
            import docx
            doc = docx.Document(file_path)
            text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
        else:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
    except Exception as e:
        print(f"[ResumeParser] Text extraction error: {e}")

    skills = extract_skills_from_text(text)
    return text, skills


def _has_valid_document_magic(file_obj, ext: str) -> bool:
    """Inspect leading magic bytes of an uploaded file stream before saving/parsing."""
    stream = getattr(file_obj, "stream", file_obj)
    pos = stream.tell() if hasattr(stream, "tell") else None
    try:
        head = stream.read(512)
    finally:
        if pos is not None and hasattr(stream, "seek"):
            stream.seek(pos)
    if not head:
        return False
    if ext == ".pdf":
        return head.lstrip().startswith(b"%PDF-")
    if ext == ".docx":
        return head.startswith(b"PK\x03\x04")
    if ext == ".doc":
        return head.startswith(b"\xd0\xcf\x11\xe0") or head.startswith(b"PK\x03\x04")
    if ext in (".txt", ".md"):
        if b"\x00" in head:
            return False
        try:
            head.decode("utf-8")
            return True
        except UnicodeDecodeError:
            return False
    return False


def _resume_mime_type(ext: str) -> str:
    if ext == ".pdf":
        return "application/pdf"
    if ext == ".docx":
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if ext == ".doc":
        return "application/msword"
    return "application/octet-stream"


@candidate_bp.route("/api/candidate/resume/presign", methods=["POST"])
@require_auth
def presign_candidate_resume_upload():
    """Issue a direct presigned R2/S3 PUT URL for candidate resume upload."""
    if not _rate_allow(f"resume-presign:{_client_ip(request)}", 20, 300):
        return jsonify({"error": "Too many presign requests. Please wait a few minutes."}), 429

    user = getattr(g, "user", None)
    if not user:
        return jsonify({"error": "Authentication required"}), 401

    from werkzeug.utils import secure_filename

    data = request.get_json(silent=True) or {}
    raw_name = str(data.get("fileName") or "resume.pdf")
    file_name = secure_filename(raw_name) or "resume.pdf"
    ext = os.path.splitext(file_name)[1].lower()
    if ext not in {".pdf", ".docx", ".doc"}:
        return jsonify({"error": f"Invalid file format '{ext}'. Only PDF and Word documents are permitted."}), 400

    mime_type = str(data.get("contentType") or _resume_mime_type(ext)).strip().lower()
    candidate_id = str(user.get("id") or user.get("_id"))
    res_id = str(uuid.uuid4())
    storage_key = f"{candidate_id}/{res_id}_{file_name}"

    store = resume_store_from_env()
    upload_url = store.presign_put(storage_key, content_type=mime_type, expires=900)
    if not upload_url:
        return jsonify({
            "success": True,
            "mode": "multipart",
            "storageKey": storage_key,
            "uploadUrl": None,
        }), 200
    return jsonify({
        "success": True,
        "mode": "presigned_put",
        "resumeId": res_id,
        "storageKey": storage_key,
        "uploadUrl": upload_url,
        "contentType": mime_type,
        "expiresInSeconds": 900,
    }), 200


@candidate_bp.route("/api/candidate/resume", methods=["GET", "POST"])
@require_auth
def candidate_resume_endpoint():
    """Handle resume retrieval (GET) or resume upload, automated text/skills extraction, and cloud sync (POST)."""
    user = getattr(g, "user", None)
    if not user:
        return jsonify({"success": False, "error": "Authentication required"}), 401

    if request.method == "GET":
        try:
            db = get_mongo_db()
            _, resume_doc, skills = get_current_candidate(request)

            candidate_id = str(user.get("id") or user.get("_id"))
            candidate_email = (user.get("email") or "").strip().lower()

            resumes = []
            if db is not None and candidate_id:
                filter_conds = [{"candidate_id": candidate_id}]
                if candidate_email:
                    filter_conds.append({"candidate_email": candidate_email})
                docs = list(db.candidate_resumes.find(
                    {"$or": filter_conds}
                ).sort("uploaded_at", -1))
                for r in docs:
                    f_size = r.get("file_size_bytes") or r.get("file_size") or 0
                    size_fmt = f"{round(f_size / 1024, 1)} KB" if f_size < 1024 * 1024 else f"{round(f_size / (1024 * 1024), 2)} MB"
                    resumes.append({
                        "id": str(r.get("id") or r.get("_id")),
                        "file_name": r.get("file_name", "Resume.pdf"),
                        "fileName": r.get("file_name", "Resume.pdf"),
                        "file_size": f_size,
                        "file_size_bytes": f_size,
                        "fileSizeBytes": f_size,
                        "fileSizeFormatted": size_fmt,
                        "file_url": resume_proxy_url(r),
                        "fileUrl": resume_proxy_url(r),
                        "status": "PARSED",
                        "is_active": r.get("is_active", True),
                        "isActive": r.get("is_active", True),
                        "uploaded_at": r.get("uploaded_at", datetime.now(timezone.utc).isoformat()),
                        "uploadedAt": r.get("uploaded_at", datetime.now(timezone.utc).isoformat()),
                        "extracted_skills": r.get("extracted_skills", []),
                        "extractedSkills": r.get("extracted_skills", [])
                    })

            if not resumes and resume_doc:
                f_size = resume_doc.get("file_size_bytes", 0)
                size_fmt = f"{round(f_size / 1024, 1)} KB" if f_size < 1024 * 1024 else f"{round(f_size / (1024 * 1024), 2)} MB"
                resumes.append({
                    "id": str(resume_doc.get("id") or resume_doc.get("_id")),
                    "file_name": resume_doc.get("file_name", "Resume.pdf"),
                    "fileName": resume_doc.get("file_name", "Resume.pdf"),
                    "file_size": f_size,
                    "file_size_bytes": f_size,
                    "fileSizeBytes": f_size,
                    "fileSizeFormatted": size_fmt,
                    "file_url": resume_proxy_url(resume_doc),
                    "fileUrl": resume_proxy_url(resume_doc),
                    "status": "PARSED",
                    "is_active": True,
                    "isActive": True,
                    "uploaded_at": resume_doc.get("uploaded_at"),
                    "uploadedAt": resume_doc.get("uploaded_at"),
                    "extracted_skills": resume_doc.get("extracted_skills", []),
                    "extractedSkills": resume_doc.get("extracted_skills", [])
                })

            return jsonify(resumes), 200
        except Exception as e:
            traceback.print_exc()
            return jsonify({"error": "An unexpected error occurred"}), 500

    # POST: Upload resume file, extract skills, and persist to MongoDB
    try:
        if not _rate_allow(f"resume-upload:{_client_ip(request)}", 15, 300):
            return jsonify({"error": "Too many resume upload attempts. Please wait a few minutes."}), 429

        # Pre-auth verification before accepting file write to disk
        db = get_mongo_db()
        user = getattr(g, "user", None) or resolve_user(request)
        if not user:
            user, _, _ = get_current_candidate(request)
        if not user:
            return jsonify({"error": "Authentication required to upload a resume"}), 401

        candidate_id = str(user.get("id") or user.get("_id"))
        res_id = str(uuid.uuid4())
        store = resume_store_from_env()
        is_s3_store = isinstance(store, S3ObjectStore)
        storage_key = None
        storage_backend = "s3" if is_s3_store else "local"
        file_bytes = None

        if 'file' in request.files:
            file = request.files['file']
            from werkzeug.utils import secure_filename
            raw_name = file.filename or "resume.pdf"
            file_name = secure_filename(raw_name) or f"resume_{int(time.time())}.pdf"

            # Strict extension & MIME validation
            ext = os.path.splitext(file_name)[1].lower()
            allowed_exts = {".pdf", ".docx", ".doc"}
            if ext not in allowed_exts:
                return jsonify({"error": f"Invalid file format '{ext}'. Only PDF and Word documents (.pdf, .docx, .doc) are permitted."}), 400

            content_type = (file.content_type or "").strip().lower()
            allowed_mimes = os.environ.get(
                "ALLOWED_RESUME_MIME",
                "application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword"
            ).split(",")
            allowed_mimes = [m.strip().lower() for m in allowed_mimes if m.strip()]
            if content_type and allowed_mimes and content_type not in allowed_mimes and content_type != "application/octet-stream":
                return jsonify({"error": f"Unsupported file MIME type '{content_type}'."}), 400
            if not _has_valid_document_magic(file, ext):
                return jsonify({"error": "File contents do not match the declared document format."}), 400

            file_bytes = file.read()
            file_size = len(file_bytes)
            if file_size > 5 * 1024 * 1024:
                return jsonify({"error": "Resume file exceeds the 5 MB limit."}), 400

            storage_key = f"{candidate_id}/{res_id}_{file_name}"
            mime_type = _resume_mime_type(ext)
            stored_uri = store.put(storage_key, file_bytes, content_type=mime_type)
            file_url = store.url(storage_key) or stored_uri
        else:
            from werkzeug.utils import secure_filename

            data = request.get_json(silent=True) or {}
            file_name = secure_filename(str(data.get("fileName") or "").strip()) or str(data.get("fileName") or "").strip()
            if not file_name:
                return jsonify({"error": "Resume file or valid fileName is required"}), 400
            file_size = int(data.get("fileSizeBytes") or 0)
            req_key = str(data.get("storageKey") or "").strip()
            if req_key:
                if not req_key.startswith(f"{candidate_id}/") or ".." in req_key:
                    return jsonify({"error": "Invalid storageKey for candidate account"}), 403
                storage_key = req_key
                file_bytes = store.get(storage_key)
                if file_bytes is not None:
                    file_size = len(file_bytes)
                file_url = store.url(storage_key) or str(data.get("fileUrl") or "").strip() or None
            else:
                file_url = str(data.get("fileUrl") or "").strip() or None

        parsed_text = ""
        extracted_skills = []
        if file_bytes:
            import tempfile
            ext_suffix = os.path.splitext(file_name)[1].lower() or ".pdf"
            tmp = tempfile.NamedTemporaryFile(suffix=ext_suffix, delete=False)
            tmp_path = tmp.name
            try:
                tmp.write(file_bytes)
                tmp.close()
                parsed_text, extracted_skills = extract_text_and_skills_from_file(tmp_path, file_name)
            finally:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        size_fmt = f"{round(file_size / 1024, 1)} KB" if file_size < 1024 * 1024 else f"{round(file_size / (1024 * 1024), 2)} MB"

        if db is not None:
            candidate_email = (user.get("email") or "").strip().lower()
            # Tenant scope for every downstream search/vector copy. Individual
            # candidates may have no org; such resumes are simply not returned
            # to org-scoped recruiter search.
            org_id = str(user.get("org_id") or user.get("orgId") or "").strip()

            db.candidate_resumes.update_many(
                {"$or": [{"candidate_id": candidate_id}, {"candidate_email": candidate_email}]},
                {"$set": {"is_active": False}}
            )
            now_iso = datetime.now(timezone.utc).isoformat()
            db.candidate_resumes.insert_one({
                "id": res_id,
                "candidate_id": candidate_id,
                "candidate_email": candidate_email,
                "org_id": org_id or None,
                "file_name": file_name,
                "file_size_bytes": file_size,
                "file_url": file_url,
                "file_basename": os.path.basename(storage_key) if storage_key else (os.path.basename(file_url or "") or None),
                "storage": storage_backend if storage_key else "metadata",
                "storage_key": storage_key,
                "mime_type": _resume_mime_type(os.path.splitext(file_name)[1].lower()),
                "parsed_text": parsed_text,
                "extracted_skills": extracted_skills,
                "is_active": True,
                "uploaded_at": now_iso
            })

            # Embed this resume for semantic search in the background (bounded
            # pool; never blocks or fails the upload).
            try:
                from core.semantic_search import schedule_resume_embedding
                schedule_resume_embedding({
                    "id": res_id,
                    "candidate_id": candidate_id,
                    "candidate_email": candidate_email,
                    "org_id": org_id or None,
                    "parsed_text": parsed_text,
                    "extracted_skills": extracted_skills,
                    "file_name": file_name,
                })
            except Exception:
                pass

            # Sync extracted skills into candidate user profile if available
            if extracted_skills and user:
                curr_skills = user.get("skills_summary") or []
                combined = list(dict.fromkeys(curr_skills + extracted_skills))
                db.users.update_one({"_id": user["_id"]}, {"$set": {"skills_summary": combined}})

            # Retention: keep only the most recent resume per candidate
            try:
                from core.resume_retention import retain_recent_resumes
                retention = retain_recent_resumes(candidate_id, candidate_email, keep=2)
                if retention.get("removed_docs"):
                    print(f"[ResumeRetention] dropped {retention['removed_docs']} older resume(s) for candidate {candidate_id[:8]}…")
            except Exception as retention_err:
                print(f"[ResumeRetention] Warning: {retention_err}")

            # Invalidate old practice drills so newly extracted resume skills build fresh drills
            try:
                db.candidate_drills.delete_many({"candidate_id": candidate_id})
            except Exception:
                pass

            return jsonify({
                "success": True,
                "message": f"Resume parsed and synchronized successfully! Extracted {len(extracted_skills)} technical skills.",
                "extractedSkills": extracted_skills,
                "extracted_skills": extracted_skills,
                "resume": {
                    "id": res_id,
                    "fileName": file_name,
                    "file_name": file_name,
                    "file_size_bytes": file_size,
                    "fileSizeBytes": file_size,
                    "fileSizeFormatted": size_fmt,
                    "fileUrl": resume_proxy_url({"id": res_id, "file_url": file_url, "storage_key": storage_key}),
                    "file_url": resume_proxy_url({"id": res_id, "file_url": file_url, "storage_key": storage_key}),
                    "storage": storage_backend if storage_key else "metadata",
                    "storageKey": storage_key,
                    "uploadedAt": now_iso,
                    "uploaded_at": now_iso,
                    "status": "PARSED",
                    "isActive": True,
                    "is_active": True,
                    "extractedSkills": extracted_skills,
                    "extracted_skills": extracted_skills
                }
            }), 200

        return jsonify({
            "success": True,
            "message": "Resume uploaded successfully!",
            "extractedSkills": extracted_skills,
            "resume": {
                "id": str(uuid.uuid4()),
                "fileName": file_name,
                "file_name": file_name,
                "file_size_bytes": file_size,
                "fileSizeFormatted": size_fmt,
                "fileUrl": file_url,
                "uploadedAt": datetime.now(timezone.utc).isoformat(),
                "status": "PARSED",
                "isActive": True,
                "extractedSkills": extracted_skills
            }
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/resume-parse", methods=["POST"])
def parse_candidate_resume_preview():
    """Instant pre-registration parsing endpoint to extract text and skills from uploaded resume."""
    try:
        if not _rate_allow(f"resume-parse:{_client_ip(request)}", 10, 300):
            return jsonify({"error": "Too many resume parse requests. Please wait a few minutes."}), 429

        saved_path = None
        file_name = "resume.pdf"
        file_size = 0

        if 'file' in request.files:
            file = request.files['file']
            raw_name = file.filename or "resume.pdf"
            # Sanitize: strip path components, keep only safe characters
            from werkzeug.utils import secure_filename
            safe_name = secure_filename(raw_name) or "resume.pdf"
            ext = os.path.splitext(safe_name)[1].lower()
            if ext not in (".pdf", ".doc", ".docx", ".txt", ".md"):
                return jsonify({"error": "Unsupported file type. Please upload a PDF, DOC, DOCX or TXT resume."}), 400
            if not _has_valid_document_magic(file, ext):
                return jsonify({"error": "File contents do not match the declared document format."}), 400

            resumes_dir = os.path.join(UPLOAD_DIR, "resumes")
            os.makedirs(resumes_dir, exist_ok=True)
            saved_path = os.path.join(resumes_dir, f"temp_{int(time.time())}_{uuid.uuid4().hex[:8]}_{safe_name}")
            file.save(saved_path)
            file_size = os.path.getsize(saved_path)
            MAX_RESUME_BYTES = 5 * 1024 * 1024
            if file_size > MAX_RESUME_BYTES:
                try:
                    os.remove(saved_path)
                except OSError:
                    pass
                return jsonify({"error": "Resume file exceeds the 5 MB limit."}), 400
            file_name = safe_name
        else:
            data = request.get_json(silent=True) or {}
            file_name = data.get("fileName", "resume.pdf")
            file_size = data.get("fileSizeBytes", 0)

        parsed_text = ""
        extracted_skills = []
        if saved_path and os.path.exists(saved_path):
            try:
                parsed_text, extracted_skills = extract_text_and_skills_from_file(saved_path, file_name)
            finally:
                # Temp pre-registration file is single-use — never retain resume PII on disk
                try:
                    os.remove(saved_path)
                except OSError:
                    pass

        size_fmt = f"{round(file_size / 1024, 1)} KB" if file_size < 1024 * 1024 else f"{round(file_size / (1024 * 1024), 2)} MB"

        return jsonify({
            "success": True,
            "status": "PARSED",
            "fileName": file_name,
            "file_name": file_name,
            "fileSizeBytes": file_size,
            "fileSizeFormatted": size_fmt,
            "extractedSkills": extracted_skills,
            "extracted_skills": extracted_skills,
            "skillsCount": len(extracted_skills),
            "previewSnippet": (parsed_text[:300] + "...") if len(parsed_text) > 300 else parsed_text
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/diagnostics", methods=["POST"])
@require_auth
def log_hardware_diagnostics():
    """Log WebRTC pre-flight hardware diagnostic results to MongoDB Atlas."""
    try:
        data = request.get_json(silent=True, force=True) or {}
        mic_status = data.get("micStatus", "passed")
        camera_status = data.get("cameraStatus", "passed")
        latency_ms = data.get("latencyMs", 35)
        user_agent = request.headers.get("User-Agent", "")

        user = getattr(g, "user", None) or {}
        candidate_email = str(user.get("email") or "").strip().lower()

        doc = {
            "diagnosticId": str(uuid.uuid4()),
            "candidateEmail": candidate_email,
            "micStatus": mic_status,
            "cameraStatus": camera_status,
            "latencyMs": latency_ms,
            "browser": user_agent,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        try:
            db = get_mongo_db()
            if db is not None:
                db.hardware_diagnostics.insert_one(doc)
        except Exception as mongo_err:
            print(f"[Diagnostics] MongoDB log warning: {mongo_err}")

        return jsonify({
            "success": True,
            "diagnosticId": doc["diagnosticId"],
            "loggedAt": doc["timestamp"],
            "status": "HEALTHY" if mic_status == "passed" and camera_status == "passed" else "ATTENTION_REQUIRED"
        }), 200
    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500




# ------------------------------------------------------------------------------
# CANDIDATE INTERVIEWS & SKILL INSIGHTS ENDPOINTS
# ------------------------------------------------------------------------------

@candidate_bp.route("/api/candidate/interviews", methods=["GET"])
@require_auth
def get_candidate_interviews():
    """Fetch candidate scheduled interviews, completed session history, recordings & reports dynamically."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        db = get_mongo_db()
        _, resume_doc, skills = get_current_candidate(request)
        user_id = str(user.get("id") or user.get("_id"))
        user_email = (user.get("email") or "").strip().lower()

        upcoming = []
        completed = []

        owner_filter = _candidate_owner_filter(user_id, user_email)
        if db is not None and owner_filter:
            cursor = db.interview_sessions.find(
                owner_filter,
                {"questions": 0, "proctoring_events": 0, "raw_transcript": 0, "code_snippets": 0, "submitted_code": 0},
            ).sort("created_at", -1).limit(40)
            terminal_statuses = {"completed", "evaluated", "expired", "cancelled", "canceled", "terminated", "closed", "finished"}
            for s in cursor:
                status = str(s.get("status") or "scheduled").strip().lower()
                if status in ("completed", "evaluated"):
                    item = _candidate_session_item(s, skills, completed=True)
                    if item:
                        completed.append(item)
                elif status not in terminal_statuses:
                    item = _candidate_session_item(s, skills, completed=False)
                    if item:
                        upcoming.append(item)

        return jsonify({
            "success": True,
            "upcoming": upcoming,
            "completed": completed
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/competencies", methods=["GET"])
@require_auth
def get_candidate_competencies():
    """Canonical competency profile aggregated from completed interview scorecards."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        user_id = str(user.get("id") or user.get("_id") or "")
        user_email = (user.get("email") or "").strip().lower()

        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        query: dict = {"status": {"$in": ["completed", "COMPLETED"]}}
        owners = [{"candidate_id": user_id}] if user_id else []
        if user_email:
            owners.append({"candidate_email": user_email})
        if owners:
            query["$or"] = owners
        sessions = list(
            db.interview_sessions.find(query, {"_id": 0, "scorecard": 1, "created_at": 1})
            .sort("created_at", -1)
            .limit(20)
        )

        from app.interview.core.competencies import aggregate_competencies
        profile = aggregate_competencies([session.get("scorecard") for session in sessions])
        return jsonify({"success": True, **profile}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@candidate_bp.route("/api/candidate/skills", methods=["GET"])
@candidate_bp.route("/api/candidate/skill-insights", methods=["GET"])
@require_auth
def get_candidate_skill_insights():
    """Fetch candidate skill matrix, technical competency scores, and AI improvement recommendations dynamically."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        _, resume_doc, skills = get_current_candidate(request)
        user_id = str(user.get("id") or user.get("_id"))
        user_email = (user.get("email") or "").strip().lower()

        db = get_mongo_db()
        completed_sessions = []
        if db is not None and (user_id or user_email):
            filter_q = {"status": {"$in": ["completed", "COMPLETED"]}}
            or_conds = []
            if user_id:
                or_conds.extend([{"candidate_id": user_id}, {"candidate_id": str(user_id)}])
            if user_email:
                or_conds.append({"candidate_email": user_email})
            if or_conds:
                filter_q["$or"] = or_conds
            completed_sessions = list(
                db.interview_sessions.find(
                    filter_q,
                    {
                        "scorecard": 1,
                        "created_at": 1,
                        "job_title": 1,
                        "role_title": 1,
                        "target_position": 1,
                        "skills": 1,
                    },
                )
                .sort("created_at", -1)
                .limit(50)
            )

        # Check practice drills
        practice_sessions = _load_practice_sessions(user_id) if user_id else []
        practice_stats = _build_practice_stats(practice_sessions)

        # Aggregate competencies and scores from real completed interview scorecards
        competency_map = {}
        session_scores = []

        for session in completed_sessions:
            scorecard = session.get("scorecard")
            if not isinstance(scorecard, dict):
                continue
            sc_score = scorecard.get("overall_score")
            if sc_score is not None and isinstance(sc_score, (int, float)):
                session_scores.append(float(sc_score))

            for comp in scorecard.get("competencies", []):
                c_name = comp.get("competency") or comp.get("name")
                c_score = comp.get("score")
                if not c_name or c_score is None:
                    continue
                c_name = str(c_name).strip()
                if c_name not in competency_map:
                    competency_map[c_name] = {
                        "name": c_name,
                        "scores": [],
                        "evidence": comp.get("evidence", ""),
                        "sources": ["interview"]
                    }
                competency_map[c_name]["scores"].append(float(c_score))

        # Build dynamic competencies list (normalized to the canonical taxonomy
        # so rubric keys, LLM topic names and stage labels share one bucket).
        from app.interview.core.competencies import normalize_competency

        grouped_competencies: dict = {}
        for c_name, data in competency_map.items():
            normalized = normalize_competency(c_name)
            entry = grouped_competencies.setdefault(normalized["id"], {
                "name": normalized["label"],
                "scores": [],
                "evidence": data.get("evidence", ""),
                "sources": data.get("sources", ["interview"]),
            })
            entry["scores"].extend(data["scores"])
            if not entry["evidence"] and data.get("evidence"):
                entry["evidence"] = data["evidence"]

        competencies = []
        for c_id, data in grouped_competencies.items():
            avg_c = round(sum(data["scores"]) / len(data["scores"]))
            lvl = (
                "Master" if avg_c >= 90
                else "Expert" if avg_c >= 80
                else "Advanced" if avg_c >= 70
                else "Proficient" if avg_c >= 60
                else "Needs Growth"
            )
            competencies.append({
                "id": c_id,
                "name": data["name"],
                "score": avg_c,
                "benchmark": 80,
                "level": lvl,
                "sources": data["sources"],
                "evidence": data["evidence"]
            })

        # Calculate overall readiness
        overall_readiness = None
        readiness_tier = "Not evaluated"

        if session_scores:
            overall_readiness = round(sum(session_scores) / len(session_scores))
            if overall_readiness >= 85:
                readiness_tier = "Senior Level Ready"
            elif overall_readiness >= 75:
                readiness_tier = "Mid-Level Engineer"
            elif overall_readiness >= 60:
                readiness_tier = "Associate Ready"
            else:
                readiness_tier = "Developing Foundations"
        elif practice_stats.get("totalDrillsCompleted", 0) > 0:
            overall_readiness = round(practice_stats.get("averageScore", 75))
            readiness_tier = "Practice Evaluated"

        # Demo-ready skill scoring: for each resume skill, compute a 0-5 mark
        # from tagged practice-drill sessions (drill catalog match_skills /
        # coreSkillsTested) plus interview scorecard competency evidence that
        # shares the same stem. Skills without evidence render as 0 stars.
        def _norm(value) -> str:
            return str(value).strip().lower()

        def _skill_matches(candidate_skill: str, tag: str) -> bool:
            return bool(candidate_skill) and (
                candidate_skill == tag
                or candidate_skill in tag
                or tag in candidate_skill
            )

        try:
            drill_catalog = get_active_drills()
        except Exception:
            drill_catalog = []
        drill_index = {d.get("id"): d for d in drill_catalog if isinstance(d, dict) and d.get("id")}

        # Aggregate practice evidence per skill tag (lowercased)
        practice_evidence: dict[str, list[float]] = {}
        for session in practice_sessions:
            drill_id = session.get("drillId")
            score = session.get("score")
            if drill_id is None or not isinstance(score, (int, float)):
                continue
            drill = drill_index.get(str(drill_id))
            if not drill:
                continue
            tags = set()
            for key in ("match_skills", "coreSkillsTested"):
                for item in (drill.get(key) or []):
                    tags.add(_norm(item))
            for raw_skill in skills:
                sk = _norm(raw_skill)
                if not any(_skill_matches(sk, tag) for tag in tags):
                    continue
                practice_evidence.setdefault(sk, []).append(float(score))

        # Aggregate interview evidence per skill (normalized lower)
        interview_evidence: dict[str, list[float]] = {}
        for c_name, data in competency_map.items():
            cl = _norm(c_name)
            for raw_skill in skills:
                sk = _norm(raw_skill)
                if _skill_matches(sk, cl):
                    interview_evidence.setdefault(sk, []).extend(data["scores"])

        def _stars(scores: list[float]) -> float:
            if not scores:
                return 0.0
            return max(0.0, min(5.0, round(sum(scores) / len(scores) / 20.0, 1)))

        def _level(out_of_5: float) -> str:
            if out_of_5 >= 4.5:
                return "Expert"
            if out_of_5 >= 3.5:
                return "Advanced"
            if out_of_5 >= 2.5:
                return "Competent"
            if out_of_5 >= 1.5:
                return "Developing"
            if out_of_5 >= 0.5:
                return "Learning"
            return "Unexplored"

        # Build per-skill rows with 0-5 scores for the candidate skills page
        formatted_skills = []
        for raw_skill in skills:
            sk = _norm(raw_skill)
            practice_scores = practice_evidence.get(sk, [])
            interview_scores = interview_evidence.get(sk, [])
            all_scores = practice_scores + interview_scores
            out_of_5 = _stars(all_scores)
            sources = []
            if interview_scores:
                sources.append("interview")
            if practice_scores:
                sources.append("practice")
            formatted_skills.append({
                "name": str(raw_skill),
                "category": "resume",
                "scoreOutOf5": out_of_5,
                "level": _level(out_of_5),
                "assessed": bool(all_scores),
                "sources": sources,
                "sessionsCount": len(practice_scores),
                "interviewEvidenceCount": len(interview_scores),
            })

        personalized = get_candidate_personalized_drills(user_id) if user_id else []
        recommended_drills = [
            {
                "title": d.get("title"),
                "category": str(d.get("category", "")).replace("_", " ").title(),
                "estimatedTime": f"{d.get('estimatedMinutes', 10)} min",
                "difficulty": str(d.get("difficulty", "INTERMEDIATE")).capitalize(),
            }
            for d in personalized[:2]
        ]

        return jsonify({
            "success": True,
            "overallReadinessScore": overall_readiness,
            "readinessTier": readiness_tier,
            "competencies": competencies,
            "skills": formatted_skills,
            "recommendedDrills": recommended_drills
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500

