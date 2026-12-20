"""
Progeni Atlas — Wallet Balance & Billing Helpers
=================================================
Authoritative balance resolution and credit sanitation.
"""

from datetime import datetime, timedelta, timezone
import json
import logging
import math
import os
import threading
import time

from core.db import get_mongo_db, mongo_transaction, TransactionCommitError
from core import anomaly as _anomaly

logger = logging.getLogger("progeni_atlas.wallet")

_DEMO_QUOTA_CACHE_TTL_SEC = 15.0
_DEMO_QUOTA_CACHE_MAX = 2048
_DEMO_QUOTA_MEM: dict[str, tuple[float, dict]] = {}
_DEMO_QUOTA_LOCK = threading.Lock()
_DEMO_QUOTA_REDIS = None


def _get_quota_redis():
    global _DEMO_QUOTA_REDIS
    if _DEMO_QUOTA_REDIS is not None:
        return _DEMO_QUOTA_REDIS
    url = (os.environ.get("REDIS_URL") or os.environ.get("RATE_LIMIT_STORAGE_URI") or "").strip()
    if not url.startswith(("redis://", "rediss://", "valkey://")):
        return None
    try:
        import redis

        _DEMO_QUOTA_REDIS = redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=0.5, decode_responses=True)
    except Exception:
        _DEMO_QUOTA_REDIS = None
    return _DEMO_QUOTA_REDIS


def _quota_cache_key(user: dict | None) -> str | None:
    if not isinstance(user, dict):
        return None
    uid = str(user.get("id") or user.get("_id") or "").strip()
    email = str(user.get("email") or "").strip().lower()
    org = str(user.get("org_id") or user.get("orgId") or "").strip()
    if not uid and not email:
        return None
    return f"demo_quota:{uid}:{email}:{org}"


def invalidate_demo_quota_cache(user_id: str | None = None, email: str | None = None) -> None:
    """Clear short-TTL demo quota cache after interview completion or grant."""
    uid = str(user_id or "").strip()
    em = str(email or "").strip().lower()
    with _DEMO_QUOTA_LOCK:
        for k in list(_DEMO_QUOTA_MEM.keys()):
            if (uid and f":{uid}:" in k) or (em and f":{em}:" in k):
                _DEMO_QUOTA_MEM.pop(k, None)
        if not uid and not em:
            _DEMO_QUOTA_MEM.clear()
    r = _get_quota_redis()
    if r is not None:
        try:
            pattern = f"demo_quota:{uid or '*'}:{em or '*'}:*"
            keys = list(r.scan_iter(match=pattern, count=50))
            if keys:
                r.delete(*keys)
        except Exception:
            pass


# Canonical, published pricing contract. Historical ledger rows are immutable;
# every API response and new charge must derive its copy from this single object.
CANONICAL_WALLET_RATE = {
    "currency": "INR",
    "creditsPerRupee": 1.0,
    "rupeesPerCredit": 1.0,
    "rupeesPerMinute": 0.5,
    "creditsPerMinute": 0.5,
    "minutesPerCredit": 2.0,
    "rounding": "floor",
    "display": "₹1 = 1 Credit · ₹0.50/min = 0.5 cr/min (2 min/cr)",
}


def get_wallet_rate() -> dict:
    """Return a copy of the single authoritative wallet rate/credit contract."""
    return dict(CANONICAL_WALLET_RATE)


def credits_from_inr(amount_inr: float) -> float:
    """Convert rupees to exact credits (fractional credits are preserved)."""
    return round(max(0.0, float(amount_inr or 0.0)) * CANONICAL_WALLET_RATE["creditsPerRupee"], 2)


def inr_from_credits(credits: float) -> float:
    return round(max(0.0, float(credits or 0.0)) * CANONICAL_WALLET_RATE["rupeesPerCredit"], 2)


def display_whole_credits(credits: float) -> int:
    """Floor fractional balances so ₹2.50 is shown as 2 Credits, never 3."""
    return max(0, int(math.floor(float(credits or 0.0) + 1e-9)))


