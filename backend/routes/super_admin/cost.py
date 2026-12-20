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
from core.constants import USD_TO_INR
from core.db import get_mongo_db, check_mongo_connection, check_qdrant_connection
from core.audit_chain import chain_append
from core.security import _authenticate_request, resolve_user, require_auth, require_super_admin
from core.catalog import (
    _catalog_rows, _catalog_collection, _normalize_catalog_payload,
    _catalog_string_list, _catalog_id, _ensure_catalog_seeded,
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION, DRILL_CATALOG,
)
from routes.super_admin.blueprint import super_admin_bp


# =====================================================================
# PROVIDER SPEND & UNIT ECONOMICS (LLM cost accounting)
# =====================================================================


def _percentile(sorted_vals: list[float], pct: float):
    """Linear-interpolation percentile; deterministic, no numpy. Returns None on empty."""
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * float(pct)
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    if f == c:
        return sorted_vals[f]
    d = k - f
    return sorted_vals[f] * (1 - d) + sorted_vals[c] * d


def _latency_block(items):
    """p50/p95/avg of shadow-event provider attempt durations (ms)."""
    durs = []
    for e in items:
        v = e.get("duration_ms")
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f >= 0:
            durs.append(f)
    durs.sort()
    if not durs:
        return {"samples": 0, "p50": None, "p95": None, "avg": None, "min": None, "max": None}
    avg = sum(durs) / len(durs)
    return {
        "samples": len(durs),
        "p50": round(_percentile(durs, 0.50), 1),
        "p95": round(_percentile(durs, 0.95), 1),
        "avg": round(avg, 1),
        "min": round(durs[0], 1),
        "max": round(durs[-1], 1),
    }

