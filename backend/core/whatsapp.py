"""WhatsApp notifications (Meta Cloud API first, Twilio fallback).

This deployment has no WhatsApp provider configured yet, so every send
returns an explicit "not configured" result instead of failing silently.
Set WHATSAPP_TOKEN + WHATSAPP_PHONE_NUMBER_ID (Meta), or
TWILIO_ACCOUNT_SID + TWILIO_AUTH_TOKEN + TWILIO_WHATSAPP_FROM, to activate.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any

import httpx

logger = logging.getLogger("progeni_atlas.whatsapp")

_META_GRAPH_VERSION = "v20.0"


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _digits(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")


def whatsapp_provider_status() -> dict[str, Any]:
    """Which WhatsApp path is configured. Never returns secrets."""
    if _env("WHATSAPP_TOKEN") and _env("WHATSAPP_PHONE_NUMBER_ID"):
        return {"provider": "meta_cloud", "configured": True}
    if _env("TWILIO_ACCOUNT_SID") and _env("TWILIO_AUTH_TOKEN") and _env("TWILIO_WHATSAPP_FROM"):
        return {"provider": "twilio", "configured": True}
    return {"provider": None, "configured": False}


def send_whatsapp_message(to_phone: str, body: str) -> tuple[bool, str | None]:
    """Send a plain text WhatsApp message. Returns (ok, error_message)."""
    digits = _digits(to_phone)
    if len(digits) < 8:
        return False, "Invalid WhatsApp recipient number."
    text = (body or "").strip()
    if not text:
        return False, "WhatsApp message body is empty."

    try:
        from core.feature_flags import is_enabled

        if not is_enabled("whatsapp_notifications"):
            return False, "WhatsApp notifications are disabled by a platform feature flag."
    except Exception:  # noqa: BLE001
        pass

    provider = whatsapp_provider_status()
    if provider["provider"] == "meta_cloud":
        url = f"https://graph.facebook.com/{_META_GRAPH_VERSION}/{_env('WHATSAPP_PHONE_NUMBER_ID')}/messages"
        try:
            response = httpx.post(
                url,
                headers={
                    "Authorization": f"Bearer {_env('WHATSAPP_TOKEN')}",
                    "Content-Type": "application/json",
                },
                json={
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": digits,
                    "type": "text",
                    "text": {"preview_url": False, "body": text},
                },
                timeout=15.0,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("[WhatsApp] Meta send failed")
            return False, f"WhatsApp send failed: {exc}"
        if response.status_code >= 400:
            logger.error("[WhatsApp] Meta rejected message: %s %s", response.status_code, response.text[:300])
            return False, f"WhatsApp provider rejected the message ({response.status_code})."
        logger.info("[WhatsApp] Meta accepted message")
        return True, None

    if provider["provider"] == "twilio":
        sid = _env("TWILIO_ACCOUNT_SID")
        url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
        sender = _env("TWILIO_WHATSAPP_FROM")
        if not sender.startswith("whatsapp:"):
            sender = f"whatsapp:{sender}"
        try:
            response = httpx.post(
                url,
                auth=(sid, _env("TWILIO_AUTH_TOKEN")),
                data={
                    "From": sender,
                    "To": f"whatsapp:+{digits}",
                    "Body": text,
                },
                timeout=15.0,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("[WhatsApp] Twilio send failed")
            return False, f"WhatsApp send failed: {exc}"
        if response.status_code >= 400:
            logger.error("[WhatsApp] Twilio rejected message: %s %s", response.status_code, response.text[:300])
            return False, f"WhatsApp provider rejected the message ({response.status_code})."
        logger.info("[WhatsApp] Twilio accepted message")
        return True, None

    return False, (
        "WhatsApp is not configured. Set WHATSAPP_TOKEN + WHATSAPP_PHONE_NUMBER_ID "
        "or Twilio credentials."
    )