# Canonical, honest labels for ledger presentation. Immutable ledger rows are
# never rewritten; legacy copy is surfaced only under audit fields.
_LEDGER_DISPLAY_TITLES = {
    "money_added": "Money Added",
    "wallet_topup": "Money Added",
    "payment": "Money Added",
    "razorpay": "Money Added",
    "upi_credit": "Money Added",
    "credit": "Money Added",
    "interview_settlement": "Interview Settlement",
    "interview_debit": "Interview Settlement",
    "settlement": "Interview Settlement",
    "free_demo": "Free Demo Interview",
    "interview_void": "Session Voided",
    "signup_bonus": "Welcome Credits",
}


def display_ledger_title(transaction: dict) -> str:
    """Map a legacy ledger row to an honest, rate-free display label."""
    tx = transaction if isinstance(transaction, dict) else {}
    entry_type = str(tx.get("entryType") or "").strip().lower()
    reason = str(tx.get("reason") or "").strip().lower()
    title = str(tx.get("title") or "").strip()
    try:
        amount = float(tx.get("amountCredits") or 0.0)
    except (TypeError, ValueError):
        amount = 0.0

    if entry_type in _LEDGER_DISPLAY_TITLES:
        return _LEDGER_DISPLAY_TITLES[entry_type]
    if "welcome" in reason or "signup" in reason:
        return "Welcome Credits"
    if (
        "money added" in reason or "recharge" in reason or "top-up" in reason
        or "credits added" in title.casefold() or "added to wallet" in title.casefold()
    ):
        return "Money Added"
    if "interview settlement" in title.lower() or "settlement" in reason:
        return "Interview Settlement"
    if "free demo" in title.lower() or "complimentary" in reason or amount == 0:
        return "Free Demo Interview"
    return title or "Wallet Transaction"


def normalize_ledger_transaction_for_display(transaction: dict, balance_after: float = 0.0) -> dict:
    """Presentation copy of one immutable ledger row.

    Whole credits/balances match what the wallet UI floors. Exact stored values
    remain available only as explicitly named audit fields; no rate or credit
    amount is invented, and the input row is never modified.
    """
    tx = transaction if isinstance(transaction, dict) else {}
    out = dict(tx)
    try:
        raw_amount = float(tx.get("amountCredits") or 0.0)
    except (TypeError, ValueError):
        raw_amount = 0.0
    try:
        raw_balance = float(balance_after or 0.0)
    except (TypeError, ValueError):
        raw_balance = 0.0

    whole = display_whole_credits(abs(raw_amount))
    displayed_amount = -whole if raw_amount < 0 else whole
    label = display_ledger_title(tx)
    out["title"] = label
    out["reason"] = label
    out["amountCredits"] = displayed_amount
    out["amountInr"] = abs(displayed_amount)
    out["balanceAfter"] = display_whole_credits(raw_balance)
    out["amountCreditsExact"] = round(raw_amount, 2)
    out["balanceAfterExact"] = max(0.0, round(raw_balance, 2))
    legacy_title = str(tx.get("title") or "").strip()
    legacy_reason = str(tx.get("reason") or "").strip()
    if legacy_title and legacy_title != label:
        out["auditTitle"] = legacy_title
    if legacy_reason and legacy_reason != label:
        out["auditReason"] = legacy_reason
    return out


_signup_free_config_cache: dict = {"at": 0.0, "cfg": None}

def get_signup_free_config() -> dict:
    """Admin-configured 'Signup Welcome Credits' (free plan) policy from platform_settings.

    Falls back to industry defaults when unset: enabled, 10 credits, ONE TIME per user, all roles.
    Cached for 30s to avoid a settings lookup on every grant check.
    """
    import time as _time
    now = _time.time()
    if _signup_free_config_cache["cfg"] is not None and (now - _signup_free_config_cache["at"]) < 30:
        return dict(_signup_free_config_cache["cfg"])
    cfg = {"enabled": True, "credits": 10.0, "max_grants": 1, "target_role": "all"}
    db = get_mongo_db()
    if db is not None:
        try:
            doc = db.platform_settings.find_one(
                {"key": "entitlement_policy"},
                {"signup_free_enabled": 1, "signup_free_credits": 1, "signup_free_max_grants": 1, "signup_free_target_role": 1},
            )
            if doc:
                cfg["enabled"] = bool(doc.get("signup_free_enabled", True))
                cfg["credits"] = max(0.0, float(doc.get("signup_free_credits", 10.0) or 0.0))
                cfg["max_grants"] = max(1, int(doc.get("signup_free_max_grants", 1) or 1))
                cfg["target_role"] = str(doc.get("signup_free_target_role", "all") or "all").strip().lower()
        except Exception:
            pass
    _signup_free_config_cache["at"] = now
    _signup_free_config_cache["cfg"] = dict(cfg)
    return cfg