@super_admin_bp.route("/api/super-admin/cost-overview", methods=["GET"])
@require_super_admin
def super_admin_cost_overview():
    """Honest, metered view of provider spend from platform_shadow_usage_events."""
    try:
        import calendar
        db = get_mongo_db()
        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

        events = []
        if db is not None:
            events = list(
                db.platform_shadow_usage_events.find(
                    {},
                    {
                        "_id": 0,
                        "created_at": 1,
                        "provider_cost_amount": 1,
                        "provider_cost_inr": 1,
                        "measured_usage.input_tokens": 1,
                        "measured_usage.output_tokens": 1,
                        "cost_status": 1,
                        "status": 1,
                        "service_category": 1,
                        "provider": 1,
                        "model": 1,
                        "operation": 1,
                        "duration_ms": 1,
                    },
                ).limit(20000)
            )

        def _ts(e):
            v = e.get("created_at")
            if isinstance(v, str):
                try:
                    ts = datetime.fromisoformat(v.replace("Z", "+00:00"))
                except ValueError:
                    return None
            elif isinstance(v, datetime):
                ts = v
            else:
                return None
            # Legacy events may carry naive datetimes â€” normalize to tz-aware UTC
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            return ts

        month_events = [e for e in events if (lambda ts: ts is not None and ts >= month_start)(_ts(e))]
        today_events = [e for e in events if (lambda ts: ts is not None and ts >= today_start)(_ts(e))]
        attempts_total = len(events)

        def _num(v):
            try:
                f = float(v) if v is not None else 0.0
                return f if f == f else 0.0
            except (TypeError, ValueError):
                return 0.0

        def summarize(items):
            usd = sum(_num(e.get("provider_cost_amount")) for e in items)
            inr = sum(_num(e.get("provider_cost_inr")) for e in items)
            tokens_in = sum(int(_num((e.get("measured_usage") or {}).get("input_tokens"))) for e in items)
            tokens_out = sum(int(_num((e.get("measured_usage") or {}).get("output_tokens"))) for e in items)
            attempts = len(items)

            status_counts = {}
            for e in items:
                key = str(e.get("cost_status") or "unknown")
                status_counts[key] = status_counts.get(key, 0) + 1

            ok = sum(1 for e in items if str(e.get("status")) == "success")

            by_service = {}
            for e in items:
                s = str(e.get("service_category") or "unknown")
                svc = by_service.setdefault(s, {"attempts": 0, "usd": 0.0, "inr": 0.0, "tokens_in": 0, "tokens_out": 0})
                svc["attempts"] += 1
                svc["usd"] += _num(e.get("provider_cost_amount"))
                svc["inr"] += _num(e.get("provider_cost_inr"))
                u = e.get("measured_usage") or {}
                svc["tokens_in"] += int(_num(u.get("input_tokens")))
                svc["tokens_out"] += int(_num(u.get("output_tokens")))

            by_model = {}
            for e in items:
                key = f"{str(e.get('provider') or 'unknown')}/{str(e.get('model') or 'unknown')}"
                m = by_model.setdefault(key, {
                    "provider": str(e.get("provider") or "unknown"),
                    "model": str(e.get("model") or "unknown"),
                    "attempts": 0,
                    "usd": 0.0,
                    "inr": 0.0,
                    "tokens_in": 0,
                    "tokens_out": 0,
                })
                m["attempts"] += 1
                m["usd"] += _num(e.get("provider_cost_amount"))
                m["inr"] += _num(e.get("provider_cost_inr"))
                u = e.get("measured_usage") or {}
                m["tokens_in"] += int(_num(u.get("input_tokens")))
                m["tokens_out"] += int(_num(u.get("output_tokens")))

            by_operation = {}
            for e in items:
                op = str(e.get("operation") or "llm_chat")
                o = by_operation.setdefault(op, {"attempts": 0, "usd": 0.0, "inr": 0.0})
                o["attempts"] += 1
                o["usd"] += _num(e.get("provider_cost_amount"))
                o["inr"] += _num(e.get("provider_cost_inr"))

            for svc in by_service.values():
                svc["usd"] = round(svc["usd"], 6)
                svc["inr"] = round(svc["inr"], 6)
            for m in by_model.values():
                m["usd"] = round(m["usd"], 6)
                m["inr"] = round(m["inr"], 6)
            for o in by_operation.values():
                o["usd"] = round(o["usd"], 6)
                o["inr"] = round(o["inr"], 6)

            return {
                "attempts": attempts,
                "successful": ok,
                "failed": attempts - ok,
                "usd": round(usd, 6),
                "inr": round(inr, 6),
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "status_counts": status_counts,
                "by_service": by_service,
                "by_model": list(by_model.values()),
                "by_operation": by_operation,
            }

        month_summary = summarize(month_events)
        today_summary = summarize(today_events)
        latency_all = _latency_block(events)
        latency_month = _latency_block(month_events)
        latency_today = _latency_block(today_events)

        daily = {}
        for e in events:
            ts = _ts(e)
            if not ts:
                continue
            day = ts.date().isoformat()
            daily[day] = daily.get(day, 0.0) + _num(e.get("provider_cost_inr"))
        series = [{"date": d, "count": round(v, 2)} for d, v in sorted(daily.items())][-14:]

        completed_month = 0
        completed_total = 0
        if db is not None:
            try:
                completed_month = db.interview_sessions.count_documents({
                    "status": {"$in": ["completed", "evaluated"]},
                    "created_at": {"$gte": month_start},
                })
                completed_total = db.interview_sessions.count_documents({
                    "status": {"$in": ["completed", "evaluated"]},
                })
            except Exception:
                pass
        completed_month = completed_month or 0
        completed_total = completed_total or 0

        cost_per_completed = (month_summary["inr"] / completed_month) if completed_month else None

        day_of_month = now.day
        days_in_month = calendar.monthrange(now.year, now.month)[1]
        elapsed = max(day_of_month, 1)
        run_rate_inr = (month_summary["inr"] / elapsed) * days_in_month if month_summary["inr"] > 0 else 0.0

        pricing = []
        if db is not None:
            for p in db.platform_llm_pricing.find({"active": True}, {"_id": 0}).sort("id", 1):
                pricing.append({
                    "id": p.get("id"),
                    "call_type": p.get("call_type"),
                    "provider_kind": p.get("provider_kind"),
                    "match_type": p.get("match_type"),
                    "model_pattern": p.get("model_pattern"),
                    "rates": p.get("rates", {}),
                    "seed_source": p.get("seed_source"),
                    "version": int(p.get("version") or 1),
                })

        return jsonify({
            "success": True,
            "currency": "INR",
            "fx_rate_usd_to_inr": USD_TO_INR,
            "generated_at": now.isoformat(),
            "attempts_total": attempts_total,
            "today": today_summary,
            "month": month_summary,
            "completed_interviews_month": completed_month,
            "completed_interviews_total": completed_total,
            "cost_per_completed_interview_inr": round(cost_per_completed, 4) if cost_per_completed is not None else None,
            "run_rate_month_inr": round(run_rate_inr, 2),
            "latency_ms": {
                "all_time": latency_all,
                "month": latency_month,
                "today": latency_today,
            },
            "series": series,
            "pricing": pricing,
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@super_admin_bp.route("/api/super-admin/pricing/<pricing_id>", methods=["PATCH", "PUT"])
@require_super_admin
def super_admin_update_pricing(pricing_id):
    """Adjust a rate-card entry (admin pricing governance)."""
    try:
        user = getattr(g, "user", None) or {}
        actor_email = str(user.get("email") or "").strip().lower() or "super_admin"
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        doc = db.platform_llm_pricing.find_one({"id": pricing_id})
        if not doc:
            return jsonify({"success": False, "error": "Pricing entry not found."}), 404

        data = request.get_json(silent=True) or {}
        rates = dict(doc.get("rates") or {})
        changed = {}
        for key in ("input_per_1m_tokens", "output_per_1m_tokens", "cached_input_per_1m_tokens"):
            if key in data:
                try:
                    val = float(data[key])
                    if val < 0:
                        return jsonify({"success": False, "error": f"{key} cannot be negative"}), 400
                    rates[key] = val
                    changed[key] = val
                except (TypeError, ValueError):
                    return jsonify({"success": False, "error": f"{key} must be a number"}), 400

        if not changed:
            return jsonify({"success": False, "error": "No rate fields supplied."}), 400

        if data.get("active") is not None:
            active = bool(data.get("active"))
        else:
            active = bool(doc.get("active", True))

        now = datetime.now(timezone.utc).isoformat()
        db.platform_llm_pricing.update_one(
            {"id": pricing_id},
            {"$set": {
                "rates": rates,
                "active": active,
                "version": int(doc.get("version") or 1) + 1,
                "updated_at": now,
                "updated_by": actor_email,
            }},
        )
        try:
            from core.shadow_metering import invalidate_pricing_cache
            invalidate_pricing_cache()
        except Exception:
            pass
        try:
            chain_append(db.audit_logs, {
                "id": str(uuid.uuid4()),
                "actor_id": str(user.get("id") or user.get("_id") or actor_email),
                "actor_email": actor_email,
                "actor_name": str(user.get("full_name") or "Super Administrator"),
                "action": f"pricing.update.{pricing_id}",
                "entity_type": "llm_pricing",
                "entity_id": pricing_id,
                "detail": {"changed": changed, "active": active},
                "created_at": now,
            })
        except Exception:
            pass
        return jsonify({"success": True, "id": pricing_id, "rates": rates, "active": active, "version": int(doc.get("version") or 1) + 1}), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500
