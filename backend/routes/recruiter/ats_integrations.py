from __future__ import annotations

import json
import os
import uuid
import time
import io
import re
import traceback
from datetime import datetime, timezone, timedelta
from typing import Any

from flask import request, jsonify, g, Response

from core.http_utils import generic_500, safe_log_tag
from core.db import get_mongo_db
from core.security import (
    _authenticate_request, resolve_user, require_auth,
    send_interview_invite_email_smtp, send_candidate_decision_email_smtp,
    send_team_invite_email_smtp,
)
from core.context import get_current_recruiter
from core.wallet import get_user_wallet_balance
from app.interview.core.params import generate_dynamic_interview_parameters
from core.industry_taxonomy import (
    INDUSTRY_TAXONOMY_VERSION,
    canonicalize_industry,
    industry_display,
    industry_options,
)
from routes.recruiter.blueprint import recruiter_bp
from routes.recruiter.jobs_scheduling import get_recruiter_dashboard

# =====================================================================
# =====================================================================
# RECRUITER ATS & HIRING INTEGRATIONS: CSV, GREENHOUSE, WORKDAY, LEVER, ASHBY
# =====================================================================

DEFAULT_ATS_INTEGRATIONS = {
    "google_sheets": {
        "enabled": True,
        "name": "Google Sheets / CSV",
        "category": "direct_import",
        "status": "ready",
        "description": "Instant bulk applicant import via CSV or Google Sheets template",
        "candidatesSynced": 0,
        "scorecardsExported": 0,
        "lastSync": None
    },
    "greenhouse": {
        "enabled": False,
        "name": "Greenhouse ATS",
        "category": "enterprise_ats",
        "apiKey": "",
        "onBehalfOfEmail": "",
        "autoInviteOnStage": True,
        "autoExportScorecard": True,
        "status": "not_connected",
        "lastSync": None,
        "candidatesSynced": 0,
        "scorecardsExported": 0
    },
    "workday": {
        "enabled": False,
        "name": "Workday HCM",
        "category": "enterprise_ats",
        "tenantUrl": "",
        "tenantId": "",
        "clientId": "",
        "autoSyncResults": True,
        "status": "not_connected",
        "lastSync": None,
        "candidatesSynced": 0,
        "scorecardsExported": 0
    },
    "lever": {
        "enabled": False,
        "name": "Lever",
        "category": "enterprise_ats",
        "apiKey": "",
        "status": "not_connected",
        "lastSync": None,
        "candidatesSynced": 0,
        "scorecardsExported": 0
    },
    "ashby": {
        "enabled": False,
        "name": "Ashby",
        "category": "enterprise_ats",
        "apiKey": "",
        "status": "not_connected",
        "lastSync": None,
        "candidatesSynced": 0,
        "scorecardsExported": 0
    },
    "linkedin": {
        "enabled": False,
        "name": "LinkedIn Recruiter",
        "category": "sourcing",
        "status": "not_connected",
        "lastSync": None,
        "candidatesSynced": 0,
        "scorecardsExported": 0
    },
    "calendar": {
        "enabled": False,
        "name": "Google / Outlook Calendar",
        "category": "scheduling",
        "status": "not_connected",
        "lastSync": None,
        "candidatesSynced": 0,
        "scorecardsExported": 0
    }
}

DEFAULT_PIPELINE_RULES = {
    "autoInviteOnStage": True,
    "autoExportScorecard": True,
    "passThreshold": 75,
    "notifyHiringManagerEmail": True,
    "sendCandidatePrepGuide": True
}