def _signup_role_allowed(role: str, target: str) -> bool:
    r = str(role or "candidate").strip().lower()
    t = str(target or "all").strip().lower()
    if t == "candidate":
        return r == "candidate"
    if t == "recruiter":
        return r in ("recruiter", "hr", "employer", "admin", "org_admin")
    return True


def grant_signup_free_credits(user_doc: dict, reason: str = "Signup Welcome Credits") -> float:
    """Grant the admin-configured welcome credit ONE TIME per user at signup.

    Admin controls: enabled/disabled, credits amount, grants per user, target role.
    Idempotent and race-safe: a conditional atomic update on the user document
    ensures no double-grant even on concurrent signups. Returns credits granted (0 if none).
    """
    db = get_mongo_db()
    if db is None or not user_doc:
        return 0.0
    cfg = get_signup_free_config()
    if not cfg["enabled"] or cfg["credits"] <= 0:
        return 0.0
    role = str(user_doc.get("role") or "candidate").strip().lower()
    if not _signup_role_allowed(role, cfg["target_role"]):
        return 0.0
    uid = str(user_doc.get("id") or user_doc.get("_id") or "").strip()
    if not uid:
        return 0.0
    now_iso = datetime.now(timezone.utc).isoformat()
    max_grants = cfg["max_grants"]
    res = db.users.update_one(
        {"$and": [
            {"$or": [{"id": uid}, {"_id": uid}]},
            {"$or": [{"signup_credits_count": {"$lt": max_grants}},
                     {"signup_credits_count": {"$exists": False}}]},
        ]},
        {"$set": {"signup_credits_granted_at": now_iso}, "$inc": {"signup_credits_count": 1}},
    )
    if res.modified_count != 1:
        return 0.0
    credits = cfg["credits"]
    ledger_doc = {
        "id": f"tx-welcome-{uid}-{int(datetime.now(timezone.utc).timestamp())}",
        "userId": uid,
        "entryType": "signup_bonus",
        "category": "IN",
        "title": reason,
        "reason": f"One-time welcome credits on signup (admin grant, {credits:g} credits)",
        "amountCredits": credits,
        "amountInr": 0.0,
        "status": "COMPLETED",
        "createdAt": now_iso,
    }

    def _apply_grant(session):
        kw = {"session": session} if session is not None else {}
        db.wallets.update_one(
            {"userId": uid},
            {"$inc": {"availableCredits": credits, "promotionalCredits": credits},
             "$set": {"updated_at": now_iso, "isLowBalance": False}},
            upsert=True,
            **kw,
        )
        try:
            db.wallet_transactions.insert_one(dict(ledger_doc), **kw)
        except Exception:
            if session is not None:
                raise  # inside a transaction: balance and ledger move together
            # Non-transactional: ledger stays best-effort (balance was credited).

    try:
        with mongo_transaction(db) as session:
            _apply_grant(session)
    except TransactionCommitError:
        logger.error("[Wallet] Signup grant commit outcome unknown for %s; not retrying", uid)
    except Exception as grant_err:
        logger.warning("[Wallet] Signup grant transaction failed, retrying without: %s", grant_err)
        try:
            _apply_grant(None)
        except Exception:
            pass
    invalidate_demo_quota_cache(user_id=uid, email=user_doc.get("email"))
    return credits


