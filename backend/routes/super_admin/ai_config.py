from __future__ import annotations

import os
import uuid
import re
import time
import traceback
from datetime import datetime, timezone, timedelta

import pymongo
from bson import ObjectId
from flask import request, jsonify, g, make_response

from core.http_utils import generic_500
from core.db import get_mongo_db, check_mongo_connection, check_qdrant_connection
from core.audit_chain import chain_append
from core.admin_utils import audit_admin
from core.approvals import require_approval
from core.secrets_crypto import decrypt_secret, encrypt_secret, encryption_available
from core.security import _authenticate_request, resolve_user, require_auth, require_super_admin, require_support_reason
from core.catalog import (
    _catalog_rows, _catalog_collection, _normalize_catalog_payload,
    _catalog_string_list, _catalog_id, _ensure_catalog_seeded,
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION, DRILL_CATALOG,
)
from routes.super_admin.blueprint import super_admin_bp

def _mask_api_key(key: str) -> str | None:
    clean = (key or "").strip()
    if not clean:
        return None
    if len(clean) <= 6:
        return "â€¢â€¢â€¢â€¢" + clean[-2:]
    return f"{clean[:4]}...{clean[-4:]}"


def _probe_ai_provider(kind: str, base_url: str, api_key: str, api_version: str | None = None) -> dict:
    clean_key = (api_key or "").strip()
    if not clean_key:
        return {"ok": False, "latencyMs": None, "error": "API key not configured"}

    import httpx

    base = (base_url or "").strip().rstrip("/")
    start = time.perf_counter()
    try:
        if kind == "google":
            ver = (api_version or "v1beta").strip("/")
            target = f"{base or 'https://generativelanguage.googleapis.com'}/{ver}/models?pageSize=1&key={clean_key}"
            resp = httpx.get(target, timeout=5.0)
        elif kind == "anthropic":
            target = f"{base or 'https://api.anthropic.com'}/v1/models"
            resp = httpx.get(target, headers={"x-api-key": clean_key, "anthropic-version": "2023-06-01"}, timeout=5.0)
        else:
            target = f"{base or 'https://api.openai.com/v1'}/models"
            resp = httpx.get(target, headers={"Authorization": f"Bearer {clean_key}"}, timeout=5.0)

        elapsed_ms = max(1, int((time.perf_counter() - start) * 1000))
        if 200 <= resp.status_code < 300:
            return {"ok": True, "latencyMs": elapsed_ms, "error": None}
        return {"ok": False, "latencyMs": elapsed_ms, "error": f"HTTP {resp.status_code}"}
    except Exception as exc:
        elapsed_ms = max(1, int((time.perf_counter() - start) * 1000))
        return {"ok": False, "latencyMs": elapsed_ms, "error": type(exc).__name__}


