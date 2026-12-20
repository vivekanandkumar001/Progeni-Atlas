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
from core.admin_utils import audit_admin, match_id
from core.approvals import require_approval
from core.wallet import demo_session_filter, get_demo_quota
from core.security import _authenticate_request, resolve_user, require_auth, require_super_admin
from core.catalog import (
    _catalog_rows, _catalog_collection, _normalize_catalog_payload,
    _catalog_string_list, _catalog_id, _ensure_catalog_seeded,
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION, DRILL_CATALOG,
)
from routes.super_admin.blueprint import super_admin_bp

# ------------------------------------------------------------------------------
# SUPER ADMIN ENTERPRISE BILLING & LEDGER ENDPOINTS
# ------------------------------------------------------------------------------

@super_admin_bp.route("/api/super-admin/billing/overview", methods=["GET"])
@require_super_admin
def super_admin_billing_overview():
    try:
        db = get_mongo_db()
        total_paid = 0.0
        total_promo = 0.0
        total_consumed = 0.0
        available_bal = 0.0
        outstanding_due = 0.0
        active_accounts = 0
        low_balance_accounts = 0
        paid_accounts = 0
        measured_provider_cost = 0.0
        shadow_count = 0
        services: dict = {}

        if db is not None:
            acc_agg = list(db.billing_accounts.aggregate([
                {"$group": {
                    "_id": None,
                    "total_paid": {"$sum": {"$ifNull": ["$paidCreditsUsd", 0]}},
                    "total_promo": {"$sum": {"$ifNull": ["$promotionalCreditsUsd", 0]}},
                    "total_consumed": {"$sum": {"$ifNull": ["$consumedCreditsUsd", 0]}},
                    "available_bal": {"$sum": {"$ifNull": ["$availableBalanceUsd", 0]}},
                    "outstanding_due": {"$sum": {"$ifNull": ["$outstandingDueUsd", 0]}},
                    "count": {"$sum": 1},
                    "low_balance": {"$sum": {"$cond": [{"$eq": ["$isLowBalance", True]}, 1, 0]}},
                    "paid_accounts": {"$sum": {"$cond": [{"$gt": [{"$ifNull": ["$paidCreditsUsd", 0]}, 0]}, 1, 0]}},
                }}
            ]))
            if acc_agg:
                row = acc_agg[0]
                total_paid = float(row.get("total_paid") or 0)
                total_promo = float(row.get("total_promo") or 0)
                total_consumed = float(row.get("total_consumed") or 0)
                available_bal = float(row.get("available_bal") or 0)
                outstanding_due = float(row.get("outstanding_due") or 0)
                active_accounts = int(row.get("count") or 0)
                low_balance_accounts = int(row.get("low_balance") or 0)
                paid_accounts = int(row.get("paid_accounts") or 0)

            for srow in db.platform_shadow_usage_events.aggregate([
                {"$group": {
                    "_id": {"$ifNull": ["$service_category", "other"]},
                    "count": {"$sum": 1},
                    "cost_usd": {"$sum": {"$ifNull": ["$provider_cost_amount", {"$ifNull": ["$cost_usd", 0]}]}},
                }}
            ]):
                cat = str(srow.get("_id") or "other")
                cnt = int(srow.get("count") or 0)
                c_usd = float(srow.get("cost_usd") or 0)
                shadow_count += cnt
                measured_provider_cost += c_usd
                services[cat] = {
                    "serviceType": cat,
                    "count": cnt,
                    "customerChargeNanoUsd": 0,
                    "customerChargeUsd": 0.0,
                    "providerCostNanoUsd": int(c_usd * 1_000_000_000),
                    "providerCostUsd": round(c_usd, 4),
                    "providerCostStatus": "reconciled",
                    "marginNanoUsd": None,
                    "marginUsd": None,
                }

        gross_margin_usd = total_consumed - measured_provider_cost if shadow_count else 0.0
        gross_margin_pct = (
            round((gross_margin_usd / total_consumed) * 100.0, 1)
            if total_consumed > 0 and shadow_count
            else None
        )

        overview = {
            "totalPaidRevenueUsd": round(total_paid, 2),
            "totalPromotionalCreditsUsd": round(total_promo, 2),
            "totalCustomerConsumptionUsd": round(total_consumed, 2),
            "totalProviderCostUsd": round(measured_provider_cost, 2),
            "totalProviderCostStatus": "reconciled" if shadow_count else "no_usage",
            "grossMarginUsd": round(gross_margin_usd, 2) if shadow_count else None,
            "grossMarginPercent": gross_margin_pct,
            "totalAvailableBalanceUsd": round(available_bal, 2),
            "totalOutstandingDueUsd": round(outstanding_due, 2),
            "activeAccountsCount": active_accounts,
            "lowBalanceAccountsCount": low_balance_accounts,
        }

        policy_doc = db.platform_settings.find_one({"key": "entitlement_policy"}) if db is not None else None
        demo_allowance = int((policy_doc or {}).get("default_free_demo_count", 2))
        demo_max_mins = max(1, round(int((policy_doc or {}).get("max_demo_duration_seconds", 600)) / 60))

        demo_sessions = (
            list(db.interview_sessions.find(
                demo_session_filter(),
                {"status": 1, "duration_seconds": 1, "durationSeconds": 1},
            ))
            if db is not None
            else []
        )
        demos_completed = sum(1 for s in demo_sessions if str(s.get("status", "")).lower() in ("completed", "evaluated"))
        demos_abandoned = sum(1 for s in demo_sessions if str(s.get("status", "")).lower() in ("abandoned", "cancelled", "terminated"))
        demo_durations = [float(s.get("duration_seconds") or s.get("durationSeconds") or 0) for s in demo_sessions if (s.get("duration_seconds") or s.get("durationSeconds"))]
        avg_demo_sec = round(sum(demo_durations) / len(demo_durations)) if demo_durations else 0
        trial_accounts = active_accounts

        demo_analytics = {
            "totalRegisteredTrials": trial_accounts,
            "totalDemosStarted": len(demo_sessions),
            "totalDemosCompleted": demos_completed,
            "abandonedDemos": demos_abandoned,
            "conversionCount": paid_accounts,
            "conversionRatePercent": round((paid_accounts / trial_accounts) * 100.0, 1) if trial_accounts > 0 else 0.0,
            "totalTrialCostNanoUsd": 0,
            "totalTrialCostUsd": 0.0,
            "avgDemoDurationSeconds": avg_demo_sec,
            "avgDemoDurationMinutes": round(avg_demo_sec / 60.0, 1) if avg_demo_sec else 0.0,
            "demoAllowancePerAccount": demo_allowance,
            "demoMaxDurationMinutes": demo_max_mins,
        }

        cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
        ledger_docs = (
            list(db.billing_ledger.find({"createdAt": {"$gte": cutoff_iso}}).sort("createdAt", 1))
            if db is not None
            else []
        )
        daily_map = {}
        for tx in ledger_docs:
            day = str(tx.get("createdAt") or "")[:10]
            if not day:
                continue
            row = daily_map.setdefault(day, {"date": day, "rechargesUsd": 0.0, "debitsUsd": 0.0, "txCount": 0})
            amt = float(tx.get("amountUsd") or 0.0)
            etype = str(tx.get("entryType") or "")
            if etype in ("recharge", "promo_grant", "opening_balance") or amt > 0:
                row["rechargesUsd"] = round(row["rechargesUsd"] + abs(amt), 2)
            else:
                row["debitsUsd"] = round(row["debitsUsd"] + abs(amt), 2)
            row["txCount"] += 1
        trend = [daily_map[d] for d in sorted(daily_map.keys())]

        return jsonify({
            "success": True,
            "overview": overview,
            "services": services,
            "demoAnalytics": demo_analytics,
            "trend": trend,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


def _normalize_billing_account(acc: dict) -> dict:
    if not acc:
        return {}

    avail_usd = float(
        acc.get("availableBalanceUsd")
        if acc.get("availableBalanceUsd") is not None
        else (float(acc.get("available_balance_nanousd", 0)) / 1_000_000_000.0)
    )
    paid_usd = float(
        acc.get("paidCreditsUsd")
        if acc.get("paidCreditsUsd") is not None
        else (float(acc.get("paid_credits_nanousd", 0)) / 1_000_000_000.0)
    )
    promo_usd = float(
        acc.get("promotionalCreditsUsd")
        if acc.get("promotionalCreditsUsd") is not None
        else (float(acc.get("promotional_credits_nanousd", 0)) / 1_000_000_000.0)
    )
    consumed_usd = float(
        acc.get("consumedCreditsUsd")
        if acc.get("consumedCreditsUsd") is not None
        else (float(acc.get("consumed_credits_nanousd", 0)) / 1_000_000_000.0)
    )

    org_id = acc.get("orgId") or acc.get("org_id")
    user_id = acc.get("userId") or acc.get("user_id")
    account_name = acc.get("accountName") or acc.get("account_name") or "Operating Account"
    account_type = acc.get("accountType") or acc.get("account_type") or ("user" if user_id else "enterprise")
    currency = acc.get("currency") or "INR"
    status = acc.get("status") or "active"
    tier = acc.get("tier") or ("candidate" if user_id else "starter")

    res = dict(acc)
    res.pop("_id", None)
    res.update({
        "id": str(acc.get("id") or acc.get("_id")),
        "orgId": str(org_id) if org_id else None,
        "org_id": str(org_id) if org_id else None,
        "userId": str(user_id) if user_id else None,
        "user_id": str(user_id) if user_id else None,
        "accountName": account_name,
        "account_name": account_name,
        "accountType": account_type,
        "account_type": account_type,
        "currency": currency,
        "availableBalanceUsd": round(avail_usd, 2),
        "availableBalanceFormatted": acc.get("availableBalanceFormatted") or f"â‚¹{avail_usd:,.2f}",
        "paidCreditsUsd": round(paid_usd, 2),
        "promotionalCreditsUsd": round(promo_usd, 2),
        "consumedCreditsUsd": round(consumed_usd, 2),
        "status": status,
        "tier": tier,
    })
    return res


def _get_or_create_user_billing_account(db, user_id: str) -> dict:
    if db is None or not user_id:
        return None

    clean_uid = str(user_id).strip()
    # 1. Check existing billing account
    acc = db.billing_accounts.find_one({"$or": [{"userId": clean_uid}, {"user_id": clean_uid}, {"id": f"acc-usr-{clean_uid[:12]}"}]})

    # 2. Check user record
    user = db.users.find_one({"$or": [{"_id": clean_uid}, {"id": clean_uid}]})
    if not user:
        try:
            user = db.users.find_one({"_id": ObjectId(clean_uid)})
        except Exception:
            pass

    user_name = (user.get("full_name") or user.get("name") or user.get("email") or "User") if user else "User"
    role_name = (user.get("role") or "candidate").lower() if user else "candidate"
    org_id = user.get("org_id") or user.get("orgId") if user else None
    now_iso = datetime.now(timezone.utc).isoformat()

    # 3. Check or create wallet (wallets start at 0 â€” free credits come ONLY from
    #    the admin-configured one-time signup welcome grant)
    wallet = db.wallets.find_one({"$or": [{"userId": clean_uid}, {"userId": user_id}]})
    if not wallet:
        init_credits = 0.0
        wallet = {
            "id": f"wallet-{clean_uid[:8]}",
            "accountName": f"{user_name}'s Primary Wallet",
            "accountType": role_name.upper(),
            "orgId": org_id,
            "userId": clean_uid,
            "currency": "INR",
            "ratePerMinuteCredits": 0.5,
            "baseFeeCredits": 0.0,
            "availableCredits": init_credits,
            "paidCredits": 0.0,
            "promotionalCredits": init_credits,
            "consumedCredits": 0.0,
            "reservedCredits": 0.0,
            "lowBalanceThresholdCredits": 5.0,
            "isLowBalance": init_credits <= 0,
            "chargingEnabled": True,
            "demoQuota": get_demo_quota(user, db),
            "created_at": now_iso,
            "updated_at": now_iso
        }
        db.wallets.insert_one(wallet)

    current_bal = float(wallet.get("availableCredits", 0.0))
    paid_cr = float(wallet.get("paidCredits", 0.0))
    promo_cr = float(wallet.get("promotionalCredits", 0.0))
    consumed_cr = float(wallet.get("consumedCredits", 0.0))

    if not acc:
        acc_id = f"acc-usr-{clean_uid[:12]}"
        acc = {
            "id": acc_id,
            "orgId": str(org_id) if org_id else None,
            "org_id": str(org_id) if org_id else None,
            "userId": clean_uid,
            "user_id": clean_uid,
            "accountName": f"{user_name} ({role_name.capitalize()})",
            "account_name": f"{user_name} ({role_name.capitalize()})",
            "accountType": "user",
            "account_type": "user",
            "currency": "INR",
            "openingBalanceNanoUsd": 0,
            "paidCreditsNanoUsd": int(paid_cr * 1_000_000_000),
            "paidCreditsUsd": paid_cr,
            "promotionalCreditsNanoUsd": int(promo_cr * 1_000_000_000),
            "promotionalCreditsUsd": promo_cr,
            "consumedCreditsNanoUsd": int(consumed_cr * 1_000_000_000),
            "consumedCreditsUsd": consumed_cr,
            "providerCostNanoUsd": 0,
            "providerCostUsd": 0.0,
            "grossMarginNanoUsd": 0,
            "grossMarginUsd": 0.0,
            "reservedCreditsNanoUsd": 0,
            "refundedCreditsNanoUsd": 0,
            "adjustmentsNanoUsd": 0,
            "availableBalanceNanoUsd": int(current_bal * 1_000_000_000),
            "availableBalanceUsd": current_bal,
            "availableBalanceFormatted": f"â‚¹{current_bal:,.2f}",
            "outstandingDueNanoUsd": 0,
            "outstandingDueUsd": 0.0,
            "creditLimitNanoUsd": 0,
            "lowBalanceThresholdNanoUsd": 5_000_000_000,
            "isLowBalance": current_bal <= 0,
            "autoRecharge": {"enabled": False},
            "status": "active",
            "tier": role_name,
            "billingEmail": user.get("email") if user else None,
            "createdAt": now_iso,
            "updatedAt": now_iso,
            "created_at": now_iso,
            "updated_at": now_iso
        }
        db.billing_accounts.insert_one(acc)
    else:
        # Keep balance and user linking in sync with wallet
        update_set = {
            "userId": clean_uid,
            "user_id": clean_uid,
            "availableBalanceUsd": current_bal,
            "availableBalanceFormatted": f"â‚¹{current_bal:,.2f}",
            "paidCreditsUsd": paid_cr,
            "promotionalCreditsUsd": promo_cr,
            "consumedCreditsUsd": consumed_cr,
            "tier": role_name,
            "updatedAt": now_iso,
            "updated_at": now_iso
        }
        if not acc.get("accountName"):
            update_set["accountName"] = f"{user_name} ({role_name.capitalize()})"
        db.billing_accounts.update_one({"_id": acc["_id"]}, {"$set": update_set})
        acc.update(update_set)

    return _normalize_billing_account(acc)


@super_admin_bp.route("/api/super-admin/billing/accounts", methods=["GET"])
@require_super_admin
def super_admin_billing_accounts():
    try:
        db = get_mongo_db()
        user_id = request.args.get("user_id") or request.args.get("userId")

        if user_id:
            user_acc = _get_or_create_user_billing_account(db, user_id)
            if user_acc:
                return jsonify({
                    "success": True,
                    "accounts": [user_acc],
                    "account": user_acc
                }), 200

        accounts = list(db.billing_accounts.find({})) if db is not None else []
        clean_accounts = [_normalize_billing_account(a) for a in accounts]

        return jsonify({
            "success": True,
            "accounts": clean_accounts
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/accounts/user/<user_id>", methods=["GET"])
@require_super_admin
def super_admin_billing_user_account(user_id):
    try:
        db = get_mongo_db()
        acc = _get_or_create_user_billing_account(db, user_id)
        if not acc:
            return jsonify({"success": False, "error": f"User {user_id} not found"}), 404
        return jsonify({"success": True, "account": acc, "accounts": [acc]}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/accounts/<account_id>/recharge", methods=["POST"])
@require_super_admin
def super_admin_billing_recharge(account_id):
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        amount = float(data.get("amount", 0))
        ref = data.get("paymentReference", f"TX-{uuid.uuid4().hex[:6].upper()}")
        notes = data.get("notes", "Super Admin manual recharge")

        if amount <= 0:
            return jsonify({"success": False, "error": "Recharge amount must be positive"}), 400

        acc = _resolve_billing_account(db, account_id)
        if not acc:
            return jsonify({"success": False, "error": "Billing account not found"}), 404

        user_id = str(acc.get("userId") or acc.get("user_id") or "") if acc else ""
        org_id = str(acc.get("orgId") or acc.get("org_id") or "") if acc else ""
        now_iso = datetime.now(timezone.utc).isoformat()

        curr_bal = float(acc.get("availableBalanceUsd") if acc and acc.get("availableBalanceUsd") is not None else (float(acc.get("available_balance_nanousd", 0)) / 1_000_000_000.0) if acc else 0.0)
        new_bal = max(0.0, curr_bal + amount)
        amount_nano = int(amount * 1_000_000_000)
        new_bal_nano = int(new_bal * 1_000_000_000)

        tx = {
            "id": f"tx-{uuid.uuid4().hex[:8]}",
            "txRef": ref,
            "accountId": account_id,
            "orgId": org_id or None,
            "userId": user_id or None,
            "sessionId": None,
            "entryType": "recharge_paid",
            "amountNanoUsd": amount_nano,
            "amountUsd": amount,
            "amountFormatted": f"â‚¹{amount:,.2f}",
            "balanceAfterNanoUsd": new_bal_nano,
            "balanceAfterUsd": new_bal,
            "providerCostNanoUsd": None,
            "providerCostUsd": None,
            "currency": "INR",
            "serviceType": None,
            "reference": ref,
            "reason": notes,
            "createdBy": "super_admin",
            "status": "settled",
            "createdAt": now_iso
        }

        if db is not None:
            db.billing_accounts.update_one(
                {"_id": acc["_id"]},
                {
                    "$inc": {
                        "paidCreditsUsd": amount,
                        "paid_credits_nanousd": amount_nano,
                        "paidCreditsNanoUsd": amount_nano,
                        "availableBalanceUsd": amount,
                        "available_balance_nanousd": amount_nano,
                        "availableBalanceNanoUsd": amount_nano,
                    },
                    "$set": {
                        "updatedAt": now_iso,
                        "updated_at": now_iso,
                        "availableBalanceFormatted": f"â‚¹{new_bal:,.2f}",
                        "isLowBalance": False
                    }
                },
            )
            if user_id:
                db.wallets.update_one(
                    {"userId": user_id},
                    {
                        "$inc": {
                            "availableCredits": amount,
                            "paidCredits": amount
                        },
                        "$set": {
                            "updated_at": now_iso,
                            "isLowBalance": False
                        }
                    },
                    upsert=True
                )
                db.wallet_transactions.insert_one({
                    "id": f"tx-admin-rech-{uuid.uuid4().hex[:8]}",
                    "userId": user_id,
                    "txRef": ref,
                    "entryType": "recharge_paid",
                    "category": "IN",
                    "title": "Paid Recharge Recorded by Super Admin",
                    "amountCredits": amount,
                    "amountInr": amount,
                    "paymentId": ref,
                    "reason": notes,
                    "status": "COMPLETED",
                    "createdAt": now_iso
                })
            db.billing_ledger.insert_one(tx)

        tx.pop("_id", None)
        audit_admin(db, "billing.recharge", "billing_account", account_id, {"amountUsd": amount, "paymentReference": ref, "notes": notes}, org_id=org_id)
        return jsonify({
            "success": True,
            "message": f"Successfully recharged ₹{amount:,.2f} to account {account_id}.",
            "transaction": tx
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/accounts/<account_id>/grant", methods=["POST"])
@require_super_admin
def super_admin_billing_grant(account_id):
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        amount = float(data.get("amount", 0))
        notes = data.get("notes", "Super Admin promotional grant")

        if amount <= 0:
            return jsonify({"success": False, "error": "Grant amount must be positive"}), 400

        acc = _resolve_billing_account(db, account_id)
        if not acc:
            return jsonify({"success": False, "error": "Billing account not found"}), 404

        user_id = str(acc.get("userId") or acc.get("user_id") or "") if acc else ""
        org_id = str(acc.get("orgId") or acc.get("org_id") or "") if acc else ""
        now_iso = datetime.now(timezone.utc).isoformat()

        curr_bal = float(acc.get("availableBalanceUsd") if acc and acc.get("availableBalanceUsd") is not None else (float(acc.get("available_balance_nanousd", 0)) / 1_000_000_000.0) if acc else 0.0)
        new_bal = max(0.0, curr_bal + amount)
        amount_nano = int(amount * 1_000_000_000)
        new_bal_nano = int(new_bal * 1_000_000_000)

        tx = {
            "id": f"grant-{uuid.uuid4().hex[:8]}",
            "txRef": f"GRANT-{uuid.uuid4().hex[:6].upper()}",
            "accountId": account_id,
            "orgId": org_id or None,
            "userId": user_id or None,
            "sessionId": None,
            "entryType": "credit_grant",
            "amountNanoUsd": amount_nano,
            "amountUsd": amount,
            "amountFormatted": f"â‚¹{amount:,.2f}",
            "balanceAfterNanoUsd": new_bal_nano,
            "balanceAfterUsd": new_bal,
            "providerCostNanoUsd": None,
            "providerCostUsd": None,
            "currency": "INR",
            "serviceType": None,
            "reference": "PROMO_GRANT",
            "reason": notes,
            "createdBy": "super_admin",
            "status": "settled",
            "createdAt": now_iso
        }

        if db is not None:
            db.billing_accounts.update_one(
                {"_id": acc["_id"]},
                {
                    "$inc": {
                        "promotionalCreditsUsd": amount,
                        "promotional_credits_nanousd": amount_nano,
                        "promotionalCreditsNanoUsd": amount_nano,
                        "availableBalanceUsd": amount,
                        "available_balance_nanousd": amount_nano,
                        "availableBalanceNanoUsd": amount_nano,
                    },
                    "$set": {
                        "updatedAt": now_iso,
                        "updated_at": now_iso,
                        "availableBalanceFormatted": f"â‚¹{new_bal:,.2f}",
                        "isLowBalance": False
                    }
                },
            )
            if user_id:
                db.wallets.update_one(
                    {"userId": user_id},
                    {
                        "$inc": {
                            "availableCredits": amount,
                            "promotionalCredits": amount
                        },
                        "$set": {
                            "updated_at": now_iso,
                            "isLowBalance": False
                        }
                    },
                    upsert=True
                )
                db.wallet_transactions.insert_one({
                    "id": f"tx-admin-grant-{uuid.uuid4().hex[:8]}",
                    "userId": user_id,
                    "txRef": f"GRANT-{uuid.uuid4().hex[:6].upper()}",
                    "entryType": "credit_grant",
                    "category": "IN",
                    "title": "Promotional Credits Granted by Super Admin",
                    "amountCredits": amount,
                    "amountInr": amount,
                    "paymentId": "PROMO_GRANT",
                    "reason": notes,
                    "status": "COMPLETED",
                    "createdAt": now_iso
                })
            db.billing_ledger.insert_one(tx)

        tx.pop("_id", None)
        audit_admin(db, "billing.grant", "billing_account", account_id, {"amountUsd": amount, "notes": notes}, org_id=org_id)
        return jsonify({
            "success": True,
            "message": f"Successfully granted ₹{amount:,.2f} in promotional credits.",
            "transaction": tx
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/ledger", methods=["GET"])
@require_super_admin
def super_admin_billing_ledger():
    try:
        db = get_mongo_db()
        entry_type = request.args.get("entry_type", "all").strip().lower()
        account_id = request.args.get("account_id", "all").strip()
        service_type = request.args.get("service_type", "all").strip().lower()
        limit = int(request.args.get("limit", 100))

        query = {}
        if entry_type != "all":
            query["entryType"] = entry_type
        if account_id != "all":
            query["accountId"] = account_id
        if service_type != "all":
            query["serviceType"] = service_type

        entries = list(db.billing_ledger.find(query).sort("createdAt", -1).limit(limit)) if db is not None else []
        clean_entries = []
        for e in entries:
            e.pop("_id", None)
            clean_entries.append(e)

        return jsonify({
            "success": True,
            "entries": clean_entries,
            "transactions": clean_entries,
            "total": len(clean_entries)
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/invoices", methods=["GET", "POST"])
@require_super_admin
def super_admin_billing_invoices():
    try:
        db = get_mongo_db()
        if request.method == "POST":
            if db is None:
                return jsonify({"success": False, "error": "Database unavailable"}), 503
            data = request.get_json() or {}
            org_id = str(data.get("orgId") or "").strip()
            total = float(data.get("total") or 0)
            if not org_id or total <= 0:
                return jsonify({"success": False, "error": "orgId and positive total are required"}), 400
            now = datetime.now(timezone.utc)
            due_days = max(1, int(data.get("dueDays") or 30))
            inv_id = f"inv-{uuid.uuid4().hex[:10]}"
            doc = {
                "id": inv_id,
                "invoiceNumber": f"INV-{now.strftime('%Y-%m')}-{uuid.uuid4().hex[:5].upper()}",
                "accountId": f"acc-{org_id}",
                "orgId": org_id,
                "totalUsd": round(total, 2),
                "amountDueUsd": round(total, 2),
                "amountPaidUsd": 0.0,
                "status": "issued",
                "dueDate": (now + timedelta(days=due_days)).isoformat(),
                "createdAt": now.isoformat(),
                "lineItems": [{
                    "description": str(data.get("description") or "Enterprise AI Screening Platform Invoice"),
                    "quantity": 1,
                    "unitPriceUsd": round(total, 2),
                    "totalUsd": round(total, 2),
                    "serviceType": "subscription",
                }],
            }
            db.billing_invoices.insert_one(doc)
            doc.pop("_id", None)
            return jsonify({"success": True, "message": "Invoice created successfully.", "invoice": doc}), 201

        docs = list(db.billing_invoices.find({}).sort("createdAt", -1)) if db is not None else []
        for d in docs:
            d.pop("_id", None)
        return jsonify({"success": True, "invoices": docs}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/invoices/<invoice_id>/pay", methods=["POST"])
@require_super_admin
@require_approval("billing.invoice_payment")
def super_admin_billing_pay_invoice(invoice_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        inv = db.billing_invoices.find_one({"id": invoice_id})
        if not inv:
            return jsonify({"success": False, "error": "Invoice not found"}), 404
        if str(inv.get("status") or "").lower() == "paid":
            return jsonify({"success": False, "error": "Invoice is already paid"}), 409

        data = request.get_json() or {}
        payment_ref = str(data.get("paymentReference") or "").strip()
        if not payment_ref:
            return jsonify({"success": False, "error": "paymentReference is required"}), 400

        now_iso = datetime.now(timezone.utc).isoformat()
        total = float(inv.get("totalUsd") or 0)
        org_id = str(inv.get("orgId") or "")

        db.billing_invoices.update_one(
            {"id": invoice_id},
            {"$set": {
                "status": "paid",
                "amountDueUsd": 0.0,
                "amountPaidUsd": total,
                "paymentReference": payment_ref,
                "paidAt": now_iso,
            }},
        )

        # Settle the invoice into the tenant wallet + ledger (the UI promises
        # "ledger credited", so the money must actually land somewhere).
        if total > 0:
            acc = db.billing_accounts.find_one(
                {"$or": [{"orgId": org_id}, {"org_id": org_id}, {"id": str(inv.get("accountId") or "")}]}
            ) if org_id or inv.get("accountId") else None
            if acc:
                acc_id = str(acc.get("id") or inv.get("accountId") or invoice_id)
                curr_bal = float(acc.get("availableBalanceUsd") or 0)
                new_bal = curr_bal + total
                amount_nano = int(round(total * 1_000_000_000))
                db.billing_accounts.update_one(
                    {"_id": acc["_id"]},
                    {
                        "$inc": {
                            "availableBalanceUsd": total,
                            "availableBalanceNanoUsd": amount_nano,
                            "available_balance_nanousd": amount_nano,
                            "paidCreditsUsd": total,
                            "paidCreditsNanoUsd": amount_nano,
                            "paid_credits_nanousd": amount_nano,
                        },
                        "$set": {
                            "updatedAt": now_iso,
                            "updated_at": now_iso,
                            "availableBalanceFormatted": f"₹{new_bal:,.2f}",
                        },
                    },
                )
                db.billing_ledger.insert_one({
                    "id": f"invpay-{uuid.uuid4().hex[:8]}",
                    "txRef": payment_ref,
                    "accountId": acc_id,
                    "orgId": org_id or None,
                    "userId": str(acc.get("userId") or acc.get("user_id") or "") or None,
                    "entryType": "invoice_payment",
                    "amountNanoUsd": amount_nano,
                    "amountUsd": total,
                    "balanceAfterNanoUsd": int(round(new_bal * 1_000_000_000)),
                    "balanceAfterUsd": new_bal,
                    "currency": "INR",
                    "reference": invoice_id,
                    "reason": f"Invoice {inv.get('invoiceNumber') or invoice_id} settled",
                    "createdBy": "super_admin",
                    "status": "settled",
                    "createdAt": now_iso,
                })

        audit_admin(db, "billing.invoice_paid", "billing_invoice", invoice_id, {"amountUsd": total, "paymentReference": payment_ref}, org_id=org_id or None)
        return jsonify({"success": True, "message": "Invoice marked as paid and ledger credited."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/rate-cards", methods=["GET"])
@require_super_admin
def super_admin_billing_rate_cards():
    try:
        db = get_mongo_db()
        docs = list(db.billing_rate_cards.find({})) if db is not None else []
        for d in docs:
            d.pop("_id", None)
        return jsonify({"success": True, "rateCards": docs}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/rate-cards/<card_id>", methods=["PATCH"])
@require_super_admin
@require_approval("billing.rate_card")
def super_admin_billing_update_rate_card(card_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        existing = db.billing_rate_cards.find_one({"id": card_id})
        if not existing:
            return jsonify({"success": False, "error": "Rate card not found"}), 404
        rates = (request.get_json() or {}).get("rates")
        if not isinstance(rates, dict):
            return jsonify({"success": False, "error": "rates object is required"}), 400
        db.billing_rate_cards.update_one(
            {"id": card_id},
            {"$set": {"rates": rates, "updatedAt": datetime.now(timezone.utc).isoformat()}, "$inc": {"version": 1}},
        )
        audit_admin(db, "billing.rate_card_updated", "rate_card", card_id, {"rates": rates})
        return jsonify({"success": True, "message": "Rate card updated."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/pricing-policy", methods=["GET", "PATCH"])
@require_super_admin
@require_approval("billing.pricing_policy")
def super_admin_billing_pricing_policy():
    try:
        from core.wallet import CANONICAL_WALLET_RATE

        db = get_mongo_db()
        default_policy = {
            "rate_per_minute_credits": float(CANONICAL_WALLET_RATE["creditsPerMinute"]),
            "alternative_rate_credits": float(CANONICAL_WALLET_RATE["creditsPerMinute"]),
            "base_fee_credits": 0.0,
            "alternative_base_fee_credits": 0.0,
            "charging_enabled": True,
            "billing_mode": "per_minute_metered",
            "reserve_minutes": 15,
            "minimum_billable_seconds": 60,
            "rounding_policy": "ceil_to_minute",
            "usd_to_inr_rate": USD_TO_INR,
            "version": 1,
            "updated_at": None,
            "updated_by": "system",
        }
        if request.method == "PATCH":
            if db is None:
                return jsonify({"success": False, "error": "Database unavailable"}), 503
            updates = request.get_json() or {}
            updates["updated_at"] = datetime.now(timezone.utc).isoformat()
            updates["updated_by"] = (getattr(g, "user", None) or {}).get("email") or "super_admin"
            db.platform_settings.update_one(
                {"key": "billing_pricing_policy"},
                {"$set": updates, "$inc": {"version": 1}},
                upsert=True,
            )
            audit_admin(db, "billing.pricing_policy_updated", "pricing_policy", "billing_pricing_policy", {"updates": {k: v for k, v in updates.items() if k not in ("updated_at", "updated_by")}})

        stored = db.platform_settings.find_one({"key": "billing_pricing_policy"}) if db is not None else None
        if stored:
            stored.pop("_id", None)
            stored.pop("key", None)
            policy = {**default_policy, **stored}
        else:
            policy = default_policy

        return jsonify({
            "success": True,
            "message": "Pricing policy updated." if request.method == "PATCH" else None,
            "pricingPolicy": policy,
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


# =====================================================================
# WALLET OPERATIONS: REFUND / ADJUST / RECONCILE / BUDGET / LEDGER EXPORT
# =====================================================================

def _resolve_billing_account(db, account_id: str):
    """Resolve a billing account by account id, acc-usr-<id>, or user id/email."""
    if db is None or not account_id:
        return None
    acc = db.billing_accounts.find_one(match_id(account_id))
    if not acc and str(account_id).startswith("acc-usr-"):
        acc = _get_or_create_user_billing_account(db, str(account_id).replace("acc-usr-", ""))
    if not acc:
        user = db.users.find_one(
            {"$or": [{"id": account_id}, {"_id": account_id}, {"email": str(account_id).lower()}]}
        )
        if user:
            acc = _get_or_create_user_billing_account(db, str(user.get("id") or user.get("_id")))
    return acc


def _account_available_usd(acc: dict) -> float:
    if acc.get("availableBalanceUsd") is not None:
        return float(acc.get("availableBalanceUsd") or 0)
    return float(acc.get("available_balance_nanousd", 0)) / 1_000_000_000.0


@super_admin_bp.route("/api/super-admin/billing/accounts/<account_id>/refund", methods=["POST"])
@require_super_admin
@require_approval("billing.refund")
def super_admin_billing_refund(account_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        amount = float(data.get("amount", 0) or 0)
        original_ref = str(data.get("originalTxRef") or "").strip()
        notes = str(data.get("notes") or "").strip()

        if amount <= 0:
            return jsonify({"success": False, "error": "Refund amount must be positive"}), 400
        if not original_ref:
            return jsonify({"success": False, "error": "Original transaction reference is required"}), 400
        if len(notes) < 10:
            return jsonify({"success": False, "error": "A reason of at least 10 characters is required"}), 400

        acc = _resolve_billing_account(db, account_id)
        if not acc:
            return jsonify({"success": False, "error": "Billing account not found"}), 404

        original = db.billing_ledger.find_one({"txRef": original_ref, "amountUsd": {"$gt": 0}})
        if not original:
            return jsonify({"success": False, "error": "Original transaction not found for this reference"}), 404

        available = _account_available_usd(acc)
        paid = float(
            acc.get("paidCreditsUsd")
            if acc.get("paidCreditsUsd") is not None
            else float(acc.get("paid_credits_nanousd", 0)) / 1_000_000_000.0
        )
        refundable = max(0.0, min(available, paid))
        if amount > refundable + 1e-9:
            return jsonify({"success": False, "error": f"Refund exceeds refundable paid balance ({refundable:.2f})"}), 400

        user_id = str(acc.get("userId") or acc.get("user_id") or "")
        if user_id:
            wallet = db.wallets.find_one({"userId": user_id}) or {}
            wallet_available = float(wallet.get("availableCredits") or 0)
            if wallet and wallet_available + 1e-9 < amount:
                return jsonify({"success": False, "error": f"Refund exceeds wallet balance ({wallet_available:.2f})"}), 400

        now_iso = datetime.now(timezone.utc).isoformat()
        amount_nano = int(round(amount * 1_000_000_000))
        new_bal = available - amount
        org_id = str(acc.get("orgId") or acc.get("org_id") or "")
        acc_id = str(acc.get("id") or account_id)

        tx = {
            "id": f"refund-{uuid.uuid4().hex[:8]}",
            "txRef": f"REFUND-{uuid.uuid4().hex[:6].upper()}",
            "accountId": acc_id,
            "orgId": org_id or None,
            "userId": user_id or None,
            "sessionId": None,
            "entryType": "refund",
            "amountNanoUsd": -amount_nano,
            "amountUsd": -amount,
            "amountFormatted": f"₹{amount:,.2f}",
            "balanceAfterNanoUsd": int(round(new_bal * 1_000_000_000)),
            "balanceAfterUsd": new_bal,
            "providerCostNanoUsd": None,
            "providerCostUsd": None,
            "currency": "INR",
            "serviceType": None,
            "reference": original_ref,
            "reason": notes,
            "createdBy": "super_admin",
            "status": "settled",
            "createdAt": now_iso,
        }

        db.billing_accounts.update_one(
            {"_id": acc["_id"]},
            {
                "$inc": {
                    "availableBalanceUsd": -amount,
                    "availableBalanceNanoUsd": -amount_nano,
                    "available_balance_nanousd": -amount_nano,
                    "paidCreditsUsd": -amount,
                    "paidCreditsNanoUsd": -amount_nano,
                    "paid_credits_nanousd": -amount_nano,
                },
                "$set": {
                    "updatedAt": now_iso,
                    "updated_at": now_iso,
                    "availableBalanceFormatted": f"₹{new_bal:,.2f}",
                },
            },
        )
        if user_id:
            db.wallets.update_one(
                {"userId": user_id},
                {"$inc": {"availableCredits": -amount, "paidCredits": -amount}, "$set": {"updated_at": now_iso}},
            )
            db.wallet_transactions.insert_one({
                "id": f"tx-admin-rfnd-{uuid.uuid4().hex[:8]}",
                "userId": user_id,
                "txRef": tx["txRef"],
                "entryType": "refund",
                "category": "OUT",
                "title": "Refund Issued by Super Admin",
                "amountCredits": -amount,
                "amountInr": amount,
                "paymentId": original_ref,
                "reason": notes,
                "status": "COMPLETED",
                "createdAt": now_iso,
            })
        db.billing_ledger.insert_one(tx)
        audit_admin(db, "billing.refund", "billing_account", acc_id, {"amountUsd": amount, "originalTxRef": original_ref, "notes": notes}, org_id=org_id)

        tx.pop("_id", None)
        return jsonify({"success": True, "message": f"Refund of ₹{amount:,.2f} issued.", "transaction": tx}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/accounts/<account_id>/adjust", methods=["POST"])
@require_super_admin
@require_approval("billing.adjust")
def super_admin_billing_adjust(account_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        amount = float(data.get("amount", 0) or 0)
        notes = str(data.get("notes") or "").strip()
        if amount == 0:
            return jsonify({"success": False, "error": "Adjustment amount cannot be zero"}), 400
        if len(notes) < 10:
            return jsonify({"success": False, "error": "A reason of at least 10 characters is required"}), 400

        acc = _resolve_billing_account(db, account_id)
        if not acc:
            return jsonify({"success": False, "error": "Billing account not found"}), 404

        available = _account_available_usd(acc)
        new_bal = max(0.0, available + amount)
        applied = new_bal - available
        if applied == 0:
            return jsonify({"success": False, "error": "Adjustment would not change the available balance"}), 400

        now_iso = datetime.now(timezone.utc).isoformat()
        amount_nano = int(round(applied * 1_000_000_000))
        acc_id = str(acc.get("id") or account_id)
        org_id = str(acc.get("orgId") or acc.get("org_id") or "")
        user_id = str(acc.get("userId") or acc.get("user_id") or "")

        tx = {
            "id": f"adj-{uuid.uuid4().hex[:8]}",
            "txRef": f"ADJ-{uuid.uuid4().hex[:6].upper()}",
            "accountId": acc_id,
            "orgId": org_id or None,
            "userId": user_id or None,
            "entryType": "adjustment",
            "amountNanoUsd": amount_nano,
            "amountUsd": applied,
            "balanceAfterNanoUsd": int(round(new_bal * 1_000_000_000)),
            "balanceAfterUsd": new_bal,
            "currency": "INR",
            "reference": "MANUAL_ADJUSTMENT",
            "reason": notes,
            "createdBy": "super_admin",
            "status": "settled",
            "createdAt": now_iso,
        }

        db.billing_accounts.update_one(
            {"_id": acc["_id"]},
            {
                "$inc": {
                    "availableBalanceUsd": applied,
                    "availableBalanceNanoUsd": amount_nano,
                    "available_balance_nanousd": amount_nano,
                    "adjustmentsNanoUsd": amount_nano,
                },
                "$set": {
                    "updatedAt": now_iso,
                    "updated_at": now_iso,
                    "availableBalanceFormatted": f"₹{new_bal:,.2f}",
                },
            },
        )
        if user_id:
            db.wallets.update_one(
                {"userId": user_id},
                {"$inc": {"availableCredits": applied}, "$set": {"updated_at": now_iso}},
            )
        db.billing_ledger.insert_one(tx)
        audit_admin(db, "billing.adjust", "billing_account", acc_id, {"amountUsd": applied, "notes": notes}, org_id=org_id)

        tx.pop("_id", None)
        return jsonify({"success": True, "message": f"Balance adjusted by ₹{applied:,.2f}.", "transaction": tx}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/accounts/<account_id>/reconcile", methods=["POST"])
@require_super_admin
@require_approval("billing.reconcile")
def super_admin_billing_reconcile(account_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        acc = _resolve_billing_account(db, account_id)
        if not acc:
            return jsonify({"success": False, "error": "Billing account not found"}), 404

        acc_id = str(acc.get("id") or account_id)
        user_id = str(acc.get("userId") or acc.get("user_id") or "")
        match = {"$or": [{"accountId": {"$in": [acc_id, account_id]}}, {"accountId": {"$in": [str(acc.get("_id"))]}}]}
        if user_id:
            match["$or"].append({"userId": user_id})

        entries = list(db.billing_ledger.find(match, {"amountUsd": 1}))
        ledger_sum = round(sum(float(e.get("amountUsd") or 0) for e in entries), 6)
        cached_balance = _account_available_usd(acc)
        discrepancy = round(cached_balance - ledger_sum, 6)
        is_reconciled = abs(discrepancy) < 0.005
        now_iso = datetime.now(timezone.utc).isoformat()

        if not is_reconciled:
            # Correct the LEDGER to match the customer-visible balance: never
            # silently move customer money during a reconciliation pass.
            correction = {
                "id": f"recon-{uuid.uuid4().hex[:8]}",
                "txRef": f"RECON-{uuid.uuid4().hex[:6].upper()}",
                "accountId": acc_id,
                "orgId": str(acc.get("orgId") or acc.get("org_id") or "") or None,
                "userId": user_id or None,
                "entryType": "reconciliation",
                "amountNanoUsd": int(round(discrepancy * 1_000_000_000)),
                "amountUsd": discrepancy,
                "balanceAfterNanoUsd": int(round(cached_balance * 1_000_000_000)),
                "balanceAfterUsd": cached_balance,
                "currency": "INR",
                "reference": "AUTO_RECONCILIATION",
                "reason": f"Auto-corrected ledger discrepancy of {discrepancy:+.6f} USD",
                "createdBy": "super_admin",
                "status": "settled",
                "createdAt": now_iso,
            }
            db.billing_ledger.insert_one(correction)
            db.billing_accounts.update_one({"_id": acc["_id"]}, {"$set": {"lastReconciledAt": now_iso}})
            audit_admin(db, "billing.reconcile.corrected", "billing_account", acc_id, {"discrepancyUsd": discrepancy, "ledgerSumUsd": ledger_sum, "cachedBalanceUsd": cached_balance})

        reconciliation = {
            "accountId": acc_id,
            "orgId": acc.get("orgId") or acc.get("org_id"),
            "accountName": acc.get("accountName") or acc.get("account_name"),
            "cachedBalanceNanoUsd": int(round(cached_balance * 1_000_000_000)),
            "ledgerSumNanoUsd": int(round(ledger_sum * 1_000_000_000)),
            "discrepancyNanoUsd": int(round(discrepancy * 1_000_000_000)),
            "isReconciled": is_reconciled,
            "transactionCount": len(entries),
            "checkedAt": now_iso,
        }
        return jsonify({"success": True, "reconciliation": reconciliation}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/accounts/<account_id>/budget", methods=["POST"])
@require_super_admin
def super_admin_billing_budget(account_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        threshold = max(0.0, float(data.get("lowBalanceThresholdUsd", 10.0) or 0))
        auto_enabled = bool(data.get("autoRechargeEnabled", False))
        auto_amount = max(0.0, float(data.get("autoRechargeAmountUsd", 50.0) or 0))

        acc = _resolve_billing_account(db, account_id)
        if not acc:
            return jsonify({"success": False, "error": "Billing account not found"}), 404

        now_iso = datetime.now(timezone.utc).isoformat()
        acc_id = str(acc.get("id") or account_id)
        db.billing_accounts.update_one(
            {"_id": acc["_id"]},
            {"$set": {
                "lowBalanceThresholdUsd": threshold,
                "lowBalanceThresholdNanoUsd": int(round(threshold * 1_000_000_000)),
                "isLowBalance": _account_available_usd(acc) <= threshold,
                "autoRecharge": {
                    "enabled": auto_enabled,
                    "amountUsd": auto_amount,
                    "updatedAt": now_iso,
                    "updatedBy": str((getattr(g, "user", None) or {}).get("email") or "super_admin"),
                },
                "updatedAt": now_iso,
                "updated_at": now_iso,
            }},
        )
        audit_admin(db, "billing.budget_updated", "billing_account", acc_id, {"lowBalanceThresholdUsd": threshold, "autoRechargeEnabled": auto_enabled, "autoRechargeAmountUsd": auto_amount})
        return jsonify({"success": True, "message": "Budget & threshold policy saved."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/ledger/export", methods=["GET"])
@require_super_admin
def super_admin_billing_ledger_export():
    try:
        import csv
        import io

        db = get_mongo_db()
        account_id = (request.args.get("account_id") or "").strip()
        query = {}
        if account_id and account_id != "all":
            query["accountId"] = account_id
        entries = list(db.billing_ledger.find(query).sort("createdAt", -1).limit(5000)) if db is not None else []

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["id", "createdAt", "accountId", "userId", "orgId", "entryType", "amountUsd", "balanceAfterUsd", "reference", "reason", "status"])
        for e in entries:
            writer.writerow([
                e.get("id", ""), e.get("createdAt", ""), e.get("accountId", ""), e.get("userId", ""),
                e.get("orgId", ""), e.get("entryType", ""), e.get("amountUsd", ""), e.get("balanceAfterUsd", ""),
                e.get("reference", ""), str(e.get("reason", "")).replace("\n", " "), e.get("status", ""),
            ])

        response = make_response(buffer.getvalue())
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = f'attachment; filename="progeni_ledger_{account_id or "all"}.csv"'
        return response, 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


# =====================================================================
# SUPER ADMIN COMPANY CAREERS & PUBLIC OPENINGS MANAGEMENT
# =====================================================================

def _career_query(job_id):
    queries = [{"id": str(job_id)}, {"job_id": str(job_id)}]
    try:
        queries.append({"_id": ObjectId(str(job_id))})
    except Exception:
        pass
    return {"$or": queries}


# No hardcoded or auto-seeded openings: the careers collection is managed
# exclusively from the /super-admin/careers panel. If it is empty, the public
# page shows an honest "no current openings" state.


# Public /api/careers/openings and /api/careers/apply moved to routes/public_routes.py


@super_admin_bp.route("/api/super-admin/careers", methods=["GET", "POST"])
@require_super_admin
def super_admin_careers():
    """List or create internal company job openings for Progeni Atlas."""
    try:
        db = get_mongo_db()
        if request.method == "GET":
            raw = list(db.company_careers.find({}).sort("created_at", -1)) if db is not None else []

            clean_jobs = []
            published_count = 0
            draft_count = 0

            # Count applications per job
            app_counts = {}
            if db is not None:
                for a in db.career_applications.find({}):
                    jid = str(a.get("jobId", ""))
                    if jid:
                        app_counts[jid] = app_counts.get(jid, 0) + 1

            for j in raw:
                job_id = str(j.get("id") or j.get("job_id") or j.get("_id", ""))
                j["id"] = job_id
                j.pop("_id", None)
                j["application_count"] = app_counts.get(job_id, j.get("application_count", 0))
                status = j.get("status", "published")
                if status == "published":
                    published_count += 1
                else:
                    draft_count += 1
                clean_jobs.append(j)

            total_applications = sum(app_counts.values()) if db is not None else 0

            return jsonify({
                "success": True,
                "careers": clean_jobs,
                "total": len(clean_jobs),
                "publishedCount": published_count,
                "draftCount": draft_count,
                "totalApplications": total_applications
            }), 200

        # POST: Create a new opening
        data = request.get_json() or {}
        title = str(data.get("title", "")).strip()
        dept = str(data.get("dept", "Engineering")).strip()
        location = str(data.get("location", "Remote (Global)")).strip()
        job_type = str(data.get("type", "Full-time")).strip()
        experience = str(data.get("experience", "Senior (3+ yrs)")).strip()
        description = str(data.get("description", "")).strip()
        requirements = str(data.get("requirements", "")).strip()
        status = str(data.get("status", "published")).strip().lower()

        if not title:
            return jsonify({"success": False, "error": "Job title is required."}), 400

        job_id = f"job-{uuid.uuid4().hex[:6]}"
        now = datetime.now(timezone.utc).isoformat()
        new_job = {
            "id": job_id,
            "job_id": job_id,
            "title": title,
            "dept": dept,
            "location": location,
            "type": job_type,
            "experience": experience,
            "description": description,
            "requirements": requirements,
            "status": status,
            "application_count": 0,
            "created_at": now,
            "updated_at": now
        }

        if db is not None:
            db.company_careers.insert_one(new_job)
            new_job.pop("_id", None)

        return jsonify({"success": True, "career": new_job}), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/careers/<job_id>", methods=["GET", "PUT", "PATCH", "DELETE"])
@require_super_admin
def super_admin_career_item(job_id):
    """Retrieve, update, publish/archive, or delete an internal company job opening."""
    try:
        db = get_mongo_db()
        q = _career_query(job_id)

        if request.method == "DELETE":
            if db is not None:
                res = db.company_careers.delete_one(q)
                if res.deleted_count == 0:
                    return jsonify({"success": False, "error": "Job opening not found."}), 404
            return jsonify({"success": True, "message": "Job opening deleted successfully."}), 200

        if request.method == "GET":
            if db is not None:
                job = db.company_careers.find_one(q)
                if not job:
                    return jsonify({"success": False, "error": "Job opening not found."}), 404
                job["id"] = str(job.get("id") or job.get("job_id") or job.get("_id", ""))
                job.pop("_id", None)
                return jsonify({"success": True, "career": job}), 200
            return jsonify({"success": False, "error": "Database unavailable."}), 500

        # PUT / PATCH: Update fields
        data = request.get_json() or {}
        updates = {"updated_at": datetime.now(timezone.utc).isoformat()}
        allowed = ["title", "dept", "location", "type", "experience", "description", "requirements", "status"]
        for field in allowed:
            if field in data:
                updates[field] = data[field]

        if db is not None:
            res = db.company_careers.update_one(q, {"$set": updates})
            job = db.company_careers.find_one(q)
            if not job:
                return jsonify({"success": False, "error": "Job opening not found."}), 404
            job["id"] = str(job.get("id") or job.get("job_id") or job.get("_id", ""))
            job.pop("_id", None)
            return jsonify({"success": True, "career": job}), 200

        return jsonify({"success": True, "career": {**data, "id": job_id}}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/careers/<job_id>/applications", methods=["GET"])
@require_super_admin
def super_admin_career_applications(job_id):
    """Fetch all candidate applications received for a specific company opening."""
    try:
        db = get_mongo_db()
        applications = []
        if db is not None:
            raw = list(db.career_applications.find({"jobId": job_id}).sort("appliedAt", -1))
            for a in raw:
                a["id"] = str(a.get("id") or a.get("_id", ""))
                a.pop("_id", None)
                applications.append(a)

        return jsonify({"success": True, "applications": applications, "count": len(applications)}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500