def get_user_wallet_balance(user_id: str, org_id: str = None) -> float:
    """
    Authoritative helper to get available credits for candidate or recruiter.
    GUARANTEE: Balance is NEVER negative (minimum 0.0).
    """
    db = get_mongo_db()
    if db is None:
        return 0.0

    query_parts = []
    if user_id:
        query_parts.extend([{"userId": str(user_id)}, {"userId": user_id}])
    if org_id:
        query_parts.extend([{"orgId": str(org_id)}, {"orgId": org_id}])

    if query_parts:
        wallet = db.wallets.find_one({"$or": query_parts})
        if wallet:
            bal = float(wallet.get("availableCredits", 0.0))
            if bal < 0:
                db.wallets.update_one({"_id": wallet["_id"]}, {"$set": {"availableCredits": 0.0}})
            return max(0.0, bal)

    # Check enterprise billing account if organization linked
    if org_id:
        acc = db.billing_accounts.find_one({"$or": [{"orgId": str(org_id)}, {"id": f"acc-{org_id}"}]})
        if acc:
            bal = credits_from_billing_account(acc)
            if bal <= 0 and float(acc.get("availableBalanceUsd") or 0.0) < 0:
                db.billing_accounts.update_one({"_id": acc["_id"]}, {"$set": {"availableBalanceUsd": 0.0}})
            return bal

    # No implicit free credits — wallets must be created explicitly (signup bonus, purchase,
    # admin grant). Return 0.0 for accounts without one.
    return 0.0


def credits_from_billing_account(acc: dict | None, *, usd_to_inr: float = 92.5) -> float:
    """Convert a billing_accounts document balance to INR credits (1 Credit = ₹1 INR).

    Historically ``billing_accounts`` stored INR amounts under ``availableBalanceUsd``
    with ``currency='INR'``; only accounts explicitly marked ``currency='USD'`` need
    FX conversion.
    """
    if not isinstance(acc, dict):
        return 0.0
    raw_val = acc.get("availableBalanceUsd")
    if raw_val is None and acc.get("available_balance_nanousd") is not None:
        raw_val = float(acc.get("available_balance_nanousd") or 0) / 1_000_000_000.0
    if raw_val is None and acc.get("availableBalanceNanoUsd") is not None:
        raw_val = float(acc.get("availableBalanceNanoUsd") or 0) / 1_000_000_000.0
    try:
        bal = max(0.0, float(raw_val or 0.0))
    except (TypeError, ValueError):
        return 0.0
    currency = str(acc.get("currency") or "INR").strip().upper()
    if currency == "USD":
        return credits_from_inr(bal * float(usd_to_inr))
    return round(bal, 2)


def demo_session_filter() -> dict:
    """Canonical definition of a demo interview session.

    Every surface (quota, settlement, billing analytics, per-interview
    badges) must use this filter instead of re-inventing its own notion of
    "demo". Paid practice sessions carry no demo marker.
    """
    return {
        "$or": [
            {"is_demo": True},
            {"isDemo": True},
            {"demo_number": {"$ne": None}},
            {"config.is_demo": True},
            {"config.demo_number": {"$ne": None}},
            {"session_type": "demo"},
        ]
    }


def is_demo_session(session_doc: dict | None) -> bool:
    """True when a session doc is a demo interview (same rule as the filter)."""
    if not isinstance(session_doc, dict):
        return False
    config = session_doc.get("config") or {}
    return bool(
        session_doc.get("is_demo")
        or session_doc.get("isDemo")
        or session_doc.get("demo_number")
        or config.get("is_demo")
        or config.get("demo_number")
        or str(session_doc.get("session_type") or "").strip().lower() == "demo"
    )


def _quota_period_start(reset_policy: str | None) -> datetime | None:
    """UTC start of the current quota window. None means never reset."""
    policy = str(reset_policy or "").strip().lower()
    now = datetime.now(timezone.utc)
    if policy == "daily":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if policy == "weekly":
        start = now - timedelta(days=now.weekday())
        return start.replace(hour=0, minute=0, second=0, microsecond=0)
    if policy == "monthly":
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return None