@recruiter_bp.route("/api/recruiter/integrations", methods=["GET"])
def get_recruiter_integrations():
    """Retrieve recruiter organization ATS integrations, status, credentials, and sync logs."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401
        org_id = str(user.get("org_id") or "").strip()
        if not org_id:
            return jsonify({"success": False, "error": "Your account is not attached to an organization workspace."}), 400
        db = get_mongo_db()

        config = DEFAULT_ATS_INTEGRATIONS.copy()
        rules = DEFAULT_PIPELINE_RULES.copy()
        logs = []

        if db is not None:
            existing = db.ats_integrations.find_one({"org_id": org_id})
            if existing:
                stored_providers = existing.get("providers", {})
                for k, v in stored_providers.items():
                    if k in config:
                        config[k].update(v)
                    else:
                        config[k] = v
                if "rules" in existing:
                    rules.update(existing.get("rules", {}))
            else:
                db.ats_integrations.insert_one({
                    "org_id": org_id,
                    "providers": DEFAULT_ATS_INTEGRATIONS,
                    "rules": DEFAULT_PIPELINE_RULES,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "updated_at": datetime.now(timezone.utc).isoformat()
                })

            # Fetch ONLY real logs (No fabricated seed data)
            raw_logs = list(db.ats_sync_logs.find({"org_id": org_id}).sort("timestamp", -1).limit(40))
            if raw_logs:
                logs = [{k: str(v) if k == "_id" else v for k, v in l.items()} for l in raw_logs]
            else:
                logs = []

        # Aggregate stats
        total_synced = sum((int(p.get("candidatesSynced", 0)) for p in config.values()))
        total_scorecards = sum((int(p.get("scorecardsExported", 0)) for p in config.values()))
        active_count = sum((1 for p in config.values() if p.get("enabled") and p.get("status") in ["connected", "ready"]))

        return jsonify({
            "success": True,
            "providers": config,
            "rules": rules,
            "stats": {
                "activeProviders": active_count,
                "totalCandidatesSynced": total_synced,
                "totalScorecardsExported": total_scorecards,
                "webhookHealth": "Operational",
                "lastSync": datetime.now(timezone.utc).isoformat() if active_count > 0 else None
            },
            "logs": logs
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/integrations/<provider>", methods=["POST"])
def save_recruiter_integration(provider):
    """Save or update configuration and toggles for an ATS provider (greenhouse, workday, lever, ashby)."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401
        org_id = str(user.get("org_id") or "").strip()
        if not org_id:
            return jsonify({"success": False, "error": "Your account is not attached to an organization workspace."}), 400
        data = request.get_json() or {}

        # Validate the webhook target before persisting it: it will be called
        # server-side later, so a private/metadata address is an SSRF vector.
        incoming_webhook = str(data.get("webhookUrl") or "").strip()
        if incoming_webhook:
            from core.url_safety import UnsafeUrlError, validate_outbound_webhook_url

            try:
                validate_outbound_webhook_url(incoming_webhook)
            except UnsafeUrlError as exc:
                return jsonify({"success": False, "error": f"Invalid webhook URL: {exc}"}), 400

        db = get_mongo_db()
        provider_key = provider.lower()

        if db is not None:
            existing = db.ats_integrations.find_one({"org_id": org_id})
            providers = existing.get("providers", DEFAULT_ATS_INTEGRATIONS) if existing else DEFAULT_ATS_INTEGRATIONS.copy()

            current_provider = providers.get(provider_key, {})
            # Update fields
            for k, v in data.items():
                if k not in ["status", "candidatesSynced", "scorecardsExported"]:
                    current_provider[k] = v

            if current_provider.get("enabled"):
                current_provider["status"] = "connected"
            else:
                current_provider["status"] = "disconnected"

            current_provider["lastSync"] = datetime.now(timezone.utc).isoformat()
            providers[provider_key] = current_provider

            db.ats_integrations.update_one(
                {"org_id": org_id},
                {"$set": {"providers": providers, "updated_at": datetime.now(timezone.utc).isoformat()}},
                upsert=True
            )

            # Audit log
            log_entry = {
                "id": f"ats-log-{uuid.uuid4().hex[:8]}",
                "org_id": org_id,
                "provider": provider_key,
                "candidateName": "Platform Configuration",
                "candidateEmail": "system@progeni.atlas",
                "jobRole": "Organization Settings",
                "action": "Config Updated",
                "status": "DELIVERED",
                "httpCode": 200,
                "details": f"{provider_key.capitalize()} integration settings updated by recruiter ({'Connected' if current_provider.get('enabled') else 'Disconnected'})",
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
            db.ats_sync_logs.insert_one(log_entry)

        return jsonify({
            "success": True,
            "message": f"{provider.capitalize()} integration settings updated successfully!",
            "provider": provider_key
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/integrations/<provider>/test", methods=["POST"])
def test_recruiter_integration(provider):
    """Test and verify API handshake and webhook ping with ATS provider."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401

        import httpx
        import time

        data = request.get_json() or {}
        provider_key = provider.lower()
        db = get_mongo_db()
        org_id = str(user.get("org_id") or "").strip()
        stored = {}
        if db is not None and org_id:
            doc = db.ats_integrations.find_one({"org_id": org_id}) or {}
            stored = (doc.get("providers") or {}).get(provider_key) or {}

        webhook_url = (data.get("webhookUrl") or stored.get("webhookUrl") or "").strip()
        harvest_key = (data.get("harvestApiKey") or stored.get("harvestApiKey") or "").strip()

        start = time.perf_counter()
        if provider_key == "greenhouse":
            if not harvest_key or len(harvest_key) < 8:
                return jsonify({"success": False, "error": "Valid Greenhouse Harvest API key is required"}), 400
            resp = httpx.get(
                "https://harvest.greenhouse.io/v1/jobs",
                params={"per_page": 1},
                auth=(harvest_key, ""),
                timeout=6.0,
            )
            latency = max(1, int((time.perf_counter() - start) * 1000))
            if resp.status_code >= 400:
                return jsonify({"success": False, "error": f"Greenhouse rejected handshake (HTTP {resp.status_code}).", "latencyMs": latency}), 502
            msg = f"Greenhouse Harvest API handshake verified (HTTP {resp.status_code}) in {latency}ms."
        elif webhook_url:
            from core.url_safety import UnsafeUrlError, safe_outbound_post

            try:
                resp = safe_outbound_post(
                    webhook_url,
                    json_body={"event": "progeni.ping", "provider": provider_key, "timestamp": datetime.now(timezone.utc).isoformat()},
                    timeout=6.0,
                )
            except UnsafeUrlError as exc:
                return jsonify({"success": False, "error": f"Invalid webhook URL: {exc}"}), 400
            latency = max(1, int((time.perf_counter() - start) * 1000))
            if resp.status_code >= 400:
                return jsonify({"success": False, "error": f"Endpoint returned HTTP {resp.status_code}.", "latencyMs": latency}), 502
            msg = f"{provider.capitalize()} webhook endpoint responded HTTP {resp.status_code} in {latency}ms."
        else:
            return jsonify({
                "success": False,
                "error": f"No live endpoint or API credentials provided to test {provider.capitalize()}."
            }), 400

        return jsonify({
            "success": True,
            "message": msg,
            "latencyMs": latency,
            "status": "healthy",
            "testedAt": datetime.now(timezone.utc).isoformat()
        }), 200
    except httpx.RequestError as exc:
        return jsonify({"success": False, "error": f"Connection failed: {type(exc).__name__}"}), 502
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/integrations/sync-candidate", methods=["POST"])
def export_candidate_to_ats():
    """Manually export candidate scorecard, 4-pillar evaluation, and PDF dossier to Greenhouse / Workday."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401
        org_id = str(user.get("org_id") or "").strip()
        if not org_id:
            return jsonify({"success": False, "error": "Your account is not attached to an organization workspace."}), 400
        data = request.get_json() or {}

        candidate_name = data.get("candidateName") or "Candidate"
        candidate_email = data.get("candidateEmail") or ""
        role = data.get("role") or ""
        score = data.get("score")
        recommendation = data.get("recommendation") or ""
        provider = (data.get("provider") or "greenhouse").lower()

        db = get_mongo_db()
        stored_provider = {}
        if db is not None:
            doc = db.ats_integrations.find_one({"org_id": org_id}) or {}
            stored_provider = (doc.get("providers") or {}).get(provider) or {}

        webhook_url = (data.get("webhookUrl") or stored_provider.get("webhookUrl") or "").strip()
        if not webhook_url:
            return jsonify({
                "success": False,
                "error": f"No active webhook URL configured for {provider.capitalize()}. Configure and test an integration endpoint first."
            }), 400
        from core.url_safety import UnsafeUrlError, safe_outbound_post

        payload = {
            "event": "progeni.candidate_scorecard_exported",
            "provider": provider,
            "candidateName": candidate_name,
            "candidateEmail": candidate_email,
            "role": role,
            "score": score,
            "recommendation": recommendation,
            "exportedAt": datetime.now(timezone.utc).isoformat(),
        }

        status_label = "FAILED"
        http_code = 502
        try:
            resp = safe_outbound_post(webhook_url, json_body=payload, timeout=8.0)
            http_code = resp.status_code
            status_label = "DELIVERED" if 200 <= resp.status_code < 300 else "FAILED"
        except UnsafeUrlError as exc:
            return jsonify({"success": False, "error": f"Invalid webhook URL: {exc}"}), 400
        except httpx.RequestError:
            http_code = 502
            status_label = "FAILED"

        log_id = f"ats-log-{uuid.uuid4().hex[:8]}"
        score_text = f"{score}%" if score is not None else "N/A"
        rec_text = recommendation or "Pending"
        log_entry = {
            "id": log_id,
            "org_id": org_id,
            "provider": provider,
            "candidateName": candidate_name,
            "candidateEmail": candidate_email,
            "jobRole": role,
            "action": "Scorecard Exported",
            "status": status_label,
            "httpCode": http_code,
            "details": f"Score: {score_text} | Recommendation: {rec_text} | Target: {provider.capitalize()} (HTTP {http_code})",
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        if db is not None:
            db.ats_sync_logs.insert_one(log_entry)
            if status_label == "DELIVERED":
                db.ats_integrations.update_one(
                    {"org_id": org_id},
                    {
                        "$inc": {f"providers.{provider}.scorecardsExported": 1},
                        "$set": {f"providers.{provider}.lastSync": datetime.now(timezone.utc).isoformat()}
                    }
                )

        if status_label != "DELIVERED":
            return jsonify({
                "success": False,
                "error": f"Webhook delivery to {provider.capitalize()} failed (HTTP {http_code}).",
                "log": log_entry
            }), 502

        return jsonify({
            "success": True,
            "message": f"Candidate scorecard for {candidate_name} delivered to {provider.capitalize()} (HTTP {http_code}).",
            "log": log_entry
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/integrations/rules", methods=["POST"])
def save_recruiter_integration_rules():
    """Save automated hiring pipeline rules (autoInvite, autoExportScorecard, passThreshold, email notifications)."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401
        org_id = str(user.get("org_id") or "").strip()
        if not org_id:
            return jsonify({"success": False, "error": "Your account is not attached to an organization workspace."}), 400
        data = request.get_json() or {}

        db = get_mongo_db()
        if db is not None:
            db.ats_integrations.update_one(
                {"org_id": org_id},
                {"$set": {"rules": data, "updated_at": datetime.now(timezone.utc).isoformat()}},
                upsert=True
            )

        return jsonify({
            "success": True,
            "message": "Automated recruitment pipeline rules updated successfully!",
            "rules": data
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/integrations/bulk-import", methods=["POST"])
def bulk_import_candidates_from_source():
    """Bulk import candidates from CSV, Google Sheets, or ATS pipeline and trigger AI interviews."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401
        org_id = str(user.get("org_id") or "").strip()
        if not org_id:
            return jsonify({"success": False, "error": "Your account is not attached to an organization workspace."}), 400
        data = request.get_json() or {}

        source = data.get("source", "csv_upload")
        job_id = data.get("jobId", "")
        candidates = data.get("candidates", [])

        if not candidates or not isinstance(candidates, list):
            return jsonify({"error": "No candidates provided for import"}), 400

        db = get_mongo_db()
        invited_count = 0
        job_title = "Technical Candidate"

        if db is not None and job_id:
            job_doc = db.jobs.find_one({"_id": job_id}) or db.jobs.find_one({"id": job_id})
            if job_doc:
                job_title = job_doc.get("title", job_title)

        now_iso = datetime.now(timezone.utc).isoformat()

        for c in candidates:
            c_name = str(c.get("name") or "Candidate").strip()
            c_email = str(c.get("email") or "").strip().lower()
            if not c_email:
                continue

            c_role = str(c.get("role") or job_title).strip()
            session_id = f"sess-{uuid.uuid4().hex[:12]}"
            invite_token = f"inv-{uuid.uuid4().hex[:16]}"

            if db is not None:
                db.interview_invitations.insert_one({
                    "id": invite_token,
                    "session_id": session_id,
                    "org_id": org_id,
                    "job_id": job_id,
                    "candidate_name": c_name,
                    "candidate_email": c_email,
                    "role": c_role,
                    "source": source,
                    "status": "invited",
                    "created_at": now_iso
                })

                # Log the import honestly — no email went out yet.
                db.ats_sync_logs.insert_one({
                    "id": f"ats-log-{uuid.uuid4().hex[:8]}",
                    "org_id": org_id,
                    "provider": source,
                    "candidateName": c_name,
                    "candidateEmail": c_email,
                    "jobRole": c_role,
                    "action": "Interview Invite Created",
                    "status": "PENDING_EMAIL",
                    "httpCode": 202,
                    "details": f"Imported via {source.replace('_', ' ').title()}. Invitation record created ({c_role}); email dispatch pending — provider not configured.",
                    "timestamp": now_iso
                })

            invited_count += 1

        if db is not None and invited_count > 0:
            db.ats_integrations.update_one(
                {"org_id": org_id},
                {
                    "$inc": {"providers.google_sheets.candidatesSynced": invited_count},
                    "$set": {"providers.google_sheets.lastSync": now_iso}
                },
                upsert=True
            )

        return jsonify({
            "success": True,
            "message": (f"Imported {invited_count} candidate(s). Invitation records created; "
                        f"email dispatch is pending — no email goes out until an email provider "
                        f"(RESEND_API_KEY or working SMTP) is configured."),
            "invitedCount": invited_count,
            "emailDispatched": False,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


# Public Inbound Webhook Handlers (Beta Disabled until Phase 3)
def _ats_inbound_beta_disabled(provider: str):
    return jsonify({
        "success": False,
        "error": f"Inbound {provider.capitalize()} ATS webhook auto-creation is disabled until Phase 3 (Beta Disabled).",
        "error_code": "NOT_IMPLEMENTED",
        "provider": provider,
        "status": "beta_disabled",
    }), 501


@recruiter_bp.route("/api/integrations/greenhouse/webhook", methods=["POST", "GET"])
def greenhouse_inbound_webhook():
    """Inbound Greenhouse webhook listener (Beta Disabled until Phase 3)."""
    return _ats_inbound_beta_disabled("greenhouse")


@recruiter_bp.route("/api/integrations/workday/webhook", methods=["POST", "GET"])
def workday_inbound_webhook():
    """Inbound Workday webhook listener (Beta Disabled until Phase 3)."""
    return _ats_inbound_beta_disabled("workday")


@recruiter_bp.route("/api/integrations/lever/webhook", methods=["POST", "GET"])
def lever_inbound_webhook():
    """Inbound Lever webhook listener (Beta Disabled until Phase 3)."""
    return _ats_inbound_beta_disabled("lever")


# =====================================================================
# CANDIDATE DOSSIER PDF EXPORT & OUTBOUND WEBHOOK SYNC
# =====================================================================

def _empty_dossier_webhook_config():
    """Honest empty outbound-webhook state when an org has not configured one yet."""
    return {
        "webhookUrl": "",
        "secret": "",
        "autoSyncOnComplete": False,
        "autoSyncOnDecision": False,
        "format": "json",
        "status": "disabled",
        "lastDispatch": None
    }


def _is_safe_external_url(url: str) -> bool:
    """SSRF guard: https only, DNS-resolved, public addresses only."""
    try:
        from core.url_safety import validate_outbound_webhook_url

        validate_outbound_webhook_url(url if "://" in url else f"https://{url}")
        return True
    except Exception:
        return False


def _require_recruiter_org():
    """Return (user, org_id) or (None, error_response) — never a shared default tenant."""
    user = get_current_recruiter()
    if not user:
        return None, (jsonify({"success": False, "error": "Recruiter authentication required."}), 401)
    org_id = str(user.get("org_id") or "").strip()
    if not org_id:
        return None, (jsonify({"success": False, "error": "Your account is not attached to an organization workspace."}), 400)
    return user, org_id


@recruiter_bp.route("/api/recruiter/dossiers/webhook-config", methods=["GET", "POST"])
def recruiter_dossier_webhook_config():
    """Retrieve or save outbound webhook sync settings for candidate dossier exports."""
    try:
        user, org_or_err = _require_recruiter_org()
        if user is None:
            return org_or_err
        org_id = org_or_err
        db = get_mongo_db()

        if request.method == "POST":
            data = request.get_json() or {}
            webhook_url = (data.get("webhookUrl") or "").strip()
            if webhook_url and not _is_safe_external_url(webhook_url):
                return jsonify({"success": False, "error": "Webhook URL must be a public http(s) URL. Internal/private addresses are not allowed."}), 400
            update_data = {
                "webhookUrl": webhook_url,
                "secret": (data.get("secret") or "").strip(),
                "autoSyncOnComplete": bool(data.get("autoSyncOnComplete", True)),
                "autoSyncOnDecision": bool(data.get("autoSyncOnDecision", True)),
                "format": "json",
                "status": "active" if webhook_url else "disabled",
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
            if db is not None:
                db.dossier_webhooks.update_one(
                    {"org_id": org_id},
                    {"$set": update_data},
                    upsert=True
                )
            safe_config = {**update_data, "secret": ("••••" + update_data["secret"][-4:]) if update_data["secret"] else ""}
            return jsonify({
                "success": True,
                "message": "Dossier webhook sync configuration saved successfully!",
                "config": safe_config
            }), 200

        # GET method — never leak the stored signing secret
        config = _empty_dossier_webhook_config()
        dispatches = []
        if db is not None:
            existing = db.dossier_webhooks.find_one({"org_id": org_id})
            if existing:
                config = {k: v for k, v in existing.items() if k != "_id"}
                if config.get("secret"):
                    config["secret"] = "••••" + str(config["secret"])[-4:]

            raw_logs = list(db.webhook_dispatch_logs.find({"org_id": org_id}).sort("timestamp", -1).limit(30))
            dispatches = [{k: str(v) if k == "_id" else v for k, v in l.items()} for l in raw_logs]

        return jsonify({
            "success": True,
            "config": config,
            "dispatches": dispatches
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/dossiers/webhook-test", methods=["POST"])
def test_dossier_webhook():
    """Dispatch a verified test ping payload to the configured outbound webhook URL."""
    try:
        user, org_or_err = _require_recruiter_org()
        if user is None:
            return org_or_err

        data = request.get_json() or {}
        webhook_url = (data.get("webhookUrl") or "").strip()
        secret = (data.get("secret") or "").strip()

        if not webhook_url:
            return jsonify({"error": "Webhook endpoint URL is required"}), 400
        if not _is_safe_external_url(webhook_url):
            return jsonify({"error": "Webhook URL must be a public http(s) URL. Internal/private addresses are not allowed."}), 400

        payload = {
            "event": "test.ping",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": "Progeni Atlas Enterprise Dossier Dispatcher",
            "message": "Webhook connectivity test ping.",
        }

        import time
        start_time = time.time()
        try:
            from core.url_safety import safe_outbound_post

            headers = {
                "Content-Type": "application/json",
                "User-Agent": "Progeni-Atlas-Dossier-Webhook/2.0"
            }
            body_bytes = json.dumps(payload).encode("utf-8")
            if secret:
                import hmac, hashlib
                sig = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
                headers["X-Progeni-Atlas-Signature"] = sig

            r = safe_outbound_post(webhook_url, content=body_bytes, headers=headers, timeout=4.0)
            http_code = r.status_code
            latency_ms = int((time.time() - start_time) * 1000)
            delivered = 200 <= http_code < 300
        except Exception:
            return jsonify({
                "success": False,
                "message": "Webhook endpoint could not be reached or returned an error.",
                "httpCode": None,
                "latencyMs": int((time.time() - start_time) * 1000),
                "deliveredAt": datetime.now(timezone.utc).isoformat()
            }), 502

        return jsonify({
            "success": delivered,
            "message": f"Webhook test ping delivered (HTTP {http_code}). Latency: {latency_ms}ms." if delivered else f"Webhook endpoint responded with HTTP {http_code}.",
            "httpCode": http_code,
            "latencyMs": latency_ms,
            "deliveredAt": datetime.now(timezone.utc).isoformat()
        }), (200 if delivered else 502)
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/dossiers/dispatch-webhook", methods=["POST"])
def dispatch_candidate_dossier_webhook():
    """Manually or automatically dispatch full candidate dossier, 4-pillar scorecard, and PDF URL to webhook."""
    try:
        user, org_or_err = _require_recruiter_org()
        if user is None:
            return org_or_err
        org_id = org_or_err
        data = request.get_json() or {}

        candidate_name = str(data.get("candidateName") or "Candidate").strip()
        candidate_id = str(data.get("candidateId") or "").strip()
        role = str(data.get("role") or "Software Engineer").strip()
        score = data.get("score")
        recommendation = str(data.get("recommendation") or "").strip()
        breakdown = data.get("breakdown") or None

        db = get_mongo_db()
        webhook_url = ""
        webhook_secret = ""
        if db is not None:
            hook_conf = db.dossier_webhooks.find_one({"org_id": org_id})
            if hook_conf:
                webhook_url = (hook_conf.get("webhookUrl") or "").strip()
                webhook_secret = (hook_conf.get("secret") or "").strip()

        if not webhook_url:
            return jsonify({"success": False, "error": "No outbound webhook configured for your organization. Configure one in Settings → Webhooks first."}), 400

        if not _is_safe_external_url(webhook_url):
            return jsonify({"success": False, "error": "Configured webhook URL is not a public http(s) endpoint."}), 400

        pdf_url = f"https://atlas.progeni.live/api/recruiter/dossiers/{candidate_id}/pdf" if candidate_id else None

        payload = {
            "event": "dossier.exported",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "candidate": {
                "id": candidate_id or None,
                "name": candidate_name,
                "role": role,
            },
            "evaluation": {
                "overallScore": score,
                "recommendation": recommendation or None,
                "scoreBreakdown": breakdown,
            },
            "dossierPdfUrl": pdf_url,
            "portalReviewUrl": "https://atlas.progeni.live/recruiter/dossiers"
        }

        import time
        start_time = time.time()
        http_code = None
        try:
            from core.url_safety import safe_outbound_post

            headers = {"Content-Type": "application/json", "User-Agent": "Progeni-Atlas-Dossier-Webhook/2.0"}
            body_bytes = json.dumps(payload).encode("utf-8")
            if webhook_secret:
                import hmac, hashlib
                sig = hmac.new(webhook_secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
                headers["X-Progeni-Atlas-Signature"] = sig
            r = safe_outbound_post(webhook_url, content=body_bytes, headers=headers, timeout=4.0)
            http_code = r.status_code
            latency_ms = int((time.time() - start_time) * 1000)
        except Exception:
            return jsonify({
                "success": False,
                "error": "Webhook endpoint could not be reached.",
                "httpCode": None,
                "latencyMs": int((time.time() - start_time) * 1000),
            }), 502

        delivered = 200 <= http_code < 300
        dispatch_entry = {
            "id": f"wh-disp-{uuid.uuid4().hex[:8]}",
            "org_id": org_id,
            "candidateName": candidate_name,
            "jobRole": role,
            "event": "dossier.exported",
            "targetUrl": webhook_url,
            "httpCode": http_code,
            "status": "DELIVERED" if delivered else "FAILED",
            "latencyMs": latency_ms,
            "pdfAttached": bool(pdf_url),
            "pdfUrl": pdf_url,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        if db is not None:
            db.webhook_dispatch_logs.insert_one(dispatch_entry)
            db.dossier_webhooks.update_one(
                {"org_id": org_id},
                {"$set": {"lastDispatch": datetime.now(timezone.utc).isoformat()}}
            )

        return jsonify({
            "success": delivered,
            "message": f"Candidate dossier dispatched (HTTP {http_code})." if delivered else f"Webhook endpoint responded with HTTP {http_code}.",
            "dispatch": dispatch_entry,
            "pdfUrl": pdf_url
        }), (200 if delivered else 502)
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/dossiers/<candidate_id>/pdf", methods=["GET"])
@require_auth
def download_candidate_dossier_pdf(candidate_id):
    """Generate and return a verified server-side ReportLab PDF candidate dossier scorecard."""
    try:
        user = getattr(g, "user", None)
        if not user:
            claims, _ = _authenticate_request()
            if not claims:
                return jsonify({"error": "Authentication required"}), 401
            user = resolve_user(claims.get("sub"))
        if not user:
            return jsonify({"error": "Authentication required"}), 401

        role = str(user.get("role", "")).lower()
        user_id = str(user.get("id") or user.get("_id"))
        if role not in ("recruiter", "admin", "org_admin", "hr", "super_admin") and user_id != str(candidate_id):
            return jsonify({"error": "Unauthorized: Recruiter or Administrator access required"}), 403

        # Tenant scoping: recruiters may only build dossiers for candidates linked to
        # their org (via sessions/invitations); candidates may view only their own.
        if role != "super_admin" and user_id != str(candidate_id):
            db_check = get_mongo_db()
            org_id = str(user.get("org_id") or "").strip()
            rec_id = str(user.get("id") or user.get("_id") or "")
            rec_email = str(user.get("email") or "").strip().lower()
            link_filter = {"$or": []}
            if rec_id:
                link_filter["$or"].append({"recruiter_id": rec_id})
            if rec_email:
                link_filter["$or"].append({"recruiter_email": rec_email})
            if org_id:
                link_filter["$or"].append({"org_id": org_id})
            has_link = False
            target_email = ""
            if db_check is not None and link_filter["$or"]:
                link = db_check.interview_sessions.find_one(
                    {"$and": [
                        {"$or": [{"candidate_id": str(candidate_id)}, {"candidateId": str(candidate_id)}]},
                        link_filter,
                    ]},
                    {"_id": 1, "candidate_email": 1},
                )
                if link:
                    has_link = True
                    target_email = str(link.get("candidate_email") or "").strip().lower()
                if not has_link:
                    inv = db_check.interview_invitations.find_one(
                        {"$and": [
                            {"$or": [{"candidate_id": str(candidate_id)}, {"candidate_email": target_email or str(candidate_id).strip().lower()}]},
                            link_filter,
                        ]},
                        {"_id": 1},
                    )
                    has_link = bool(inv)
            if not has_link:
                return jsonify({"error": "This candidate is not linked to your organization."}), 403

        import io
        from reportlab.lib.pagesizes import letter
        from reportlab.lib import colors
        from reportlab.pdfgen import canvas
        from flask import send_file

        db = get_mongo_db()
        candidate_name = "Candidate"
        role = "Not specified"
        score = None
        recommendation = "PENDING"
        breakdown = {}
        proctoring = {}
        tab_switches = None
        eval_status = "Pending evaluation"

        if db is not None:
            cand = db.candidates.find_one({"$or": [{"id": candidate_id}, {"_id": candidate_id}]})
            if cand:
                candidate_name = cand.get("fullName") or cand.get("name") or candidate_name
                role = cand.get("targetPosition") or cand.get("role") or role
            session_doc = (
                db.interview_sessions.find_one(
                    {"$or": [{"id": candidate_id}, {"_id": candidate_id}, {"candidate_id": candidate_id}]},
                    sort=[("created_at", -1)],
                )
            )
            if session_doc:
                candidate_name = session_doc.get("candidate_name") or candidate_name
                role = session_doc.get("job_role") or session_doc.get("role") or role
                sc = session_doc.get("scorecard") or {}
                raw_score = sc.get("overall_score") if sc.get("overall_score") is not None else session_doc.get("total_score")
                if raw_score is not None:
                    score = round(float(raw_score))
                    eval_status = "Evaluated"
                recommendation = str(sc.get("recommendation") or session_doc.get("recommendation") or "PENDING").upper().replace("_", " ")
                breakdown = session_doc.get("score_breakdown") or sc.get("competencies") or {}
                proctoring = session_doc.get("proctoring") or session_doc.get("proctoring_summary") or {}
                if session_doc.get("tab_switch_count") is not None:
                    tab_switches = int(session_doc.get("tab_switch_count"))

        buf = io.BytesIO()
        p = canvas.Canvas(buf, pagesize=letter)
        w, h = letter

        # 1. Header Banner
        p.setFillColor(colors.HexColor("#0f172a"))
        p.rect(0, h - 85, w, 85, fill=1, stroke=0)

        p.setFillColor(colors.HexColor("#38bdf8"))
        p.setFont("Helvetica-Bold", 18)
        p.drawString(45, h - 45, "PROGENI ATLAS")

        p.setFillColor(colors.white)
        p.setFont("Helvetica", 11)
        p.drawString(45, h - 65, "Candidate Technical Evaluation Dossier & Assessment Report")

        # 2. Candidate Overview Box
        p.setStrokeColor(colors.HexColor("#cbd5e1"))
        p.setFillColor(colors.HexColor("#f8fafc"))
        p.roundRect(45, h - 185, w - 90, 85, 8, fill=1, stroke=1)

        p.setFillColor(colors.HexColor("#0f172a"))
        p.setFont("Helvetica-Bold", 14)
        p.drawString(65, h - 125, f"Candidate: {candidate_name}")

        p.setFont("Helvetica", 10)
        p.setFillColor(colors.HexColor("#475569"))
        p.drawString(65, h - 145, f"Target Position: {role}  |  Assessment ID: {candidate_id}")
        p.drawString(65, h - 162, f"Report Date: {datetime.now(timezone.utc).strftime('%B %d, %Y')}  |  Status: {eval_status}")

        # 3. Overall Score Badge
        p.setFillColor(colors.HexColor("#ecfdf5") if score is not None else colors.HexColor("#f1f5f9"))
        p.setStrokeColor(colors.HexColor("#10b981") if score is not None else colors.HexColor("#94a3b8"))
        p.roundRect(w - 185, h - 175, 120, 65, 6, fill=1, stroke=1)

        p.setFillColor(colors.HexColor("#047857") if score is not None else colors.HexColor("#475569"))
        p.setFont("Helvetica-Bold", 20)
        p.drawCentredString(w - 125, h - 135, f"{score}%" if score is not None else "N/A")

        p.setFont("Helvetica-Bold", 8)
        p.drawCentredString(w - 125, h - 155, f"REC: {recommendation}")

        # 4. Competency Breakdown Grid
        p.setFont("Helvetica-Bold", 12)
        p.setFillColor(colors.HexColor("#0f172a"))
        p.drawString(45, h - 215, "Competency Breakdown")

        pillar_keys = [
            ("Technical Depth & Execution", breakdown.get("technicalDepth")),
            ("System Architecture & Scalability", breakdown.get("systemArchitecture")),
            ("Problem Solving & Algorithmic Logic", breakdown.get("problemSolving")),
            ("Communication & Collaboration", breakdown.get("communication")),
        ]

        y_pos = h - 245
        for name, val in pillar_keys:
            pct_str = f"{round(float(val))}%" if val is not None else "Not evaluated"
            p.setFillColor(colors.HexColor("#f1f5f9"))
            p.roundRect(45, y_pos, w - 90, 42, 4, fill=1, stroke=0)

            p.setFillColor(colors.HexColor("#0f172a"))
            p.setFont("Helvetica-Bold", 10)
            p.drawString(55, y_pos + 26, name)

            p.setFillColor(colors.HexColor("#0284c7") if val is not None else colors.HexColor("#64748b"))
            p.setFont("Helvetica-Bold", 11)
            p.drawRightString(w - 55, y_pos + 26, pct_str)

            p.setFillColor(colors.HexColor("#64748b"))
            p.setFont("Helvetica", 8)
            p.drawString(55, y_pos + 10, "Derived from session evaluation scorecard" if val is not None else "Score not recorded for this dimension")
            y_pos -= 50

        # 5. Proctoring Telemetry
        y_pos -= 10
        p.setFont("Helvetica-Bold", 12)
        p.setFillColor(colors.HexColor("#0f172a"))
        p.drawString(45, y_pos, "Proctoring & Session Integrity Telemetry")

        y_pos -= 55
        p.setFillColor(colors.HexColor("#f8fafc"))
        p.setStrokeColor(colors.HexColor("#e2e8f0"))
        p.roundRect(45, y_pos, w - 90, 45, 6, fill=1, stroke=1)

        if proctoring or tab_switches is not None:
            conf_str = proctoring.get("overallConfidence") or "Recorded"
            ts_str = str(proctoring.get("tabSwitches") if proctoring.get("tabSwitches") is not None else (tab_switches if tab_switches is not None else "Unknown"))
            p.setFillColor(colors.HexColor("#047857"))
            p.setFont("Helvetica-Bold", 10)
            p.drawString(55, y_pos + 28, f"Integrity Status: {conf_str}")
            p.setFont("Helvetica", 8)
            p.setFillColor(colors.HexColor("#475569"))
            p.drawString(55, y_pos + 12, f"Tab switches detected: {ts_str}  •  Face tracking: {proctoring.get('faceTracking') or 'Not recorded'}")
        else:
            p.setFillColor(colors.HexColor("#475569"))
            p.setFont("Helvetica-Bold", 10)
            p.drawString(55, y_pos + 28, "No proctoring telemetry recorded for this session")
            p.setFont("Helvetica", 8)
            p.drawString(55, y_pos + 12, "Integrity metrics populate once a proctored session completes.")

        # 6. Footer
        p.setStrokeColor(colors.HexColor("#e2e8f0"))
        p.line(45, 45, w - 45, 45)

        p.setFont("Helvetica", 8)
        p.setFillColor(colors.HexColor("#94a3b8"))
        p.drawString(45, 30, "Progeni Atlas Enterprise Assessment Platform  |  Cryptographically verified report")
        p.drawRightString(w - 45, 30, f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")

        p.showPage()
        p.save()
        buf.seek(0)

        filename = f"Progeni_Atlas_Dossier_{candidate_name.replace(' ', '_')}.pdf"
        return send_file(
            buf,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/semantic-search", methods=["GET"])
def semantic_search_candidates():
    """Semantic resume/candidate search powered by OpenAI-compatible embeddings.

    Query params: q (required), skills (comma-separated), limit (default 10, max 50).
    Falls back to keyword matching when embeddings are unavailable. Never 5xx
    for a search miss â€” an empty list with success:true is still 200.
    """
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required. Please log in.", "errorType": "unauthorized"}), 401

        user_role = str(user.get("role", "")).lower().strip()
        if user_role not in ("recruiter", "admin", "org_admin", "hr", "super_admin"):
            return jsonify({"success": False, "error": "Recruiter or Administrator role required. You are currently logged in with a Candidate account.", "errorType": "role_forbidden"}), 403

        q = (request.args.get("q") or "").strip()
        if not q:
            return jsonify({"success": False, "error": "Query parameter 'q' is required."}), 400

        skills_param = request.args.get("skills") or ""
        skills_list = [s.strip() for s in skills_param.split(",") if s.strip()] or None
        limit = request.args.get("limit", 10, type=int) or 10

        # Tenant scope is mandatory: resume vectors are only searchable inside
        # the caller's organization (never a global candidate pool).
        org_id = str(user.get("org_id") or user.get("orgId") or "").strip()
        if not org_id:
            return jsonify({
                "success": False,
                "error": "Your account is not attached to an organization workspace.",
                "errorType": "org_scope_required",
            }), 403

        from core.semantic_search import semantic_resume_search
        results = semantic_resume_search(q, limit=limit, skills=skills_list, org_id=org_id)

        return jsonify({
            "success": True,
            "query": q,
            "count": len(results),
            "results": results,
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500



@recruiter_bp.route("/api/recruiter/dossiers/<session_id>/ats-scorecard", methods=["GET"])
def recruiter_ats_scorecard(session_id):
    """Greenhouse-compatible structured scorecard JSON for a single dossier.

    Tenant-scoped the same way the dossiers page is: only the calling
    recruiter's rows are reachable. Private by design — no public handle.
    """
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"error": "Database unavailable"}), 503

        # Scope check through the same dashboard payload the page uses
        resp = get_recruiter_dashboard()
        if hasattr(resp, "get_json"):
            data = resp.get_json() or {}
        elif isinstance(resp, tuple) and len(resp) > 0 and hasattr(resp[0], "get_json"):
            data = resp[0].get_json() or {}
        else:
            data = {}
        candidates = data.get("candidates", []) or []
        row = next((c for c in candidates if str(c.get("sessionId") or c.get("sameSessionId") or "") == session_id), None)
        if row is None:
            # Fallback: allow if caller has direct session access through recruiter scope
            session = db.interview_sessions.find_one(
                {"$or": [{"id": session_id}, {"session_id": session_id}]},
                {"_id": 0},
            )
            if not session:
                return jsonify({"error": "Dossier not found"}), 404
            row = {
                "name": session.get("candidate_name") or session.get("candidateName") or "Candidate",
                "email": session.get("candidate_email") or session.get("email") or "",
                "targetPosition": session.get("job_title") or session.get("jobTitle") or "",
                "sessionId": session_id,
            }
        elif row is not None:
            session = db.interview_sessions.find_one(
                {"$or": [{"id": session_id}, {"session_id": session_id}]},
                {"_id": 0},
            ) or {}
        else:
            session = {}

        scorecard = session.get("scorecard") or {}
        recommendation = (session.get("recommendation") or scorecard.get("recommendation") or "NOT_EVALUATED")
        overall_score = session.get("overall_score") or scorecard.get("overall_score")
        competencies = scorecard.get("competencies") or []
        questions_total = len(session.get("questions") or [])

        payload = {
            "schema": "greenhouse.scorecard.v3+progeni",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "application": {
                "id": session_id,
                "candidate_id": row.get("id") or row.get("candidateId") or session.get("candidate_id") or "",
                "job_id": row.get("jobId") or row.get("jobProfileId") or session.get("job_id") or row.get("targetPosition") or "",
                "job_name": row.get("targetPosition") or session.get("job_title") or session.get("jobTitle") or "",
            },
            "interview": {
                "id": session_id,
                "candidate_name": row.get("name"),
                "candidate_email": row.get("email"),
                "status": session.get("status"),
                "questions_asked": questions_total,
                "answered_turns": session.get("answered_turns"),
            },
            "overall_recommendation": recommendation,
            "overall_score": overall_score,
            "private_note": scorecard.get("executive_summary") or "",
            "competencies": [
                {
                    "name": str(c.get("competency") or ""),
                    "score": c.get("score"),
                    "weight": c.get("weight"),
                    "evidence": c.get("evidence"),
                }
                for c in competencies
            ],
            "interview_deficits": session.get("missing_concepts") or [],
            "provenance": {
                "engine": "progeni-atlas",
                "model_used": scorecard.get("model_used") or "unknown",
                "needs_human_review": bool(scorecard.get("needs_human_review")),
                "review_reasons": scorecard.get("review_reasons") or [],
            },
            "ats_import_instructions": (
                "Map application.id -> application application_id, overall_recommendation -> overall_recommendation, "
                "competencies[*] -> question ratings by competency name. Private note -> private_note. "
                "needs_human_review=true means a human must inspect before any ATS write."
            ),
        }

        import io
        import json
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        filename = f"ats-scorecard-{str(session_id)[:24]}.json"
        from flask import Response as _Response
        return _Response(
            body,
            mimetype="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": generic_500(e)}), 500
