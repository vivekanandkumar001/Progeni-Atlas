"""
Progeni Atlas — Interview Media, Recording, Coding & Dossier Routes
====================================================================
Split out of `app.interview.routes` to keep route modules cohesive and
eliminate redundant `interview_sessions` queries when `@require_session_access`
has already loaded `g.session_document`.
"""
from __future__ import annotations

import asyncio
import html as html_lib
import logging
import os
import queue
import tempfile
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone

from flask import Response, g, jsonify, request

from app.interview.blueprint import interview_bp
from app.interview.coding_service import get_or_generate_session_coding_problem
from app.interview.core.persona import INTERVIEWER_NAME, INTERVIEWER_TITLE
from app.interview.core.scoring import resolve_recommendation
from core.constants import DISCLOSED_PROCTORING_EVENTS as DISCLOSED_COUNTER_EVENTS
from app.interview.session_helpers import (
    _caller_is_internal,
    _map_history_turn_reviews,
    _turn_has_scored_answer,
    derive_job_context,
    legacy_room_enabled,
    terminal_session_error,
)
from app.interview.tts_service import (
    _cache_tts_audio,
    _generate_gemini_tts,
    _generate_openai_tts,
    _sanitize_text_for_speech,
    _tts_cache_get,
    _tts_cache_key,
    generate_speech_audio,
)
from app.services.code_execution_service import execute_sandbox_code
from core.context import get_current_candidate
from core.db import get_mongo_db
from core.http_utils import generic_500
from core.security import _authenticate_request, require_session_access, resolve_user

logger = logging.getLogger("progeni_atlas.interview_media_routes")

CODE_RUN_LANGUAGES = frozenset({"python", "py", "python3", "javascript", "js"})