def _quota_override_value(doc: dict) -> dict | None:
    """Normalize the shared super-admin quota override shape."""
    if not isinstance(doc, dict):
        return None
    if not doc.get("is_free_quotas_enabled", True):
        return {"enabled": False}
    if "default_free_demo_count" not in doc:
        return None
    try:
        return {"enabled": True, "count": max(0, int(doc.get("default_free_demo_count") or 0))}
    except Exception:
        return None


def get_demo_quota(user: dict | None, db=None) -> dict:
    """Single authoritative free-demo quota for dashboard, wallet and lobby copy.

    Total/duration come from the super-admin entitlement policy with the same
    organization/user override precedence used by the recruiter dashboard.
    Usage is counted from the user's own demo-marked interview sessions (the
    same `is_demo`/`demo_number` markers the super-admin billing view uses),
    not from every practice session and not from a stale cached wallet or
    demo_allowances row. The allowance is lifetime and never renews.
    """
    user = user or {}
    cache_key = _quota_cache_key(user) if db is None else None
    ttl = max(0.0, float(os.environ.get("DEMO_QUOTA_CACHE_TTL_SEC", _DEMO_QUOTA_CACHE_TTL_SEC) or 0.0))
    if cache_key and ttl > 0:
        r = _get_quota_redis()
        if r is not None:
            try:
                raw_cached = r.get(cache_key)
                if raw_cached:
                    return dict(json.loads(raw_cached))
            except Exception:
                pass
        now_m = time.monotonic()
        with _DEMO_QUOTA_LOCK:
            hit = _DEMO_QUOTA_MEM.get(cache_key)
            if hit and hit[0] > now_m:
                return dict(hit[1])

    db = db if db is not None else get_mongo_db()
    total = 2
    duration_seconds = 600
    # Free demos are a lifetime allowance by default: each account gets
    # `total` demo interviews once, and they are never renewed.
    reset_policy = "lifetime"

    if db is not None:
        try:
            policy = db.platform_settings.find_one({"key": "entitlement_policy"})
            if policy:
                if not policy.get("is_free_quotas_enabled", True):
                    total = 0
                else:
                    total = max(0, int(policy.get("default_free_demo_count", 2) or 0))
                duration_seconds = max(60, int(policy.get("max_demo_duration_seconds", 600) or 600))
                reset_policy = str(policy.get("reset_policy") or "lifetime")

            org_id = user.get("org_id") or user.get("orgId")
            if org_id:
                org = db.organizations.find_one({"$or": [{"id": org_id}, {"_id": org_id}]})
                override = _quota_override_value((org or {}).get("free_quota_override"))
                if override:
                    total = 0 if not override["enabled"] else override["count"]

            override = _quota_override_value(user.get("free_quota_override"))
            if override:
                total = 0 if not override["enabled"] else override["count"]
        except Exception:
            pass

    used = 0
    if db is not None:
        uid = str(user.get("id") or user.get("_id") or "").strip()
        email = str(user.get("email") or "").strip().lower()
        owner_terms: list[dict] = []
        if uid:
            owner_terms.extend([
                {"candidate_id": uid}, {"userId": uid}, {"user_id": uid},
                {"recruiter_id": uid}, {"candidateId": uid},
            ])
        if email:
            owner_terms.extend([
                {"candidate_email": email}, {"recruiter_email": email},
                {"user_email": email}, {"email": email},
            ])
        # Only real demo interviews consume the lifetime allowance. Paid
        # practice sessions carry no demo marker and must not exhaust it.
        demo_terms = [demo_session_filter()]
        # Voided/expired demos restore quota; they must not keep consuming it.
        not_consuming = [
            {"status": {"$in": ["expired", "voided", "cancelled", "canceled", "terminated"]}},
            {"state": {"$in": ["EXPIRED", "VOIDED", "CANCELLED", "CANCELED", "TERMINATED"]}},
            {"completed_reason": "finished_with_zero_turns"},
            {"answered_turns": 0},
        ]
        if owner_terms:
            try:
                query = {
                    "$and": [
                        {"$or": owner_terms},
                        {"$or": demo_terms},
                        {"$nor": not_consuming},
                    ]
                }
                # Lifetime policy adds no period filter. If an operator ever
                # configures a reset window, legacy ISO-string and newer BSON
                # datetimes are both matched so the cut-off is exact.
                period_start = _quota_period_start(reset_policy)
                if period_start is not None:
                    query["$and"].append({
                        "$or": [
                            {"created_at": {"$gte": period_start}},
                            {"created_at": {"$gte": period_start.isoformat()}},
                        ]
                    })
                used = int(db.interview_sessions.count_documents(query))
            except Exception:
                used = 0

    used = max(0, min(used, total))
    remaining = max(0, total - used)
    result = {
        "totalAllowed": total,
        "completed": used,
        "remaining": remaining,
        "maxDurationSeconds": duration_seconds,
        # Backwards-compatible dashboard field names.
        "free_demos_total": total,
        "free_demos_used": used,
        "free_demos_remaining": remaining,
        "demo_duration_limit_minutes": duration_seconds // 60,
    }
    if cache_key and ttl > 0:
        with _DEMO_QUOTA_LOCK:
            if len(_DEMO_QUOTA_MEM) >= _DEMO_QUOTA_CACHE_MAX:
                _DEMO_QUOTA_MEM.pop(next(iter(_DEMO_QUOTA_MEM)), None)
            _DEMO_QUOTA_MEM[cache_key] = (time.monotonic() + ttl, dict(result))
        r = _get_quota_redis()
        if r is not None:
            try:
                r.setex(cache_key, int(max(1, ttl)), json.dumps(result))
            except Exception:
                pass
    return result


