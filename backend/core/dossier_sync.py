"""Auto-dispatch candidate dossiers to a tenant's outbound webhook.

The recruiter UI stores ``autoSyncOnComplete`` / ``autoSyncOnDecision`` on the
``dossier_webhooks`` document. This module is the server-side consumer of those
flags: interview completion and hiring-decision paths call
:func:`maybe_dispatch_dossier`, which no-ops when no webhook is configured, the
flag is off, or the same event was already delivered for that session.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
import uuid
from datetime import datetime, timezone

logger = logging.getLogger("progeni_atlas.dossier_sync")

EVENT_FLAGS = {
    "dossier.evaluation_completed": "autoSyncOnComplete",
    "dossier.decision_updated": "autoSyncOnDecision",
}

PORTAL_REVIEW_URL = "https://atlas.progeni.live/recruiter/dossiers"
DOSSIER_PDF_BASE = "https://atlas.progeni.live/api/recruiter/dossiers"


def maybe_dispatch_dossier(
    db,
    org_id,
    event: str,
    *,
    candidate: dict | None = None,
    evaluation: dict | None = None,
    session_id: str | None = None,
) -> dict | None:
    """Dispatch a dossier payload if the org opted in for ``event``.

    Returns the dispatch log entry when something was sent, otherwise ``None``.
    Never raises: webhook trouble must not break interview completion or a
    hiring decision.
    """
    flag = EVENT_FLAGS.get(event)
    if db is None or not org_id or not flag:
        return None

    try:
        org_id = str(org_id)
        conf = db.dossier_webhooks.find_one({"org_id": org_id})
        if not conf or not conf.get(flag):
            return None
        webhook_url = str(conf.get("webhookUrl") or "").strip()
        if not webhook_url:
            return None

        # One dispatch per (org, session, event) even if the event path retries.
        dedupe = {"org_id": org_id, "event": event}
        if session_id:
            dedupe["sessionId"] = str(session_id)
            if db.webhook_dispatch_logs.find_one(dedupe):
                return None

        from core.url_safety import safe_outbound_post, validate_outbound_webhook_url

        validate_outbound_webhook_url(webhook_url)

        candidate = candidate or {}
        candidate_id = str(candidate.get("id") or "").strip()
        payload = {
            "event": event,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": str(session_id) if session_id else None,
            "candidate": {
                "id": candidate_id or None,
                "name": candidate.get("name") or "Candidate",
                "role": candidate.get("role") or "Software Engineer",
            },
            "evaluation": evaluation or {},
            "dossierPdfUrl": f"{DOSSIER_PDF_BASE}/{candidate_id}/pdf" if candidate_id else None,
            "portalReviewUrl": PORTAL_REVIEW_URL,
        }

        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "Progeni-Atlas-Dossier-Webhook/2.0"}
        secret = str(conf.get("secret") or "").strip()
        if secret:
            headers["X-Progeni-Atlas-Signature"] = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()

        started = time.time()
        http_code = None
        try:
            resp = safe_outbound_post(webhook_url, content=body, headers=headers, timeout=4.0)
            http_code = resp.status_code
        except Exception as exc:
            logger.warning("dossier auto-sync delivery failed for org %s: %s", org_id, exc)
        latency_ms = int((time.time() - started) * 1000)

        delivered = bool(http_code and 200 <= http_code < 300)
        entry = {
            "id": f"wh-disp-{uuid.uuid4().hex[:8]}",
            "org_id": org_id,
            "sessionId": str(session_id) if session_id else None,
            "candidateName": candidate.get("name") or "Candidate",
            "jobRole": candidate.get("role") or "Software Engineer",
            "event": event,
            "targetUrl": webhook_url,
            "httpCode": http_code,
            "status": "DELIVERED" if delivered else "FAILED",
            "latencyMs": latency_ms,
            "pdfAttached": bool(candidate_id),
            "source": "auto",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        db.webhook_dispatch_logs.insert_one(entry)
        db.dossier_webhooks.update_one(
            {"org_id": org_id},
            {"$set": {"lastDispatch": entry["timestamp"]}},
        )
        entry.pop("_id", None)
        return entry
    except Exception as exc:
        logger.warning("dossier auto-sync skipped: %s", exc)
        return None
