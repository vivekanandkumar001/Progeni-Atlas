import os
import logging
import threading
import time
from core.http_utils import generic_500, safe_log_tag
from contextlib import contextmanager
import pymongo
from dotenv import load_dotenv
from core.packages import CANONICAL_PACKAGES

try:
    import certifi
    CERTIFI_CA = certifi.where()
except ImportError:
    CERTIFI_CA = None

# Load root .env file
root_env = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))
if os.path.exists(root_env):
    load_dotenv(root_env)
else:
    load_dotenv()

logger = logging.getLogger("progeni_atlas.db")

MONGO_URI = os.environ.get("MONGO_URI") or os.environ.get("MONGODB_URI") or "mongodb://localhost:27017/progeni_atlas"
MONGODB_DB_NAME = os.environ.get("MONGODB_DB_NAME") or "progeni_atlas"
QDRANT_URL = os.environ.get("QDRANT_URL")
QDRANT_API_KEY = os.environ.get("QDRANT_API_KEY")

_mongo_client = None

def get_mongo_client():
    global _mongo_client
    if _mongo_client is None:
        kwargs = {"serverSelectionTimeoutMS": 5000, "connectTimeoutMS": 2000, "socketTimeoutMS": 15000, "maxPoolSize": 50}
        use_tls = "mongodb+srv://" in MONGO_URI.lower() or "ssl=true" in MONGO_URI.lower() or "tls=true" in MONGO_URI.lower()
        if use_tls and CERTIFI_CA:
            kwargs["tlsCAFile"] = CERTIFI_CA
        _mongo_client = pymongo.MongoClient(MONGO_URI, **kwargs)
        logger.info(f"[MongoDB] Initialized MongoClient connection to {MONGO_URI.split('@')[-1] if '@' in MONGO_URI else MONGO_URI}")
    return _mongo_client

def get_mongo_db(db_name: str = None):
    client = get_mongo_client()
    name = db_name or MONGODB_DB_NAME
    return client[name]

# Package catalog extracted to core/packages.py and re-exported above.
_SCHEMA_VERSION = 10

def _safe_index(collection, keys, **kwargs):
    try:
        collection.create_index(keys, **kwargs)
    except Exception as idx_err:
        logger.warning(f"[MongoDB] Notice creating index {keys} on {collection.name}: {idx_err}")