def settle_interview_billing_completion(session_id: str, session_doc: dict) -> float:
    """
    Atomically settle interview completion debit:
    - Deducts credits from wallet (or utilizes complimentary quota)
    - Records immutable ledger record in wallet_transactions
    - Prevents double-debit via atomic transaction check
    """
    if not session_id or not session_doc:
        return 0.0

    db = get_mongo_db()
    if db is None:
        return 0.0

    tx_id = f"tx-interview-{session_id}"  # full session id — no prefix collisions
    existing_tx = db.wallet_transactions.find_one({"$or": [{"id": tx_id}, {"sessionId": session_id}]})
    if existing_tx:
        return float(existing_tx.get("amountCredits") or 0.0)

    # Resolve target billable user
    target_user_id = str(
        session_doc.get("recruiter_id")
        or session_doc.get("userId")
        or session_doc.get("candidate_id")
        or ""
    ).strip()
    if not target_user_id:
        return 0.0

    role_name = session_doc.get("job_title") or session_doc.get("role_title") or "Technical Assessment"
    # Same definition as the quota counter: only demo-marked sessions are free.
    is_demo = is_demo_session(session_doc)

    # Service-delivery check: count actually answered turns. Zero turns = NO
    # service was delivered → void the session, charge ₹0, restore demo quota.
    answered = session_doc.get("answered_turns")
    if answered is None or not isinstance(answered, int):
        try:
            answered = len([
                turn for turn in (session_doc.get("history") or [])
                if isinstance(turn, dict)
                and not turn.get("is_clarification")
                and not turn.get("unscored")
                and not turn.get("is_timeout")
                and "no response" not in str(turn.get("answer") or "").casefold()
                and "time limit" not in str(turn.get("answer") or "").casefold()
            ])
        except Exception:
            answered = 0

    if (answered or 0) < 1:
        now_iso = datetime.now(timezone.utc).isoformat()
        db.wallet_transactions.update_one(
            {"id": tx_id},
            {"$set": {
                "id": tx_id,
                "userId": target_user_id,
                "sessionId": session_id,
                "txRef": f"TXN-VOID-{session_id[:8].upper()}",
                "entryType": "interview_void",
                "category": "DEMO" if is_demo else "OUT",
                "title": f"Session Voided: {role_name}",
                "reason": "No service delivered — 0 answered turns. No charge applied.",
                "amountCredits": 0.0,
                "amountInr": 0.0,
                "status": "VOIDED",
                "createdAt": now_iso
            }},
            upsert=True
        )
        # Demo quota is derived from session docs, so a voided (0-turn) demo
        # is restored automatically by the shared "not consuming" filter.
        return 0.0

    # Authoritative billing rate comes from the shared wallet contract.
    credits_per_minute = CANONICAL_WALLET_RATE["creditsPerMinute"]
    raw_dur = session_doc.get("duration_minutes") or session_doc.get("durationMinutes")
    try:
        duration_minutes = max(1, int(raw_dur)) if raw_dur else None
    except Exception:
        duration_minutes = None
    if duration_minutes is None:
        # Never fall back to a 30-minute default: derive the real length from
        # the session timestamps, and only then use the platform default.
        try:
            started_dt = datetime.fromisoformat(str(session_doc.get("started_at")).replace("Z", "+00:00"))
            ended_raw = session_doc.get("finished_at") or session_doc.get("completed_at") or session_doc.get("ended_at")
            ended_dt = datetime.fromisoformat(str(ended_raw).replace("Z", "+00:00")) if ended_raw else datetime.now(timezone.utc)
            if started_dt.tzinfo is None:
                started_dt = started_dt.replace(tzinfo=timezone.utc)
            if ended_dt.tzinfo is None:
                ended_dt = ended_dt.replace(tzinfo=timezone.utc)
            duration_minutes = max(1, math.ceil(max(0.0, (ended_dt - started_dt).total_seconds()) / 60.0))
        except Exception:
            duration_minutes = 10  # platform default interview length

    # Pro-rated actual engagement (min 2-minute floor, capped at session duration).
    billable_minutes = duration_minutes
    started = session_doc.get("started_at")
    if started:
        try:
            started_dt = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
            if started_dt.tzinfo is None:
                started_dt = started_dt.replace(tzinfo=timezone.utc)
            elapsed_sec = (datetime.now(timezone.utc) - started_dt).total_seconds()
            import math
            actual_minutes = max(2, math.ceil(max(0, elapsed_sec) / 60.0))
            billable_minutes = min(duration_minutes, actual_minutes)
        except Exception:
            billable_minutes = duration_minutes

    cost = 0.0 if is_demo else round(billable_minutes * credits_per_minute, 2)
    now_iso = datetime.now(timezone.utc).isoformat()

    ledger_doc = {
        "id": tx_id,
        "userId": target_user_id,
        "sessionId": session_id,
        "txRef": f"TXN-SETTLE-{session_id[:8].upper()}",
        "entryType": "free_demo" if is_demo else "interview_settlement",
        "category": "DEMO" if is_demo else "OUT",
        "title": f"Interview Settlement: {role_name}",
        "reason": "Complimentary Practice Session" if is_demo else f"Verified AI Screening Settlement ({cost:g} cr, {billable_minutes}m pro-rated)",
        "amountCredits": -cost,
        "amountInr": cost,
        "status": "COMPLETED",
        "createdAt": now_iso,
    }

    def _apply_settlement(session):
        kw = {"session": session} if session is not None else {}
        # Deduct wallet balance if non-demo
        if cost > 0:
            db.wallets.update_one(
                {"userId": target_user_id},
                {
                    "$inc": {"availableCredits": -cost, "consumedCredits": cost},
                    "$set": {"updated_at": now_iso}
                },
                upsert=True,
                **kw,
            )
        # Insert immutable transaction record
        db.wallet_transactions.update_one({"id": tx_id}, {"$set": dict(ledger_doc)}, upsert=True, **kw)

    try:
        with mongo_transaction(db) as session:
            _apply_settlement(session)
    except TransactionCommitError:
        logger.error("[Wallet] Settlement commit outcome unknown for %s; not retrying", session_id)
    except Exception as settle_err:
        logger.warning("[Wallet] Settlement transaction failed, retrying without: %s", settle_err)
        try:
            _apply_settlement(None)
        except Exception:
            pass
    try:
        _anomaly.note_debit(target_user_id, cost, str(session_id), is_demo=is_demo)
    except Exception:
        pass  # anomaly monitoring must never break billing
    invalidate_demo_quota_cache(
        user_id=target_user_id,
        email=session_doc.get("candidate_email") or session_doc.get("email"),
    )
    return cost