def _env_fallback_models(now_iso: str) -> list[dict]:
    models = []
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    openai_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    openrouter_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()

    if gemini_key:
        models.append({
            "id": "env-gemini",
            "label": "Google Gemini (Env)",
            "kind": "google",
            "baseUrl": "https://generativelanguage.googleapis.com",
            "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
            "apiVersion": "v1beta",
            "preset": "gemini",
            "enabled": True,
            "priority": 1,
            "hasKey": True,
            "keyFingerprint": _mask_api_key(gemini_key),
            "keyUpdatedAt": None,
            "lastTest": None,
            "createdAt": now_iso,
            "createdBy": "env",
            "updatedAt": now_iso,
            "updatedBy": "env",
        })
    if openai_key:
        models.append({
            "id": "env-openai",
            "label": "OpenAI (Env)",
            "kind": "openai",
            "baseUrl": "https://api.openai.com/v1",
            "model": os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            "apiVersion": None,
            "preset": "openai",
            "enabled": True,
            "priority": len(models) + 1,
            "hasKey": True,
            "keyFingerprint": _mask_api_key(openai_key),
            "keyUpdatedAt": None,
            "lastTest": None,
            "createdAt": now_iso,
            "createdBy": "env",
            "updatedAt": now_iso,
            "updatedBy": "env",
        })
    if openrouter_key:
        models.append({
            "id": "env-openrouter",
            "label": "OpenRouter (Env)",
            "kind": "custom",
            "baseUrl": "https://openrouter.ai/api/v1",
            "model": os.environ.get("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
            "apiVersion": None,
            "preset": "openrouter",
            "enabled": True,
            "priority": len(models) + 1,
            "hasKey": True,
            "keyFingerprint": _mask_api_key(openrouter_key),
            "keyUpdatedAt": None,
            "lastTest": None,
            "createdAt": now_iso,
            "createdBy": "env",
            "updatedAt": now_iso,
            "updatedBy": "env",
        })
    return models


def _public_ai_model(doc: dict) -> dict:
    clean = dict(doc)
    clean.pop("_id", None)
    raw_key = clean.pop("api_key", None) or clean.pop("apiKey", None) or ""
    if raw_key:
        clean["hasKey"] = True
        clean["keyFingerprint"] = clean.get("keyFingerprint") or _mask_api_key(raw_key)
    else:
        clean["hasKey"] = bool(clean.get("hasKey", False))
        if not clean["hasKey"]:
            clean["keyFingerprint"] = None
    return clean


@super_admin_bp.route("/api/super-admin/ai-config", methods=["GET"])
@require_super_admin
def super_admin_ai_config():
    try:
        db = get_mongo_db()
        now_iso = datetime.now(timezone.utc).isoformat()
        stored_docs = (
            list(db.ai_provider_models.find({}).sort("priority", 1))
            if db is not None
            else []
        )
        using_env = len(stored_docs) == 0
        models = (
            _env_fallback_models(now_iso)
            if using_env
            else [_public_ai_model(d) for d in stored_docs]
        )

        enabled_models = [m for m in models if m.get("enabled")]
        active_chain = [
            {
                "id": m["id"],
                "label": m.get("label", m.get("model")),
                "kind": m.get("kind", "google"),
                "model": m.get("model", ""),
                "source": "environment" if using_env else "registry",
                "configured": bool(m.get("hasKey")),
            }
            for m in enabled_models
        ]

        presets = [
            {"id": "gemini", "label": "Google AI Studio", "kind": "google", "base_url": "https://generativelanguage.googleapis.com", "model_hint": "gemini-2.5-flash"},
            {"id": "openai", "label": "OpenAI Platform", "kind": "openai", "base_url": "https://api.openai.com/v1", "model_hint": "gpt-4o-mini"},
            {"id": "openrouter", "label": "OpenRouter", "kind": "custom", "base_url": "https://openrouter.ai/api/v1", "model_hint": "openai/gpt-4o-mini"},
        ]

        return jsonify({
            "success": True,
            "configuration": {
                "maxEnabled": 5,
                "enabledCount": len(enabled_models),
                "registryEmpty": using_env,
                "usingEnvironmentFallback": using_env,
                "encryptionAvailable": encryption_available(),
            },
            "models": models,
            "activeChain": active_chain,
            "presets": presets,
            "kinds": ["google", "openai", "anthropic", "custom"],
            "recentChanges": [],
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/models", methods=["POST"])
@require_super_admin
@require_support_reason
def super_admin_ai_add_model():
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        label = str(data.get("label", "")).strip()
        base_url = str(data.get("baseUrl", "")).strip()
        model = str(data.get("model", "")).strip()
        kind = str(data.get("kind", "google")).strip().lower()
        if not label or not base_url or not model:
            return jsonify({"success": False, "error": "label, baseUrl, and model are required"}), 400

        now_iso = datetime.now(timezone.utc).isoformat()
        api_key = str(data.get("apiKey") or "").strip()
        actor = (getattr(g, "user", None) or {}).get("email") or "super_admin"
        next_priority = db.ai_provider_models.count_documents({}) + 1
        entry = {
            "id": f"ai-{uuid.uuid4().hex[:10]}",
            "label": label,
            "kind": kind,
            "baseUrl": base_url,
            "model": model,
            "apiVersion": (data.get("apiVersion") or None),
            "preset": (data.get("preset") or None),
            "enabled": bool(data.get("enabled", True)),
            "priority": next_priority,
            "apiKey": encrypt_secret(api_key),
            "hasKey": bool(api_key),
            "keyFingerprint": _mask_api_key(api_key),
            "keyUpdatedAt": now_iso if api_key else None,
            "lastTest": None,
            "createdAt": now_iso,
            "createdBy": actor,
            "updatedAt": now_iso,
            "updatedBy": actor,
        }
        db.ai_provider_models.insert_one(entry)
        audit_admin(db, "ai_config.model_added", "ai_provider_model", entry["id"], {"label": label, "kind": kind, "model": model})
        return jsonify({"success": True, "model": _public_ai_model(entry)}), 201
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/models/<model_id>", methods=["PATCH", "DELETE"])
@require_super_admin
@require_support_reason
def super_admin_ai_modify_model(model_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        existing = db.ai_provider_models.find_one({"id": model_id})
        if not existing:
            return jsonify({"success": False, "error": "Model entry not found"}), 404

        if request.method == "DELETE":
            db.ai_provider_models.delete_one({"id": model_id})
            audit_admin(db, "ai_config.model_deleted", "ai_provider_model", model_id, {"label": existing.get("label")})
            return jsonify({"success": True}), 200

        data = request.get_json() or {}
        now_iso = datetime.now(timezone.utc).isoformat()
        actor = (getattr(g, "user", None) or {}).get("email") or "super_admin"
        updates = {"updatedAt": now_iso, "updatedBy": actor}
        for field in ("label", "kind", "baseUrl", "model", "apiVersion", "preset", "enabled"):
            if field in data:
                updates[field] = data[field]
        if "apiKey" in data:
            new_key = str(data.get("apiKey") or "").strip()
            updates["apiKey"] = encrypt_secret(new_key)
            updates["hasKey"] = bool(new_key)
            updates["keyFingerprint"] = _mask_api_key(new_key)
            updates["keyUpdatedAt"] = now_iso if new_key else None

        db.ai_provider_models.update_one({"id": model_id}, {"$set": updates})
        audit_admin(db, "ai_config.model_updated", "ai_provider_model", model_id, {"fields": sorted(k for k in updates if k not in ("updatedAt", "updatedBy"))})
        updated = db.ai_provider_models.find_one({"id": model_id}) or {}
        return jsonify({"success": True, "model": _public_ai_model(updated)}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/models/<model_id>/test", methods=["POST"])
@require_super_admin
def super_admin_ai_test_model(model_id):
    try:
        db = get_mongo_db()
        now_iso = datetime.now(timezone.utc).isoformat()
        stored = db.ai_provider_models.find_one({"id": model_id}) if db is not None else None
        if stored:
            kind = stored.get("kind", "google")
            base_url = stored.get("baseUrl", "")
            model = stored.get("model", "")
            api_key = decrypt_secret(stored.get("apiKey") or stored.get("api_key") or "")
            api_version = stored.get("apiVersion")
        else:
            env_map = {
                "env-gemini": ("google", "https://generativelanguage.googleapis.com", os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"), os.environ.get("GEMINI_API_KEY", ""), "v1beta"),
                "env-openai": ("openai", "https://api.openai.com/v1", os.environ.get("OPENAI_MODEL", "gpt-4o-mini"), os.environ.get("OPENAI_API_KEY", ""), None),
                "env-openrouter": ("custom", "https://openrouter.ai/api/v1", os.environ.get("OPENROUTER_MODEL", "openai/gpt-4o-mini"), os.environ.get("OPENROUTER_API_KEY", ""), None),
            }
            if model_id not in env_map:
                return jsonify({"success": False, "error": "Model entry not found"}), 404
            kind, base_url, model, api_key, api_version = env_map[model_id]

        probe = _probe_ai_provider(kind, base_url, api_key, api_version)
        result = {"ok": probe["ok"], "at": now_iso, "latencyMs": probe["latencyMs"], "model": model, "error": probe["error"]}
        if stored and db is not None:
            db.ai_provider_models.update_one({"id": model_id}, {"$set": {"lastTest": result}})
        return jsonify({"success": True, "result": result}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/reorder", methods=["POST"])
@require_super_admin
@require_support_reason
def super_admin_ai_reorder():
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        order = (request.get_json() or {}).get("order") or []
        for idx, mid in enumerate(order, start=1):
            db.ai_provider_models.update_one({"id": mid}, {"$set": {"priority": idx}})
        audit_admin(db, "ai_config.reordered", "ai_provider_models", None, {"order": order})
        return jsonify({"success": True}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/reset", methods=["POST"])
@require_super_admin
@require_support_reason
@require_approval("ai_config.reset")
def super_admin_ai_reset():
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        deleted = db.ai_provider_models.delete_many({}).deleted_count
        audit_admin(db, "ai_config.reset", "ai_provider_models", None, {"deletedCount": deleted})
        return jsonify({"success": True}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/test", methods=["POST"])
@require_super_admin
def super_admin_ai_test():
    try:
        data = request.get_json() or {}
        kind = str(data.get("kind", "google")).strip().lower()
        model = str(data.get("model", "")).strip()
        base_url = str(data.get("baseUrl", "")).strip()
        api_key = str(data.get("apiKey") or "").strip()
        if not api_key:
            key_env = {"google": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY"}.get(kind, "OPENROUTER_API_KEY")
            api_key = (os.environ.get(key_env) or "").strip()

        probe = _probe_ai_provider(kind, base_url, api_key, data.get("apiVersion"))
        return jsonify({
            "success": True,
            "ok": probe["ok"],
            "latencyMs": probe["latencyMs"],
            "kind": kind,
            "model": model,
            "error": probe["error"],
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/entitlement-policy", methods=["GET", "POST", "PUT", "PATCH"])
@super_admin_bp.route("/api/super-admin/organization-entitlements", methods=["GET"])
@require_super_admin
def super_admin_entitlements():
    try:
        db = get_mongo_db()
        if request.method in ["POST", "PUT", "PATCH"]:
            data = request.get_json(silent=True, force=True) or {}
            update_data = {}
            if "is_free_quotas_enabled" in data:
                update_data["is_free_quotas_enabled"] = bool(data["is_free_quotas_enabled"])
            if "default_free_demo_count" in data:
                update_data["default_free_demo_count"] = max(0, int(data["default_free_demo_count"]))
            if "max_demo_duration_seconds" in data:
                update_data["max_demo_duration_seconds"] = max(60, int(data["max_demo_duration_seconds"]))
            if "promo_bonus_allowance" in data:
                update_data["promo_bonus_allowance"] = max(0, int(data["promo_bonus_allowance"]))
            if "eligible_role" in data:
                update_data["eligible_role"] = data["eligible_role"]
            # One-time signup welcome credits (free plan) â€” admin configurable
            if "signup_free_enabled" in data:
                update_data["signup_free_enabled"] = bool(data["signup_free_enabled"])
            if "signup_free_credits" in data:
                try:
                    update_data["signup_free_credits"] = max(0.0, float(data["signup_free_credits"]))
                except (TypeError, ValueError):
                    return jsonify({"success": False, "error": "signup_free_credits must be a number"}), 400
            if "signup_free_max_grants" in data:
                try:
                    update_data["signup_free_max_grants"] = max(1, int(data["signup_free_max_grants"]))
                except (TypeError, ValueError):
                    return jsonify({"success": False, "error": "signup_free_max_grants must be an integer"}), 400
            if "signup_free_target_role" in data:
                target = str(data["signup_free_target_role"]).strip().lower()
                if target not in ("all", "candidate", "recruiter"):
                    return jsonify({"success": False, "error": "signup_free_target_role must be one of: all, candidate, recruiter"}), 400
                update_data["signup_free_target_role"] = target

            update_data["updated_at"] = datetime.now(timezone.utc).isoformat()

            if db is not None:
                db.platform_settings.update_one(
                    {"key": "entitlement_policy"},
                    {"$set": update_data, "$inc": {"version": 1}},
                    upsert=True
                )
                audit_admin(db, "entitlement_policy.updated", "platform_setting", "entitlement_policy", {"updates": {k: v for k, v in update_data.items() if k != "updated_at"}})
                doc = db.platform_settings.find_one({"key": "entitlement_policy"}) or update_data
            else:
                doc = update_data

            policy_resp = {
                "is_free_quotas_enabled": bool(doc.get("is_free_quotas_enabled", True)),
                "default_free_demo_count": int(doc.get("default_free_demo_count", 2)),
                "max_demo_duration_seconds": int(doc.get("max_demo_duration_seconds", 600)),
                "eligible_role": doc.get("eligible_role"),
                "eligible_interview_types": doc.get("eligible_interview_types", ["practice", "technical"]),
                "reset_policy": doc.get("reset_policy", "lifetime"),
                "promo_bonus_allowance": int(doc.get("promo_bonus_allowance", 0)),
                "signup_free_enabled": bool(doc.get("signup_free_enabled", True)),
                "signup_free_credits": float(doc.get("signup_free_credits", 10.0) or 10.0),
                "signup_free_max_grants": int(doc.get("signup_free_max_grants", 1) or 1),
                "signup_free_target_role": str(doc.get("signup_free_target_role", "all") or "all").lower(),
                "version": int(doc.get("version", 1))
            }
            return jsonify({
                "success": True,
                "message": "Platform quota policy updated successfully.",
                "policy": policy_resp
            }), 200

        # GET request
        doc = db.platform_settings.find_one({"key": "entitlement_policy"}) if db is not None else None
        if not doc:
            doc = {
                "key": "entitlement_policy",
                "is_free_quotas_enabled": True,
                "default_free_demo_count": 2,
                "max_demo_duration_seconds": 600,
                "eligible_role": None,
                "eligible_interview_types": ["practice", "technical"],
                "reset_policy": "lifetime",
                "promo_bonus_allowance": 0,
                "signup_free_enabled": True,
                "signup_free_credits": 10.0,
                "signup_free_max_grants": 1,
                "signup_free_target_role": "all",
                "version": 1,
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            if db is not None:
                db.platform_settings.insert_one(doc)

        # Self-heal: legacy docs predate the signup-free fields â€” backfill defaults on read
        if doc and doc.get("signup_free_credits") is None:
            try:
                db.platform_settings.update_one(
                    {"key": "entitlement_policy"},
                    {"$set": {
                        "signup_free_enabled": True,
                        "signup_free_credits": 10.0,
                        "signup_free_max_grants": 1,
                        "signup_free_target_role": "all",
                    }},
                    upsert=True,
                )
                doc = db.platform_settings.find_one({"key": "entitlement_policy"}) or doc
            except Exception:
                pass

        policy_resp = {
            "is_free_quotas_enabled": bool(doc.get("is_free_quotas_enabled", True)),
            "default_free_demo_count": int(doc.get("default_free_demo_count", 2)),
            "max_demo_duration_seconds": int(doc.get("max_demo_duration_seconds", 600)),
            "eligible_role": doc.get("eligible_role"),
            "eligible_interview_types": doc.get("eligible_interview_types", ["practice", "technical"]),
            "reset_policy": doc.get("reset_policy", "lifetime"),
            "promo_bonus_allowance": int(doc.get("promo_bonus_allowance", 0)),
            "signup_free_enabled": bool(doc.get("signup_free_enabled") if doc.get("signup_free_enabled") is not None else True),
            "signup_free_credits": float(doc.get("signup_free_credits") if doc.get("signup_free_credits") is not None else 10.0),
            "signup_free_max_grants": int(doc.get("signup_free_max_grants") if doc.get("signup_free_max_grants") is not None else 1),
            "signup_free_target_role": str(doc.get("signup_free_target_role") or "all").lower(),
            "version": int(doc.get("version", 1))
        }

        org_docs = list(db.organizations.find({})) if db is not None else []
        org_entitlements = []
        for o in org_docs:
            o_id = str(o.get("id") or o.get("_id"))
            # Single source of truth: the org free-quota endpoint writes
            # organizations.free_quota_override. Legacy rows may still live in
            # organization_quota_overrides, so fall back to that collection.
            override = o.get("free_quota_override") or (db.organization_quota_overrides.find_one({"org_id": o_id}) if db is not None else None) or {}
            org_entitlements.append({
                "org_id": o_id,
                "org_name": o.get("name", "Org"),
                "is_free_quotas_enabled": bool(override.get("is_free_quotas_enabled", True)),
                "free_demo_count_override": override.get("free_demo_count_override"),
                "max_demo_duration_seconds_override": override.get("max_demo_duration_seconds_override"),
                "eligible_role_override": override.get("eligible_role_override"),
                "eligible_interview_types_override": override.get("eligible_interview_types_override"),
                "promo_bonus_allowance": int(override.get("promo_bonus_allowance", 0))
            })

        return jsonify({
            "success": True,
            "policy": policy_resp,
            "orgs": org_entitlements
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500