def ensure_indexes(db):
    """Create the full index set (idempotent, per-index error isolation)."""
    # users
    _safe_index(db.users, "email", unique=True, sparse=True)
    _safe_index(db.users, "id", unique=True, sparse=True)
    # email_otps
    _safe_index(db.email_otps, [("email", pymongo.ASCENDING), ("purpose", pymongo.ASCENDING)])
    _safe_index(db.email_otps, "created_at")
    # TTL: OTP docs carry expires_at; Mongo reaps them automatically (industry
    # standard for ephemeral tokens) instead of growing the collection forever.
    _safe_index(db.email_otps, "expires_at", expireAfterSeconds=0)
    # interview_sessions
    _safe_index(db.interview_sessions, "id", unique=True, sparse=True)
    _safe_index(db.interview_sessions, "candidate_id")
    _safe_index(db.interview_sessions, "candidate_email")
    _safe_index(db.interview_sessions, "recruiter_id")
    _safe_index(db.interview_sessions, "recruiter_email")
    _safe_index(db.interview_sessions, [("userId", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.interview_sessions, [("user_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    # interview_invitations
    _safe_index(db.interview_invitations, "id", unique=True, sparse=True)
    _safe_index(db.interview_invitations, "session_id")
    _safe_index(db.interview_invitations, "candidate_id")
    _safe_index(db.interview_invitations, "candidate_email")
    # candidate_notifications
    _safe_index(db.candidate_notifications, "candidate_id")
    _safe_index(db.candidate_notifications, "candidate_email")
    _safe_index(db.candidate_notifications, "created_at")
    # Sparse + unique keeps retry dedupe without indexing documents missing a key.
    _safe_index(db.candidate_notifications, "dedupe_key", unique=True, sparse=True)
    _safe_index(db.candidate_notifications, [("candidate_id", pymongo.ASCENDING), ("is_read", pymongo.ASCENDING)])
    _safe_index(db.candidate_notifications, [("candidate_email", pymongo.ASCENDING), ("is_read", pymongo.ASCENDING)])
    _safe_index(db.candidate_notifications, [("candidate_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.candidate_notifications, [("candidate_email", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.candidate_notifications, [
        ("candidate_id", pymongo.ASCENDING), ("is_read", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING),
    ])
    # recruiter_notifications
    _safe_index(db.recruiter_notifications, "recruiter_id")
    _safe_index(db.recruiter_notifications, "recruiter_email")
    _safe_index(db.recruiter_notifications, "created_at")
    # organizations
    _safe_index(db.organizations, "id", unique=True, sparse=True)
    _safe_index(db.organizations, "slug", unique=True, sparse=True)
    # audit_logs
    _safe_index(db.audit_logs, "created_at")
    _safe_index(db.audit_logs, "action")
    # wallets + ledger (queried on every wallet page load)
    _safe_index(db.wallets, "userId")
    _safe_index(db.wallets, "orgId")
    _safe_index(db.wallet_transactions, [("userId", pymongo.ASCENDING), ("createdAt", pymongo.ASCENDING)])
    _safe_index(db.wallet_transactions, [("orgId", pymongo.ASCENDING), ("createdAt", pymongo.ASCENDING)])
    _safe_index(db.wallet_transactions, [("candidate_id", pymongo.ASCENDING), ("createdAt", pymongo.ASCENDING)])
    # packages catalog (public /api/packages reads)
    _safe_index(db.packages, "id")
    _safe_index(db.packages, "status")
    _safe_index(db.packages, "target_audience")
    # hot-path collections previously unindexed (v4)
    _safe_index(db.candidate_resumes, [("candidate_id", pymongo.ASCENDING), ("is_active", pymongo.ASCENDING), ("uploaded_at", pymongo.DESCENDING)])
    _safe_index(db.candidate_resumes, [("candidate_email", pymongo.ASCENDING), ("uploaded_at", pymongo.DESCENDING)])
    _safe_index(db.practice_sessions, [("userId", pymongo.ASCENDING), ("completedAt", pymongo.DESCENDING)])
    _safe_index(db.job_profiles, "recruiter_id")
    _safe_index(db.job_profiles, "recruiter_email")
    _safe_index(db.job_profiles, [("org_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.job_profiles, "created_at")
    _safe_index(db.aptitude_sessions, "candidateId")
    _safe_index(db.aptitude_sessions, "candidateEmail")
    _safe_index(db.aptitude_sessions, [("candidateId", pymongo.ASCENDING), ("startedAt", pymongo.DESCENDING)])
    _safe_index(db.aptitude_sessions, [("candidateId", pymongo.ASCENDING), ("status", pymongo.ASCENDING), ("completedAt", pymongo.DESCENDING)])
    _safe_index(db.aptitude_sessions, [("candidateEmail", pymongo.ASCENDING), ("status", pymongo.ASCENDING), ("completedAt", pymongo.DESCENDING)])
    _safe_index(db.aptitude_sessions, [("templateId", pymongo.ASCENDING), ("status", pymongo.ASCENDING), ("completedAt", pymongo.DESCENDING)])
    _safe_index(db.aptitude_sessions, [("templateId", pymongo.ASCENDING), ("scorecard.overallScore", pymongo.ASCENDING)])
    _safe_index(db.interview_sessions, [("candidate_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.interview_sessions, [("candidate_email", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.billing_accounts, "orgId")
    _safe_index(db.billing_accounts, "id")
    _safe_index(db.wallet_transactions, "sessionId")
    _safe_index(db.wallet_transactions, "id", unique=True, sparse=True)
    # One document per settings key: duplicates previously made reset_policy
    # non-deterministic (monthly vs lifetime).
    _safe_index(db.platform_settings, "key", unique=True, name="key_unique")
    _safe_index(db.interview_sessions, [("org_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.evaluation_rubrics, "id")
    _safe_index(db.evaluation_rubrics, "recruiter_id")
    _safe_index(db.evaluation_rubrics, "org_id")
    _safe_index(db.organization_invites, "email")
    _safe_index(db.organization_invites, "token", unique=True, sparse=True)
    _safe_index(db.organization_invites, "org_id")
    _safe_index(db.ats_integrations, "org_id", unique=True, sparse=True)
    _safe_index(db.ats_sync_logs, [("org_id", pymongo.ASCENDING), ("timestamp", pymongo.DESCENDING)])
    _safe_index(db.dossier_webhooks, "org_id", unique=True, sparse=True)
    _safe_index(db.webhook_dispatch_logs, [("org_id", pymongo.ASCENDING), ("timestamp", pymongo.DESCENDING)])
    _safe_index(db.hardware_diagnostics, "sessionId")
    _safe_index(db.lobby_checks, "sessionId")
    _safe_index(db.proctoring_events, [("session_id", pymongo.ASCENDING), ("timestamp", pymongo.ASCENDING)])
    _safe_index(db.proctoring_events, "created_at")
    _safe_index(db.interview_experience_events, [("session_id", pymongo.ASCENDING), ("ts_ms", pymongo.ASCENDING)])
    # Previously missing hot-path indexes (v8)
    _safe_index(db.interview_sessions, "session_id", sparse=True)
    _safe_index(db.interview_sessions, [("status", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.interview_sessions, [("status", pymongo.ASCENDING), ("updated_at", pymongo.DESCENDING)])
    _safe_index(db.aptitude_sessions, "sessionId", sparse=True)
    _safe_index(db.interview_agent_events, [("session_id", pymongo.ASCENDING), ("seq", pymongo.ASCENDING)])
    _safe_index(db.interview_agent_events, "ts")
    _safe_index(db.interview_agent_sessions, "session_id", unique=True, sparse=True)
    _safe_index(db.interview_agent_sessions, "updated_at")
    _safe_index(db.resume_vectors, [("org_id", pymongo.ASCENDING), ("is_active", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.resume_vectors, "candidate_id")
    _safe_index(db.rate_limits, "created_at", expireAfterSeconds=3600)
    _safe_index(db.revoked_tokens, "jti", unique=True, sparse=True)
    _safe_index(db.revoked_tokens, "expires_at", expireAfterSeconds=0)
    _safe_index(db.refresh_tokens, "token_hash", unique=True, sparse=True)
    _safe_index(db.refresh_tokens, "expires_at", expireAfterSeconds=0)
    _safe_index(db.platform_shadow_usage_events, [("created_at", pymongo.DESCENDING)])
    _safe_index(db.platform_shadow_usage_events, "session_id")
    _safe_index(db.platform_shadow_usage_events, "organization_id")
    # Previously missing hot-path indexes (v9):
    # billing/payments queried by order + UTR references (webhook + status polls)
    _safe_index(db.billing_orders, "order_id")
    _safe_index(db.billing_orders, "client_order_id")
    _safe_index(db.billing_orders, "razorpay_order_id")
    _safe_index(db.billing_orders, "utr")
    _safe_index(db.billing_orders, [("status", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
    _safe_index(db.billing_ledger, "txRef")
    _safe_index(db.billing_ledger, "paymentReference")
    _safe_index(db.billing_ledger, [("accountId", pymongo.ASCENDING), ("createdAt", pymongo.DESCENDING)])
    _safe_index(db.billing_invoices, "id")
    # platform catalogs / ops dashboards
    _safe_index(db.ai_provider_models, "id")
    _safe_index(db.ai_provider_models, "model")
    _safe_index(db.platform_infra_costs, "id")
    _safe_index(db.platform_infra_costs, "active")
    _safe_index(db.platform_llm_pricing, "id")
    _safe_index(db.platform_llm_pricing, [("call_type", pymongo.ASCENDING), ("active", pymongo.ASCENDING)])
    # aptitude bank / usage tracking
    _safe_index(db.aptitude_generated_bank, "section")
    _safe_index(db.aptitude_question_usage, "userId")
    _safe_index(db.aptitude_question_usage, "familyId")
    # admin approvals
    _safe_index(db.admin_approval_requests, "id")
    _safe_index(db.admin_approval_requests, "status")
    _safe_index(db.admin_approval_requests, "requested_by")
    # careers + privacy requests
    _safe_index(db.company_careers, "status")
    _safe_index(db.candidate_data_deletion_requests, "id")
    _safe_index(db.candidate_data_deletion_requests, "user_id")
    _safe_index(db.candidate_data_deletion_requests, "email")
    _safe_index(db.candidate_data_deletion_requests, "status")
    # v10: demo-quota owner lookup ($or branches that were unindexed)
    _safe_index(db.interview_sessions, "candidateId")
    _safe_index(db.interview_sessions, "user_email")
    _safe_index(db.interview_sessions, "email")
    # v10: authenticated /uploads ownership lookup by stored basename
    _safe_index(db.candidate_resumes, "file_basename")

    from datetime import datetime, timezone
    try:
        db["_meta"].update_one(
            {"_id": "schema_version"},
            {"$set": {"v": _SCHEMA_VERSION, "updated_at": datetime.now(timezone.utc).isoformat()}},
            upsert=True,
        )
    except Exception as meta_err:
        logger.warning(f"[MongoDB] Could not record schema version: {meta_err}")

def dedupe_user_emails(db):
    """One-time cleanup: collapse duplicate accounts sharing a normalized email."""
    from collections import defaultdict

    email_groups = defaultdict(list)
    for doc in db.users.find({}, {"_id": 1, "email": 1, "is_email_verified": 1, "created_at": 1}):
        em = (doc.get("email") or "").strip().lower()
        if em:
            email_groups[em].append(doc)

    for em, docs in email_groups.items():
        if len(docs) > 1:
            # Keep verified user first, then earliest created account
            docs.sort(key=lambda d: (not bool(d.get("is_email_verified")), str(d.get("created_at") or "")))
            keep_doc = docs[0]
            for dup in docs[1:]:
                db.users.delete_one({"_id": dup["_id"]})
                logger.info(f"[MongoDB] Removed duplicate account record for: {em} (kept primary verified: {keep_doc['_id']})")

def sync_canonical_packages(db):
    """One-time / ops sync of the canonical package catalog."""
    db.packages.delete_many({"name": {"$in": ["Starter Placement", "Growth Enterprise", "Global Enterprise Tier"]}})
    for cpkg in CANONICAL_PACKAGES:
        db.packages.update_one(
            {"id": cpkg["id"]},
            {"$set": cpkg},
            upsert=True,
        )
    logger.info("[MongoDB] Synced canonical industry-standard packages.")

def ensure_super_admin(db):
    """Idempotently ensure the platform super-admin exists.

    Steady state: one find_one, no writes, and no password hashing â€” hashing
    only happens when the admin document must actually be inserted.
    """
    admin_email = (
        os.environ.get("ADMIN_DEFAULT_EMAIL")
        or os.environ.get("SUPER_ADMIN_EMAIL")
        or "admin@progeni.live"
    ).strip().lower()
    if not admin_email:
        return

    from datetime import datetime, timezone

    existing_admin = db.users.find_one(
        {"email": admin_email},
        {"_id": 1, "role": 1, "status": 1, "is_email_verified": 1},
    )
    now_utc = datetime.now(timezone.utc)

    if not existing_admin:
        import uuid
        from core.security import hash_password

        default_pwd = os.environ.get("SUPER_ADMIN_PASSWORD") or os.environ.get("ADMIN_DEFAULT_PASSWORD")
        if not default_pwd:
            import secrets as _secrets
            default_pwd = _secrets.token_urlsafe(24)
            logger.warning("[MongoDB] SUPER_ADMIN_PASSWORD not set — seeding super_admin with a random one-time password (rotate via env).")
        pwd_hash = hash_password(default_pwd)
        db.users.insert_one({
            "id": str(uuid.uuid4()),
            "email": admin_email,
            "password_hash": pwd_hash,
            "full_name": "Progeni Atlas Administrator",
            "role": "super_admin",
            "status": "active",
            "is_email_verified": True,
            "created_at": now_utc,
            "updated_at": now_utc,
        })
        logger.info(f"[MongoDB] Seeded default super_admin account: {safe_log_tag(admin_email)}")
        return

    drifted = (
        existing_admin.get("role") != "super_admin"
        or str(existing_admin.get("status", "")).lower() != "active"
        or existing_admin.get("is_email_verified") is not True
    )
    if drifted:
        db.users.update_one(
            {"_id": existing_admin["_id"]},
            {"$set": {
                "role": "super_admin",
                "status": "active",
                "is_email_verified": True,
                "updated_at": now_utc,
            }},
        )

def init_mongo_db():
    """Light boot initializer (safe for serverless cold starts).

    Set DB_MIGRATE_ON_BOOT=true (or run scripts/migrate_db.py) to perform the
    heavy one-time migrations (user dedup + canonical package sync) at boot.
    """
    try:
        db = get_mongo_db()
        if db is None:
            logger.warning("[MongoDB] Database connection unavailable during init_mongo_db.")
            return False

        # 1) Cheap admin ensure (1 read; writes only on drift)
        try:
            ensure_super_admin(db)
        except Exception as admin_err:
            logger.warning(f"[MongoDB] Super-admin ensure note: {admin_err}")

        # 1b) Seed the manual LLM rate card (insert-if-absent; never overwrites admin edits)
        try:
            from core.shadow_metering import ensure_pricing_seeded
            ensure_pricing_seeded(db)
        except Exception as pricing_err:
            logger.warning(f"[MongoDB] Pricing seed note: {pricing_err}")

        # 1c) Seed the infra inventory (insert-if-absent; never overwrites admin edits)
        try:
            from core.cost_model import ensure_infra_seeded
            ensure_infra_seeded(db)
        except Exception as infra_err:
            logger.warning(f"[MongoDB] Infra seed note: {infra_err}")

        # 2) Index creation only when the stored schema version is stale
        try:
            if os.environ.get("DB_CREATE_INDEXES", "true").lower() not in ("0", "false", "no"):
                meta = db["_meta"].find_one({"_id": "schema_version"}, {"v": 1})
                if not meta or meta.get("v") != _SCHEMA_VERSION:
                    ensure_indexes(db)
                    logger.info("[MongoDB] Index set ensured (schema version %s).", _SCHEMA_VERSION)
        except Exception as idx_err:
            logger.warning(f"[MongoDB] Index ensure note: {idx_err}")

        # 3) Heavy one-time migrations â€” opt-in only
        if os.environ.get("DB_MIGRATE_ON_BOOT", "false").lower() in ("1", "true", "yes"):
            try:
                dedupe_user_emails(db)
            except Exception as dedup_err:
                logger.warning(f"[MongoDB] Deduplication check note: {dedup_err}")
            try:
                sync_canonical_packages(db)
            except Exception as pkg_err:
                logger.warning(f"[MongoDB] Package sync note: {pkg_err}")

        logger.info("[MongoDB] Database initialized (light boot).")
        return True
    except Exception as e:
        logger.warning(f"[MongoDB] Warning initializing MongoDB: {e}")
        return False

# Primary database accessor
get_db = get_mongo_db

@contextmanager
def get_db_connection():
    """Context manager yielding the MongoDB database instance for backwards compatibility."""
    yield get_mongo_db()


class TransactionCommitError(RuntimeError):
    """Raised when a multi-document transaction could not be committed.

    The outcome is UNKNOWN at this point, so callers must never blindly retry
    money-moving operations after this error.
    """


# One probe per MongoClient: transactions need a replica set / mongos.
_TX_CAPABLE: dict[int, bool] = {}


def _supports_transactions(db) -> bool:
    client = getattr(db, "client", None)
    if client is None or not hasattr(client, "start_session"):
        return False
    key = id(client)
    if key in _TX_CAPABLE:
        return _TX_CAPABLE[key]
    ok = False
    session = None
    try:
        session = client.start_session()
        session.start_transaction()
        # ping validates that the server actually accepts transaction numbers
        # (standalone mongod rejects them here instead of failing mid-work).
        client.admin.command("ping", session=session)
        session.commit_transaction()
        ok = True
    except Exception as tx_err:
        logger.info("[MongoDB] Transactions unavailable, single-document ops only: %s", tx_err)
        if session is not None and getattr(session, "in_transaction", False):
            try:
                session.abort_transaction()
            except Exception:
                pass
    finally:
        if session is not None:
            try:
                session.end_session()
            except Exception:
                pass
    _TX_CAPABLE[key] = ok
    return ok


@contextmanager
def mongo_transaction(db=None):
    """Best-effort multi-document transaction (Atlas replica set / mongos).

    Yields a pymongo ``ClientSession`` when the deployment supports
    transactions, otherwise ``None``. Callers must only pass
    ``session=session`` to operations when a session is yielded, so standalone
    installs and test doubles keep working exactly as before.

    Body exceptions abort the transaction and are re-raised (safe to retry,
    nothing was committed). Commit failures raise :class:`TransactionCommitError`
    because the outcome is unknown and retrying could double-apply writes.
    """
    db = db if db is not None else get_mongo_db()
    session = None
    if db is not None and _supports_transactions(db):
        try:
            session = db.client.start_session()
            session.start_transaction()
        except Exception as tx_err:
            logger.warning("[MongoDB] Could not start transaction, running without it: %s", tx_err)
            session = None

    if session is None:
        yield None
        return

    try:
        yield session
    except Exception:
        if getattr(session, "in_transaction", False):
            try:
                session.abort_transaction()
            except Exception:
                pass
        raise
    else:
        try:
            session.commit_transaction()
        except Exception as commit_err:
            if getattr(session, "in_transaction", False):
                try:
                    session.abort_transaction()
                except Exception:
                    pass
            raise TransactionCommitError(
                f"MongoDB transaction commit failed: {type(commit_err).__name__}"
            ) from commit_err
    finally:
        try:
            session.end_session()
        except Exception:
            pass

def check_postgres_connection() -> dict:
    return {"status": "disabled", "message": "PostgreSQL removed completely. Active storage: MongoDB."}

def check_mongo_connection() -> dict:
    if not MONGO_URI:
        return {"status": "disabled", "error": "MONGO_URI environment variable is missing"}
    try:
        client = get_mongo_client()
        info = client.admin.command("ping")
        return {"status": "connected", "ping": info}
    except Exception as e:
        logger.error(f"MongoDB connection failed: {e}")
        return {"status": "error", "error": generic_500(e)}

_qdrant_client = None
_qdrant_lock = threading.Lock()


def _get_qdrant_client():
    global _qdrant_client
    if _qdrant_client is not None:
        return _qdrant_client
    with _qdrant_lock:
        if _qdrant_client is None:
            from qdrant_client import QdrantClient

            if QDRANT_URL:
                _qdrant_client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY, timeout=3)
            else:
                _qdrant_client = QdrantClient(
                    host=os.environ.get("QDRANT_HOST", "localhost"),
                    port=int(os.environ.get("QDRANT_PORT", "6333")),
                    timeout=3,
                )
        return _qdrant_client


def _reset_qdrant_client() -> None:
    """Drop the pooled client so the next attempt opens fresh connections."""
    global _qdrant_client
    with _qdrant_lock:
        client, _qdrant_client = _qdrant_client, None
    if client is not None:
        try:
            client.close()
        except Exception:
            pass


def check_qdrant_connection() -> dict:
    """Health probe with one fresh-connection retry.

    A keep-alive connection the remote closed after idleness fails once with a
    connection reset; rebuilding the client and retrying separates that
    transient blip from Qdrant actually being down.
    """
    last_error: Exception | None = None
    for _attempt in range(2):
        started = time.monotonic()
        try:
            client = _get_qdrant_client()
            colls = client.get_collections()
            return {"status": "connected", "collections": [c.name for c in colls.collections]}
        except Exception as exc:
            last_error = exc
            elapsed = time.monotonic() - started
            _reset_qdrant_client()
            # A stale pooled connection fails FAST (reset). A slow failure is a
            # timeout: Qdrant is unreachable, so retrying only doubles the wait
            # on the health probe.
            if elapsed >= 2.0:
                break
    # Dependency health is not a 500: one concise warning (no traceback) and a
    # short, non-sensitive message instead of generic_500's logged stack.
    logger.warning("Qdrant connection check failed after retry: %s", type(last_error).__name__)
    return {"status": "mock_fallback", "error": f"qdrant unreachable ({type(last_error).__name__})"}