def _session_doc_from_g(session_id: str) -> dict | None:
    doc = getattr(g, "session_document", None)
    if isinstance(doc, dict):
        return doc
    db = get_mongo_db()
    if db is None:
        return None
    return db.interview_sessions.find_one(
        {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
    )


def _authorize_session_report_caller(session_doc: dict, denied_message: str):
    """Verify JWT and enforce candidate ownership, org scoping, or super_admin DB role."""
    claims, err = _authenticate_request()
    if err or not claims or not claims.get("sub"):
        return jsonify({"error": "Authentication required", "status": 401}), 401

    caller_id = str(claims.get("sub"))
    fresh_user = resolve_user(caller_id) or {}
    caller_role = str(fresh_user.get("role") or "").lower()
    if caller_role == "super_admin":
        return None

    cand_id = str(session_doc.get("candidate_id") or session_doc.get("userId") or "")
    rec_id = str(session_doc.get("recruiter_id") or "")
    cand_em = str(session_doc.get("candidate_email") or "").lower()
    caller_em = str(fresh_user.get("email") or claims.get("email") or "").lower()
    caller_org = str(fresh_user.get("org_id") or fresh_user.get("orgId") or "").strip()
    sess_org = str(session_doc.get("org_id") or session_doc.get("orgId") or "").strip()
    is_org_staff = (
        caller_role in ("recruiter", "admin", "org_admin", "hr")
        and caller_org
        and sess_org
        and caller_org == sess_org
    )
    if is_org_staff or caller_id == cand_id or caller_id == rec_id or (caller_em and caller_em == cand_em):
        return None
    return jsonify({"error": denied_message, "status": 403}), 403


@interview_bp.route("/api/interview/<session_id>/speak/stream", methods=["POST"])
@require_session_access
def interview_speak_stream_route(session_id):
    """Streaming TTS (retired for legacy turn-based /room)."""
    if not legacy_room_enabled():
        return jsonify({
            "error": "Legacy turn-based TTS route has been retired. Use /room-agent WebSocket audio.",
            "error_code": "LEGACY_ROOM_RETIRED",
            "targetUrl": f"/candidate/interview/{session_id}/room-agent",
        }), 410
    try:
        data = request.get_json(silent=True) or {}
        text = (data.get("text") or "").strip()
        voice = str(data.get("voice") or "default").strip().lower() or "default"
        if voice not in ("default", "en", "hinglish"):
            voice = "default"
        if not text:
            return jsonify({"error": "No text provided"}), 400

        doc = _session_doc_from_g(session_id) or {}
        _tts_org = doc.get("org_id") or doc.get("organization_id")
        _tts_user = doc.get("candidate_id")

        sanitized_full = _sanitize_text_for_speech(text)
        sanitized = sanitized_full[:4096]
        started = time.perf_counter()

        def _emit_stream_meter(provider: str, model: str, status: str) -> None:
            try:
                from core.voice_metering import emit_tts_event

                emit_tts_event(
                    provider=provider,
                    model=model,
                    status=status,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    characters=len(sanitized_full),
                    session_id=session_id,
                    organization_id=_tts_org,
                    user_id=_tts_user,
                )
            except Exception as exc:
                logger.debug("_emit_stream_meter: emit_tts_event failed: %s", exc)

        cache_key = _tts_cache_key(text, voice)
        cached = _tts_cache_get(cache_key)
        if cached:
            cached_bytes = cached[0] if isinstance(cached, tuple) else cached
            cached_mime = cached[1] if isinstance(cached, tuple) and len(cached) > 1 else "audio/mpeg"
            if isinstance(cached_bytes, (bytes, bytearray)) and cached_bytes:
                _emit_stream_meter("memory-cache", "in-memory", "success")
                return Response(bytes(cached_bytes), mimetype=cached_mime)

        edge_voice = (
            os.environ.get("EDGE_TTS_HINGLISH_VOICE", "en-IN-NeerjaNeural")
            if voice == "hinglish"
            else os.environ.get("EDGE_TTS_VOICE", "en-US-AvaNeural")
        )

        q: queue.Queue[object] = queue.Queue(maxsize=512)
        _DONE = object()
        stream_state = {"error": False}

        def producer() -> None:
            async def _collect() -> None:
                import edge_tts

                comm = edge_tts.Communicate(sanitized, edge_voice, rate="-2%", pitch="+0Hz")
                async for chunk in comm.stream():
                    if chunk.get("type") == "audio" and chunk.get("data"):
                        q.put(chunk["data"])

            try:
                asyncio.run(asyncio.wait_for(_collect(), timeout=8.0))
            except Exception as prod_err:
                stream_state["error"] = True
                logger.warning("[TTS stream producer] %s", prod_err)
            finally:
                q.put(_DONE)

        threading.Thread(target=producer, daemon=True).start()
        try:
            first_item = q.get(timeout=10.0)
        except queue.Empty:
            first_item = _DONE

        if first_item is _DONE:
            meter = {"provider": "none", "model": "no-provider-available"}
            for tier_fn in (_generate_gemini_tts, _generate_openai_tts):
                fallback = tier_fn(sanitized, meter)
                if fallback:
                    fb_bytes, fb_mime = fallback
                    _cache_tts_audio(cache_key, fb_bytes, fb_mime)
                    _emit_stream_meter(meter["provider"], meter["model"], "success")
                    return Response(fb_bytes, mimetype=fb_mime)
            _emit_stream_meter("none", "no-provider-available", "error")
            return jsonify({"error": "TTS stream temporarily unavailable", "retryable": True}), 503

        def generate():
            collected = bytearray()
            first_bytes = bytes(first_item)  # type: ignore[arg-type]
            collected.extend(first_bytes)
            yield first_bytes
            while True:
                item = q.get()
                if item is _DONE:
                    break
                chunk_bytes = bytes(item)  # type: ignore[arg-type]
                collected.extend(chunk_bytes)
                yield chunk_bytes
            if not stream_state["error"] and len(collected) > 0:
                _cache_tts_audio(cache_key, bytes(collected), "audio/mpeg")
            _emit_stream_meter("edge-tts", edge_voice, "success" if collected else "error")

        return Response(generate(), mimetype="audio/mpeg")
    except Exception as exc:
        logger.warning("[TTS stream Error] %s", exc)
        return jsonify({"error": "TTS stream temporarily unavailable", "retryable": True}), 503


@interview_bp.route("/api/interview/<session_id>/speak", methods=["POST"])
@require_session_access
def interview_speak_route(session_id):
    """Generate natural voice audio stream (retired for legacy turn-based /room)."""
    if not legacy_room_enabled():
        return jsonify({
            "error": "Legacy turn-based TTS route has been retired. Use /room-agent WebSocket audio.",
            "error_code": "LEGACY_ROOM_RETIRED",
            "targetUrl": f"/candidate/interview/{session_id}/room-agent",
        }), 410
    try:
        data = request.get_json(silent=True) or {}
        text = data.get("text", "").strip()
        voice = data.get("voice", "default")
        if not text:
            return jsonify({"error": "No text provided"}), 400

        doc = _session_doc_from_g(session_id) or {}
        audio_bytes, mimetype = generate_speech_audio(
            text,
            voice=voice,
            session_id=session_id,
            organization_id=doc.get("org_id") or doc.get("organization_id"),
            user_id=doc.get("candidate_id"),
        )
        return Response(audio_bytes, mimetype=mimetype)
    except Exception as exc:
        logger.warning("[TTS Error] %s", exc)
        return jsonify({"error": "TTS temporarily unavailable", "retryable": True}), 503


@interview_bp.route("/api/interview/<session_id>/whiteboard/critique", methods=["POST"])
@require_session_access
def interview_whiteboard_critique(session_id):
    """System Design Architecture Critique evaluating candidate diagram topology."""
    try:
        data = request.get_json(silent=True) or {}
        nodes = data.get("nodes", [])
        connections = data.get("connections", [])
        summary = data.get("summary", "").strip()
        active_question = data.get("active_question", "Design a scalable distributed system.")

        if not nodes:
            return jsonify({
                "strengths": [],
                "bottlenecks": ["Empty architecture canvas"],
                "socratic_question": "What core services and data stores are required for this system?",
                "interviewer_line": "Your whiteboard canvas is currently empty. Place your core services and data stores so we can analyze the flow.",
            }), 200

        node_map = {n.get("id"): f"{n.get('label')} ({n.get('type')})" for n in nodes if n.get("id")}
        topology_lines = [
            f"  - {node_map.get(c.get('fromId'), c.get('fromId'))} -> {node_map.get(c.get('toId'), c.get('toId'))}"
            for c in connections
        ]
        topology_text = "\n".join(topology_lines) if topology_lines else "  - No active connections drawn yet."
        all_nodes_text = ", ".join(f"{n.get('label')} [{n.get('type')}]" for n in nodes)

        prompt = f"""You are {INTERVIEWER_NAME}, {INTERVIEWER_TITLE}.
You are evaluating a candidate's live system design architecture diagram for the following question:
"{active_question}"

Current Architecture Diagram Topology:
Components Placed: {all_nodes_text}
Data Flow Connections:
{topology_text}

Summary: {summary}

Critique this system design as a principal engineer:
1. Identify 1 or 2 architectural strengths.
2. Identify 1 or 2 potential bottlenecks or Single Points of Failure (SPOFs) (e.g. un-sharded database, missing cache, unbuffered synchronous writes, lack of rate limiting/circuit breaker).
3. Formulate exactly ONE concise Socratic question challenging their design under high scale.
4. Provide a 2-sentence conversational spoken summary for the interviewer line.

Return ONLY a valid JSON object in this exact schema:
{{
  "strengths": ["string"],
  "bottlenecks": ["string"],
  "socratic_question": "string",
  "interviewer_line": "string"
}}"""

        res_json = None
        try:
            from app.services import llm_service

            llm_service.set_operation("whiteboard")
            wb_doc = _session_doc_from_g(session_id) or {}
            llm_service.set_session_context(
                session_id=session_id,
                organization_id=wb_doc.get("org_id") or wb_doc.get("organization_id"),
                user_id=wb_doc.get("candidate_id"),
            )

            system_msg = (
                f"You are {INTERVIEWER_NAME}, {INTERVIEWER_TITLE}. "
                "You critique live architecture diagrams like a principal engineer. "
                "Respond ONLY with valid JSON matching this schema:\n"
                '{"strengths": ["string"], "bottlenecks": ["string"], "socratic_question": "string", "interviewer_line": "string"}'
            )
            content, _model_used = llm_service._chat(system_msg, prompt, temperature=0.4, max_tokens=700)
            parsed = llm_service._json_from(content)
            if isinstance(parsed, dict) and parsed.get("interviewer_line"):
                res_json = parsed
        except Exception as wb_err:
            logger.warning("[Whiteboard Critique LLM] %s", wb_err)

        try:
            db = get_mongo_db()
            if db is not None:
                db.interview_sessions.update_one(
                    {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                    {
                        "$set": {
                            "whiteboard_snapshot": {
                                "nodes": nodes[:120],
                                "connections": connections[:240],
                                "summary": summary[:3000],
                                "captured_at": datetime.now(timezone.utc).isoformat(),
                            },
                            "whiteboard_critique_count": 1,
                        }
                    },
                    upsert=False,
                )
        except Exception as wb_persist_err:
            logger.warning("[Whiteboard Persist] %s", wb_persist_err)

        if not res_json:
            return jsonify({
                "degraded": True,
                "error": "Live AI whiteboard critique is currently unavailable.",
                "strengths": [],
                "bottlenecks": [],
                "socratic_question": None,
                "interviewer_line": None,
            }), 503

        return jsonify(res_json), 200
    except Exception as exc:
        logger.warning("[Whiteboard Critique Error] %s", exc)
        return jsonify({
            "degraded": True,
            "error": "Live AI whiteboard critique failed.",
            "strengths": [],
            "bottlenecks": [],
            "socratic_question": None,
            "interviewer_line": None,
        }), 503


@interview_bp.route("/api/interview/<session_id>/transcribe", methods=["POST"])
@require_session_access
def interview_transcribe_route(session_id):
    """Audio speech-to-text transcription."""
    try:
        audio_file = request.files.get("audio") or request.files.get("file")
        raw_data = None
        if not audio_file:
            raw_data = request.get_data()
            if not raw_data:
                return jsonify({"error": "No audio data received", "transcript": ""}), 400

        temp_path = os.path.join(tempfile.gettempdir(), f"tp_whisper_{uuid.uuid4().hex[:10]}.webm")
        if audio_file:
            audio_file.save(temp_path)
        else:
            with open(temp_path, "wb") as f:
                f.write(raw_data)  # type: ignore[arg-type]

        from core.stt_service import transcribe_file

        doc = _session_doc_from_g(session_id) or {}
        _stt_started = time.perf_counter()
        try:
            transcript_text, stt_provider = transcribe_file(
                temp_path,
                language="en",
                session_id=session_id,
                organization_id=doc.get("org_id") or doc.get("organization_id"),
                user_id=doc.get("candidate_id"),
            )
            _stt_duration_ms = int((time.perf_counter() - _stt_started) * 1000)
        finally:
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except Exception as exc:
                logger.debug("interview_transcribe_route cleanup failed: %s", exc)

        if transcript_text:
            return jsonify({
                "transcript": transcript_text,
                "success": True,
                "stt_provider": stt_provider,
                "duration_ms": _stt_duration_ms,
            }), 200

        return jsonify({
            "transcript": "",
            "message": "No clear speech detected in recording segment. Please speak clearly into your microphone.",
        }), 200
    except Exception as exc:
        logger.warning("[Transcribe Error] %s", exc)
        return jsonify({"error": generic_500(exc), "transcript": ""}), 500


@interview_bp.route("/api/interview/<session_id>/reset-listening", methods=["POST"])
@require_session_access
def interview_reset_listening_route(session_id):
    return jsonify({"success": True, "state": "LISTENING"}), 200


@interview_bp.route("/api/interview/<session_id>/proctoring/events", methods=["GET", "POST"])
@require_session_access
def interview_proctoring_events_route(session_id):
    """Collect disclosed interaction counters for the hiring team."""
    try:
        db = get_mongo_db()
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            event_type = str(data.get("event_type", "unknown"))[:64]
            if db is not None:
                if event_type in DISCLOSED_COUNTER_EVENTS:
                    db.proctoring_events.insert_one({
                        "session_id": session_id,
                        "event_type": event_type,
                        "detail": str(data.get("detail") or "")[:500],
                        "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else None,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    })
                # One interviewer: feed the unified experience gate as well.
                from core.experience import record_proctoring_capability

                record_proctoring_capability(db, session_id, event_type, source="browser")

            warning_count = (
                db.proctoring_events.count_documents({
                    "session_id": session_id,
                    "event_type": {"$in": list(DISCLOSED_COUNTER_EVENTS)},
                })
                if db is not None
                else 0
            )
            return jsonify({
                "success": True,
                "warningCount": warning_count,
                "flagged": warning_count >= 5,
                "terminated": False,
            }), 200

        warning_count = (
            db.proctoring_events.count_documents({
                "session_id": session_id,
                "event_type": {"$in": list(DISCLOSED_COUNTER_EVENTS)},
            })
            if db is not None
            else 0
        )
        return jsonify({"warningCount": warning_count, "flagged": warning_count >= 5}), 200
    except Exception:
        return jsonify({"warningCount": 0, "flagged": False}), 200


@interview_bp.route("/api/v1/interview-sessions/<session_id>/recruiter-viewer-token", methods=["GET"])
@require_session_access
def recruiter_viewer_token(session_id):
    """Issue a subscribe-only LiveKit JWT for live recruiter observation."""
    try:
        session_meta = _session_doc_from_g(session_id)
        terminal_error = terminal_session_error(session_meta)
        if terminal_error:
            return jsonify(terminal_error), 409

        livekit_enabled = os.environ.get("LIVEKIT_ENABLED", "true").strip().lower() not in (
            "false",
            "0",
            "off",
            "disable",
            "no",
        )
        livekit_url = (os.environ.get("LIVEKIT_URL") or "").strip()
        livekit_api_key = (os.environ.get("LIVEKIT_API_KEY") or "").strip()
        livekit_secret = (os.environ.get("LIVEKIT_API_SECRET") or "").strip()

        is_placeholder = any(
            ph in livekit_api_key.lower() or ph in livekit_secret.lower()
            for ph in ("placeholder", "your-api-key", "your-secret", "sk-proj-your", "none")
        )
        if not (livekit_enabled and livekit_url and livekit_api_key and livekit_secret and not is_placeholder):
            return jsonify({
                "error": "Live monitoring is not configured on this server (LiveKit credentials missing).",
                "livekitUrl": None,
                "jwt": None,
            }), 503

        user = getattr(g, "user", None) or {}
        recruiter_id = str(user.get("id") or user.get("_id") or "recruiter")

        from livekit import api as lk_api

        room_name = f"interview-{session_id}"
        token = (
            lk_api.AccessToken(livekit_api_key, livekit_secret)
            .with_identity(f"recruiter-{recruiter_id[:8]}-{session_id[:8]}")
            .with_name("Recruiter Observer")
            .with_grants(
                lk_api.VideoGrants(
                    room_join=True,
                    room=room_name,
                    can_publish=False,
                    can_subscribe=True,
                )
            )
            .to_jwt()
        )
        return jsonify({
            "livekitUrl": livekit_url,
            "jwt": token,
            "room": room_name,
            "sessionId": session_id,
            "role": "recruiter",
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "Failed to issue monitoring token. Please retry in a few seconds."}), 500


@interview_bp.route("/api/v1/interview-sessions/<session_id>/recording", methods=["GET", "POST"])
@require_session_access
def interview_recording(session_id):
    """Interview video recording metadata."""
    sess = _session_doc_from_g(session_id) or {}
    whiteboard_snapshot = sess.get("whiteboard_snapshot")
    from app.services import recording_service

    playback_url = sess.get("playback_url") or sess.get("recording_url")
    if sess.get("recording_storage") == "s3" or sess.get("recording_storage_key"):
        fresh_url = recording_service.get_presigned_recording_url(session_id)
        if fresh_url:
            playback_url = fresh_url
    if not playback_url:
        fresh_url = recording_service.get_presigned_recording_url(session_id)
        if fresh_url:
            playback_url = fresh_url
        elif recording_service.get_recording_path(session_id):
            playback_url = f"/api/interview/{session_id}/recording/stream"

    dur = sess.get("duration_seconds") if sess.get("duration_seconds") is not None else sess.get("durationSeconds")
    status = sess.get("recording_status") or ("available" if playback_url else "unavailable")

    code_timeline = [
        {
            "turnIndex": turn.get("turn_index", idx + 1),
            "question": turn.get("question", ""),
            "code": turn.get("candidate_code", ""),
            "language": turn.get("code_language", "python"),
            "telemetry": turn.get("telemetry"),
            "timestamp": turn.get("timestamp"),
        }
        for idx, turn in enumerate(sess.get("history") or [])
        if turn.get("candidate_code") or turn.get("telemetry")
    ]

    return jsonify({
        "sessionId": session_id,
        "status": status,
        "playbackUrl": playback_url,
        "durationSec": dur,
        "durationSeconds": dur,
        "publicId": sess.get("recording_public_id"),
        "mimeType": sess.get("recording_mime_type") or "video/webm",
        "message": None if playback_url else "No recording stored for this session yet.",
        "whiteboardSnapshot": whiteboard_snapshot,
        "questionBookmarks": sess.get("question_bookmarks") or [],
        "codeTimeline": code_timeline,
    }), 200


@interview_bp.route("/api/interview/<session_id>/recording/chunk", methods=["POST"])
@require_session_access
def upload_interview_recording_chunk(session_id):
    from app.services import recording_service

    chunk_index = request.form.get("chunkIndex") or request.headers.get("X-Chunk-Index", 0)
    if "chunk" in request.files:
        chunk_data = request.files["chunk"].read()
    else:
        chunk_data = request.get_data()

    if not chunk_data:
        return jsonify({"success": False, "error": "Empty chunk body"}), 400
    if len(chunk_data) > 50 * 1024 * 1024:
        return jsonify({"success": False, "error": "Recording chunk exceeds 50 MB limit"}), 413

    try:
        idx = int(chunk_index)
    except (TypeError, ValueError):
        idx = 0
    if idx < 0:
        return jsonify({"success": False, "error": "Invalid negative chunkIndex"}), 400

    res = recording_service.save_recording_chunk(session_id, idx, chunk_data)
    return jsonify(res), 200 if res.get("success") else 400


@interview_bp.route("/api/interview/<session_id>/recording/finalize", methods=["POST"])
@require_session_access
def finalize_interview_recording(session_id):
    from app.services import recording_service

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        body = {}
    raw_duration = body.get("durationSeconds")
    if raw_duration is None:
        raw_duration = body.get("duration")
    try:
        duration = max(0.0, float(raw_duration or 0.0))
    except (TypeError, ValueError):
        duration = 0.0
    raw_bookmarks = body.get("questionBookmarks")
    bookmarks = raw_bookmarks if isinstance(raw_bookmarks, list) else []
    storage_key = str(body.get("storageKey") or "").strip() or None

    res = recording_service.finalize_recording(
        session_id, duration, bookmarks, storage_key=storage_key
    )
    return jsonify(res), 200 if res.get("success") else 400


@interview_bp.route("/api/interview/<session_id>/recording/presign", methods=["POST"])
@require_session_access
def presign_interview_recording(session_id):
    """Issue a direct presigned R2/S3 PUT URL for client-side .webm upload."""
    from app.services import recording_service

    body = request.get_json(silent=True) or {}
    content_type = str(body.get("contentType") or "video/webm").strip() or "video/webm"
    presigned = recording_service.create_presigned_recording_upload(
        session_id, content_type=content_type
    )
    if not presigned:
        return jsonify({
            "success": False,
            "mode": "chunked_fallback",
            "uploadUrl": None,
        }), 200
    return jsonify({"success": True, "mode": "presigned_put", **presigned}), 200


@interview_bp.route("/api/interview/<session_id>/recording/stream", methods=["GET"])
@require_session_access
def stream_interview_recording(session_id):
    from app.services import recording_service

    return recording_service.stream_recording_response(session_id, request.headers.get("Range", None))


@interview_bp.route("/api/v1/interview-sessions/<session_id>/room-data", methods=["GET"])
@require_session_access
def get_interview_room_data(session_id):
    """Fetch live interview room initial state, stage stepper, and problem context."""
    from app.interview.services.contract import get_session_questions_data

    try:
        session_meta = _session_doc_from_g(session_id)
        if not session_meta:
            return jsonify({"error": "Interview session not found", "status": 404}), 404

        user, _resume_doc, _skills = get_current_candidate(request)
        job_context = derive_job_context(session_meta)
        job_title = job_context["roleTitle"]
        company_name = job_context["companyName"]
        candidate_name = (
            session_meta.get("candidate_name")
            or session_meta.get("full_name")
            or (user and (user.get("full_name") or user.get("name")))
            or "Candidate"
        )
        first_name = candidate_name.split()[0] if candidate_name else "Candidate"

        questions = get_session_questions_data(session_id, request)
        stages = [q.get("stage", f"Stage {i + 1}") for i, q in enumerate(questions)]
        active_problem = get_or_generate_session_coding_problem(session_id, session_meta, request)

        _mode = (
            "practice"
            if session_meta.get("config", {}).get("is_practice") or session_meta.get("session_type") == "mock"
            else "real"
        )
        duration_minutes = job_context["durationMinutes"] or (10 if _mode == "practice" else 0)
        elapsed_seconds = 0
        _started = session_meta.get("started_at")
        if _started:
            try:
                elapsed_seconds = max(
                    0,
                    int((datetime.now(timezone.utc) - datetime.fromisoformat(str(_started).replace("Z", "+00:00"))).total_seconds()),
                )
            except Exception:
                elapsed_seconds = 0

        return jsonify({
            "sessionId": session_id,
            "jobTitle": job_title,
            "companyName": company_name,
            "candidateName": candidate_name,
            "durationMinutes": duration_minutes,
            "elapsedSeconds": elapsed_seconds,
            "currentStage": stages[0] if stages else "Introduction",
            "stages": stages,
            "interviewerAvatar": {
                "name": "Sarah Chen",
                "role": "AI Interviewer — Staff Systems Engineer",
                "status": "active_speaking",
            },
            "activeProblem": active_problem,
            "subtitlesStream": [
                {
                    "id": "sub-1",
                    "speaker": "Sarah Chen",
                    "text": f"Welcome {first_name}! Great to meet you. I'm Sarah, leading your technical conversation today. Feel free to review the challenge and think out loud anytime.",
                }
            ],
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/v1/interview-sessions/<session_id>/code-run", methods=["POST"])
@require_session_access
def run_interview_code(session_id):
    from core.simple_limiter import allow

    user = getattr(g, "user", {}) or {}
    user_key = str(user.get("id") or user.get("_id") or session_id)
    try:
        per_minute = max(1, int(os.environ.get("CODE_RUN_RATE_LIMIT_PER_MIN", "10") or 10))
    except ValueError:
        per_minute = 10
    if not allow(f"code-run:{user_key}", per_minute, 60):
        return jsonify({
            "success": False,
            "stdout": "",
            "stderr": "Too many code runs. Please wait a minute and try again.",
            "executionTimeMs": 0,
            "passedCount": 0,
            "totalCount": 0,
            "status": "Rate Limited",
        }), 429

    data = request.get_json(silent=True) or {}
    language = str(data.get("language") or "python").strip().lower()
    if language not in CODE_RUN_LANGUAGES:
        return jsonify({
            "success": False,
            "stdout": "",
            "stderr": f"Language '{language}' is not enabled in this interview.",
            "executionTimeMs": 0,
            "passedCount": 0,
            "totalCount": 0,
            "status": "Unsupported Language",
        }), 200

    result = execute_sandbox_code(session_id, request, get_or_generate_session_coding_problem)

    # The sandbox is a capability of the same interviewer, not a separate
    # service: record whether it actually executed this turn.
    try:
        from core.experience import Capability, CapabilityStatus, record_capability_event

        body = result[0] if isinstance(result, tuple) else result
        payload = body.get_json(silent=True) if hasattr(body, "get_json") else None
        if isinstance(payload, dict):
            db = get_mongo_db()
            status_text = str(payload.get("status") or "")
            sandbox_mode = str(payload.get("sandboxMode") or "")
            if sandbox_mode == "blocked" or status_text == "Sandbox Unavailable":
                record_capability_event(
                    db, session_id, Capability.SANDBOX, CapabilityStatus.FAILED,
                    status_text or "sandbox_unavailable", source="code_run",
                )
            elif sandbox_mode == "host_subprocess":
                record_capability_event(
                    db, session_id, Capability.SANDBOX, CapabilityStatus.DEGRADED,
                    "development_host_subprocess", source="code_run",
                )
            else:
                record_capability_event(
                    db, session_id, Capability.SANDBOX, CapabilityStatus.HEALTHY,
                    status_text or "code_executed", source="code_run",
                )
    except Exception:
        pass

    return result


@interview_bp.route("/api/v1/interview-sessions/<session_id>/experience", methods=["GET"])
@require_session_access
def get_interview_experience(session_id):
    """One interviewer, one health snapshot: media, voice, proctoring, sandbox."""
    try:
        db = get_mongo_db()
        session_doc = None
        if db is not None:
            session_doc = db.interview_sessions.find_one({
                "$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]
            })
        from core.experience import build_experience_report, stage_from_session

        report = build_experience_report(
            db, session_id, stage=stage_from_session(session_doc)
        )
        return jsonify(report), 200
    except Exception as exc:
        return jsonify({"error": generic_500(exc)}), 500


@interview_bp.route("/api/v1/interview-sessions/<session_id>/report", methods=["GET"])
def get_candidate_evaluation_report(session_id):
    """Aggregate session metadata & turn evaluations into verified dossier."""
    try:
        user, _resume_doc, _skills = get_current_candidate(request)
        cand_name = (user and (user.get("full_name") or user.get("name"))) or "Candidate"
        cand_email = (user and user.get("email")) or "candidate@progeni.atlas"
        course = (user and (user.get("course") or user.get("degree"))) or "B.Tech Computer Science"
        branch = (user and user.get("branch")) or ""
        academic_year = (user and user.get("academic_year")) or "4th Year"
        program = f"{course} {branch}".strip() if branch else course

        candidate_info = {
            "fullName": cand_name,
            "email": cand_email,
            "program": program,
            "academicYear": academic_year,
        }
        job_info = derive_job_context(None)
        session_doc = None
        stored_score = None
        stored_recommendation = None

        db = get_mongo_db()
        if db is not None:
            session_doc = db.interview_sessions.find_one(
                {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
            )
            if not session_doc:
                return jsonify({"error": "Interview session not found", "status": 404}), 404

            auth_err = _authorize_session_report_caller(
                session_doc,
                "Unauthorized: Access to this evaluation report is restricted",
            )
            if auth_err is not None:
                return auth_err

            if session_doc.get("candidate_name") or session_doc.get("full_name"):
                candidate_info["fullName"] = session_doc.get("candidate_name") or session_doc.get("full_name")
            if session_doc.get("candidate_email") or session_doc.get("email"):
                candidate_info["email"] = session_doc.get("candidate_email") or session_doc.get("email")
            if session_doc.get("course"):
                c_val = session_doc.get("course")
                b_val = session_doc.get("branch", "")
                candidate_info["program"] = f"{c_val} {b_val}".strip() if b_val else c_val
            if session_doc.get("academic_year"):
                candidate_info["academicYear"] = session_doc["academic_year"]
            job_info = derive_job_context(session_doc)
            scorecard = session_doc.get("scorecard") if isinstance(session_doc.get("scorecard"), dict) else {}
            if scorecard.get("overall_score") is not None:
                stored_score = scorecard["overall_score"]
            elif session_doc.get("overall_score") is not None:
                stored_score = session_doc["overall_score"]
            elif session_doc.get("total_score") is not None:
                stored_score = session_doc["total_score"]
            stored_recommendation = (
                scorecard.get("recommendation")
                or session_doc.get("final_recommendation")
                or session_doc.get("recommendation")
            )

        session_history = (session_doc and session_doc.get("history")) or []
        turns = _map_history_turn_reviews(session_history)
        scored_turns = [turn for turn in turns if _turn_has_scored_answer(turn)]
        has_real_data = bool(scored_turns)

        total_score = None
        recommendation = None
        if has_real_data and stored_score is not None:
            try:
                total_score = round(float(stored_score), 1)
                recommendation = resolve_recommendation(
                    total_score,
                    source={
                        "recommendation": stored_recommendation,
                        "final_recommendation": stored_recommendation,
                        "scorecard": (session_doc or {}).get("scorecard") or {},
                        **(session_doc or {}),
                    },
                )
            except (TypeError, ValueError):
                total_score = None
                recommendation = None

        sc_doc = (session_doc and session_doc.get("scorecard")) or {}
        sc_strengths = [str(s) for s in (sc_doc.get("strengths") or []) if str(s).strip()]
        try:
            from app.services import llm_service as _report_strength_filter

            sc_strengths = _report_strength_filter.filter_scorecard_strengths(
                sc_strengths,
                transcript=[{"question": h.get("question"), "answer": h.get("answer")} for h in session_history],
                evaluations=[
                    {
                        "question": h.get("question"),
                        "evaluator_feedback": h.get("evaluator_feedback") or "",
                        "notes": h.get("evaluator_feedback") or "",
                    }
                    for h in session_history
                ],
                questions=(session_doc or {}).get("questions"),
            )
        except Exception as exc:
            logger.debug("get_candidate_evaluation_report: filter_scorecard_strengths failed: %s", exc)
        sc_concerns = [str(s) for s in (sc_doc.get("concerns") or []) if str(s).strip()]
        sc_summary = str(sc_doc.get("executive_summary") or "").strip()
        sc_competencies = sc_doc.get("competencies") if isinstance(sc_doc.get("competencies"), list) else []
        sc_model = str(sc_doc.get("model_used") or "")

        if has_real_data:
            executive_summary = sc_summary or None
            verified_strengths = sc_strengths
            growth_areas = sc_concerns
        else:
            executive_summary = None
            verified_strengths = []
            growth_areas = []

        suspicious_events = []
        warning_count = 0
        event_counts: dict[str, int] = {}
        allowed_proc = ("tab_switch", "paste_event", "window_blur", "fullscreen_exit", "mic_disabled", "camera_disabled")
        if db is not None:
            try:
                for pe in db.proctoring_events.find(
                    {"session_id": session_id, "event_type": {"$in": list(allowed_proc)}}
                ).sort("timestamp", 1):
                    etype = str(pe.get("event_type", "event"))
                    warning_count += 1
                    event_counts[etype] = event_counts.get(etype, 0) + 1
                    try:
                        t_sec = int(pe.get("timestampSec") or pe.get("time_sec") or 0)
                    except (TypeError, ValueError):
                        t_sec = 0
                    suspicious_events.append({
                        "id": str(pe.get("_id", uuid.uuid4().hex[:8])),
                        "title": pe.get("detail") or etype.replace("_", " ").title(),
                        "timestampSec": t_sec,
                        "formattedTime": f"{int(t_sec // 60):02d}:{int(t_sec % 60):02d}",
                        "severity": "medium" if etype in ("tab_switch", "multiple_faces") else "low",
                        "reason": pe.get("detail") or etype,
                    })
            except Exception as pe_err:
                logger.warning("[Report] Proctoring lookup error: %s", pe_err)

        report_payload = {
            "sessionId": session_id,
            "candidate": candidate_info,
            "jobContext": job_info,
            "overallScore": total_score,
            "hiringRecommendation": recommendation,
            "percentileRank": None,
            "competencyPillars": sc_competencies or None,
            "executiveSummary": executive_summary,
            "verifiedStrengths": verified_strengths,
            "targetedGrowthAreas": growth_areas,
            "scorecardModel": sc_model or None,
            "proctoringIntegritySummary": {
                "totalEvents": warning_count,
                "warningCount": warning_count,
                "threshold": 5,
                "flagged": warning_count >= 5,
                "eventCounts": event_counts,
                "tabSwitchCount": event_counts.get("tab_switch", 0),
                "pasteCount": event_counts.get("paste_event", 0),
                "suspiciousEvents": suspicious_events,
            },
            "turnReviews": turns,
            "reportStatus": "completed" if has_real_data else "pending",
            "transcriptStatus": "available" if has_real_data else "pending",
            "verificationDossierId": f"TP-2026-{session_id[:6].upper()}",
        }
        if not _caller_is_internal():
            for internal_key in ("sessionId", "proctoringIntegritySummary", "verificationDossierId"):
                report_payload.pop(internal_key, None)
        return jsonify(report_payload), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/v1/interview-sessions/<session_id>/report/pdf", methods=["GET"])
def export_report_pdf(session_id):
    """Generate verified candidate dossier scorecard report with print/PDF styling."""
    try:
        db = get_mongo_db()
        sess = None
        if db is not None:
            sess = db.interview_sessions.find_one(
                {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
            )
        if not sess:
            return jsonify({"error": "Interview session not found", "status": 404}), 404

        auth_err = _authorize_session_report_caller(
            sess,
            "Unauthorized: Access to this dossier PDF is restricted",
        )
        if auth_err is not None:
            return auth_err

        cand_name = sess.get("candidate_name") or sess.get("name") or "Candidate"
        cand_email = sess.get("candidate_email") or ""
        job_title = sess.get("job_title") or sess.get("target_position") or "Software Engineer"
        sc_doc = sess.get("scorecard") or {}
        breakdown = sess.get("score_breakdown") or {}
        strengths = [str(s) for s in (sc_doc.get("strengths") or sess.get("key_highlights") or []) if str(s).strip()][:6]
        growth = [str(s) for s in (sc_doc.get("concerns") or []) if str(s).strip()][:6]
        summary = str(
            sc_doc.get("executive_summary")
            or sess.get("summary")
            or "Interview evidence recorded. The hiring team reviews every conversation personally before any decision."
        )
        has_data = bool(sess.get("answered_turns") or sess.get("total_score") is not None)
        assess_status = "Completed — pending team review" if has_data else "Pending evaluation"

        tab_switches = 0
        paste_events = 0
        focus_events = 0
        if db is not None:
            for pe in db.proctoring_events.find({"session_id": session_id}, {"event_type": 1}):
                et = str(pe.get("event_type") or "")
                if et == "tab_switch":
                    tab_switches += 1
                elif et == "paste_event":
                    paste_events += 1
                elif et in ("window_blur", "fullscreen_exit"):
                    focus_events += 1
        proc_summary = (
            f"Tab switches: {tab_switches} &bull; Paste events: {paste_events} &bull; "
            f"Focus events: {focus_events} &bull; AI makes no integrity judgment — a human reviews these raw counts."
        )

        if request.args.get("format") == "json":
            return jsonify({
                "success": True,
                "dossierId": f"TP-2026-{session_id[:6].upper()}",
                "candidateName": cand_name,
                "candidateEmail": cand_email,
                "jobTitle": job_title,
                "strengths": strengths,
                "growthAreas": growth,
                "status": assess_status,
                "summary": summary,
            }), 200

        def _bar(label: str, value, color: str = "#6366f1") -> str:
            try:
                pct = max(0.0, min(100.0, float(value)))
            except (TypeError, ValueError):
                return f'<div class="bar-box"><div class="bar-head"><span>{label}</span><span>Pending</span></div><div class="bar-track"><div class="bar-fill" style="width: 0%; background: {color};"></div></div></div>'
            return f'<div class="bar-box"><div class="bar-head"><span>{label}</span><span>{pct:.0f}%</span></div><div class="bar-track"><div class="bar-fill" style="width: {pct}%; background: {color};"></div></div></div>'

        bar_html = "".join([
            _bar("Technical Depth", breakdown.get("technicalDepth"), "#6366f1"),
            _bar("System Architecture", breakdown.get("systemArchitecture"), "#06b6d4"),
            _bar("Problem Solving", breakdown.get("problemSolving"), "#10b981"),
            _bar("Communication", breakdown.get("communication"), "#f59e0b"),
        ])
        strengths_html = "".join(f"<li>{html_lib.escape(s)}</li>" for s in strengths) or "<li>Interview completed — pending team review.</li>"
        growth_html = "".join(f"<li>{html_lib.escape(s)}</li>" for s in growth) or "<li>Specific growth areas will be shared by the hiring team after review.</li>"

        now_str = datetime.now(timezone.utc).strftime("%b %d, %Y")
        short_id = session_id[:8].upper()
        safe_name = html_lib.escape(str(cand_name))
        safe_email = html_lib.escape(str(cand_email))
        safe_title = html_lib.escape(str(job_title))
        safe_summary = html_lib.escape(str(summary))

        html = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Progeni Atlas Dossier - {safe_name}</title>
  <style>
    @page {{ size: A4 portrait; margin: 12mm; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background: #fff; color: #0f172a; margin: 0; padding: 24px; }}
    .header {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #6366f1; padding-bottom: 12px; margin-bottom: 20px; }}
    .logo {{ font-size: 20px; font-weight: 800; color: #0f172a; }}
    .sub {{ font-size: 10px; color: #64748b; font-family: monospace; text-transform: uppercase; }}
    .card {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 18px; margin-bottom: 20px; display: flex; justify-content: space-between; align-items: center; }}
    .name {{ font-size: 20px; font-weight: 700; color: #0f172a; margin: 0 0 4px 0; }}
    .meta {{ font-size: 12px; color: #64748b; margin: 0; }}
    .score-box {{ text-align: center; background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px 18px; }}
    .score-num {{ font-size: 24px; font-weight: 800; color: #6366f1; }}
    .section-title {{ font-size: 12px; font-weight: 700; color: #0f172a; border-left: 3px solid #6366f1; padding-left: 8px; margin: 20px 0 10px 0; text-transform: uppercase; }}
    .grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }}
    .bar-box {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px; }}
    .bar-head {{ display: flex; justify-content: space-between; font-size: 11px; font-weight: 600; margin-bottom: 6px; }}
    .bar-track {{ height: 6px; background: #e2e8f0; border-radius: 3px; overflow: hidden; }}
    .bar-fill {{ height: 100%; background: #6366f1; border-radius: 3px; }}
    .summary-box {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; font-size: 12px; line-height: 1.6; color: #334155; }}
    .footer {{ margin-top: 30px; border-top: 1px solid #e2e8f0; padding-top: 10px; font-size: 10px; color: #94a3b8; display: flex; justify-content: space-between; }}
    @media print {{ .no-print {{ display: none; }} }}
  </style>
</head>
<body>
  <div class="no-print" style="margin-bottom: 16px; text-align: right;">
    <button onclick="window.print()" style="padding: 8px 16px; background: #6366f1; color: white; border: none; border-radius: 6px; font-weight: bold; cursor: pointer;">Print / Save as PDF</button>
  </div>
  <div class="header">
    <div><div class="logo">PROGENI ATLAS</div><div class="sub">Interview Evidence Dossier &bull; Hiring Team Review</div></div>
    <div style="text-align: right; font-family: monospace; font-size: 11px; color: #64748b;"><div>REF: TP-{short_id}</div><div>Issued: {now_str}</div></div>
  </div>
  <div class="card">
    <div><h1 class="name">{safe_name}</h1><p class="meta">{safe_email} &bull; {safe_title}</p><p class="meta" style="margin-top: 4px;">Assessment Status: {assess_status}</p></div>
    <div class="score-box"><div class="score-num" style="font-size: 13px; line-height: 1.4; color:#334155;">Reviewed by<br/>the hiring team</div></div>
  </div>
  <div class="section-title">Disclosed Interaction Counters</div>
  <div class="summary-box" style="margin-bottom: 16px;">{proc_summary}</div>
  <div class="section-title">4-Pillar Competency Breakdown</div>
  <div class="grid">{bar_html}</div>
  <div class="section-title">What Stood Out</div>
  <ul style="font-size: 12px; line-height: 1.7; color: #334155; margin-top: 4px;">{strengths_html}</ul>
  <div class="section-title">Where to Sharpen</div>
  <ul style="font-size: 12px; line-height: 1.7; color: #334155; margin-top: 4px;">{growth_html}</ul>
  <div class="section-title">Summary</div>
  <div class="summary-box">{safe_summary}</div>
  <div class="footer"><span>Interview Evidence Dossier &bull; Progeni Atlas &bull; Every decision is made by a human</span><span>For hiring team review</span></div>
</body>
</html>"""
        return Response(html, mimetype="text/html")
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500
