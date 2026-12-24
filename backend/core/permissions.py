"""Granular permission layer for privileged platform operations.

One registry defines every privileged capability; a route rule maps each
super-admin API request to exactly one permission; role defaults plus per-user
grant/deny overrides decide whether the caller may perform it.

Design constraints
------------------
* ``super_admin`` keeps full access by default (wildcard expanded to the whole
  registry) so existing behaviour is unchanged unless an override denies it.
* Other roles receive nothing until an explicit mapping exists in the
  ``role_permissions`` collection - delegation is opt-in, never automatic.
* Enforcement is central (``require_super_admin``), so no route can forget it.
"""
from __future__ import annotations

import re
import threading
import time

from flask import request

# module -> {permission: human label}
PERMISSION_REGISTRY: dict[str, dict[str, str]] = {
    "operations": {
        "operations.overview.view": "View platform overview",
        "operations.organizations.view": "View organizations",
        "operations.organizations.manage": "Create/edit/suspend organizations",
        "operations.users.view": "View users",
        "operations.users.manage": "Create/suspend/delete users and manage permissions",
        "operations.users.role": "Change user roles",
        "operations.roles.view": "View roles and permissions",
        "operations.interviews.view": "View interviews",
        "operations.interviews.manage": "Override interview status",
        "operations.aptitude.view": "View aptitude control plane",
        "operations.aptitude.manage": "Manage aptitude items and generation",
        "operations.careers.view": "View company careers",
        "operations.careers.manage": "Create/edit/delete company careers",
    },
    "packages": {
        "packages.packages.view": "View packages",
        "packages.packages.manage": "Create/publish/delete packages",
        "packages.quotas.view": "View free-quota policy",
        "packages.quotas.manage": "Edit free-quota policy and overrides",
    },
    "platform": {
        "platform.ai_config.view": "View AI provider configuration",
        "platform.ai_config.manage": "Change AI providers, models and keys",
        "platform.catalog.view": "View skills/practice catalog",
        "platform.catalog.manage": "Edit skills/practice catalog",
        "platform.billing.view": "View billing and ledger",
        "platform.billing.manage": "Move money (recharge/grant/refund/adjust/reconcile/pricing)",
        "platform.cost.view": "View cost and spend analytics",
        "platform.cost.manage": "Edit rate cards, infra costs and cost assumptions",
        "platform.usage.view": "View usage analytics",
        "platform.health.view": "View system health",
        "platform.settings.view": "View platform settings",
        "platform.settings.manage": "Change platform settings (maintenance, rate limits, proctoring)",
    },
    "governance": {
        "governance.audit.view": "View audit logs",
        "governance.audit.manage": "Roll back supported audited actions (compensating action, audited)",
        "governance.data.view": "View privacy/quality data (retention, deletion requests, calibration, NPS, bias audit)",
        "governance.data.manage": "Run retention, fulfill deletions, rate transcripts",
        "governance.support.view": "View support surfaces",
        "governance.support.manage": "Act on support incidents",
    },
}

ALL_PERMISSIONS: frozenset[str] = frozenset(
    perm for module in PERMISSION_REGISTRY.values() for perm in module
)

# Role defaults. Only super_admin has access today; every other role must be
# granted explicitly through the role_permissions collection.
DEFAULT_ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "super_admin": ALL_PERMISSIONS,
    "admin": frozenset(),
    "org_admin": frozenset(),
    "hr": frozenset(),
    "recruiter": frozenset(),
    "candidate": frozenset(),
}

# Ordered: first match wins. Values are permission bases; the HTTP method picks
# the .view (safe methods) or .manage suffix.
_ROUTE_RULES: list[tuple[str, str]] = [
    (r"^/api/super-admin$", "operations.overview"),
    (r"^/api/super-admin/overview$", "operations.overview"),
    (r"^/api/super-admin/system-health$", "platform.health"),
    (r"^/api/super-admin/organizations", "operations.organizations"),
    (r"^/api/super-admin/users/[^/]+/role$", "operations.users.role"),
    (r"^/api/super-admin/users", "operations.users"),
    (r"^/api/super-admin/permissions$", "operations.roles"),
    (r"^/api/super-admin/interviews", "operations.interviews"),
    (r"^/api/super-admin/aptitude", "operations.aptitude"),
    (r"^/api/super-admin/careers", "operations.careers"),
    (r"^/api/super-admin/packages", "packages.packages"),
    (r"^/api/super-admin/(entitlement-policy|organization-entitlements)", "packages.quotas"),
    (r"^/api/super-admin/ai-config", "platform.ai_config"),
    (r"^/api/super-admin/catalog", "platform.catalog"),
    (r"^/api/super-admin/billing", "platform.billing"),
    (r"^/api/super-admin/(cost-overview|cost-estimate|cost-assumptions|infra-costs|pricing|llm-eval)", "platform.cost"),
    (r"^/api/super-admin/usage$", "platform.usage"),
    (r"^/api/super-admin/settings", "platform.settings"),
    (r"^/api/super-admin/feature-flags", "platform.settings"),
    (r"^/api/super-admin/email-templates", "platform.settings"),
    (r"^/api/super-admin/audit-logs", "governance.audit"),
    (r"^/api/super-admin/approvals", "governance.support"),
    (r"^/api/super-admin/(data-governance|data-deletion-requests|transcript-ratings|calibration|nps|dossiers|ll144|problems)", "governance.data"),
    (r"^/api/super-admin/(support|security-alerts)", "governance.support"),
]

_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

_role_cache: dict[str, tuple[float, frozenset[str]]] = {}
_overrides_cache: dict[str, tuple[float, dict]] = {}
_role_cache_lock = threading.Lock()
_ROLE_CACHE_TTL_SECONDS = 30


def permission_for_request(path: str, method: str) -> str | None:
    """Map an API request to the single permission that governs it."""
    clean_path = str(path or "").rstrip("/") or "/"
    for pattern, base in _ROUTE_RULES:
        if re.match(pattern, clean_path):
            candidate = f"{base}.{'view' if method.upper() in _SAFE_METHODS else 'manage'}"
            if candidate in ALL_PERMISSIONS:
                return candidate
            if base in ALL_PERMISSIONS:
                return base
            return candidate
    return None


def _role_permissions(db, role: str) -> frozenset[str]:
    role = (role or "").strip().lower()
    now = time.time()
    with _role_cache_lock:
        cached = _role_cache.get(role)
        if cached and now - cached[0] < _ROLE_CACHE_TTL_SECONDS:
            return cached[1]

    perms = DEFAULT_ROLE_PERMISSIONS.get(role, frozenset())
    if db is not None:
        try:
            doc = db.role_permissions.find_one({"role": role})
            if doc and isinstance(doc.get("permissions"), list):
                perms = frozenset(p for p in doc["permissions"] if p in ALL_PERMISSIONS)
        except Exception:
            pass

    with _role_cache_lock:
        _role_cache[role] = (now, perms)
    return perms


def invalidate_role_cache() -> None:
    with _role_cache_lock:
        _role_cache.clear()
        _overrides_cache.clear()


def user_overrides(db, user: dict) -> dict:
    """Per-user grants/denies stored in user_permission_overrides (30s cache)."""
    empty = {"grants": frozenset(), "denies": frozenset()}
    if db is None or not user:
        return empty
    uid = str(user.get("id") or user.get("_id") or "")
    if not uid:
        return empty
    now = time.time()
    with _role_cache_lock:
        cached = _overrides_cache.get(uid)
        if cached and now - cached[0] < _ROLE_CACHE_TTL_SECONDS:
            return cached[1]
    try:
        doc = db.user_permission_overrides.find_one({"user_id": uid}) or {}
    except Exception:
        doc = {}
    result = {
        "grants": frozenset(p for p in (doc.get("grants") or []) if p in ALL_PERMISSIONS),
        "denies": frozenset(p for p in (doc.get("denies") or []) if p in ALL_PERMISSIONS),
    }
    with _role_cache_lock:
        _overrides_cache[uid] = (now, result)
    return result


def effective_permissions(db, user: dict) -> frozenset[str]:
    """Role permissions + grants - denies."""
    role = str((user or {}).get("role") or "").strip().lower()
    overrides = user_overrides(db, user)
    return frozenset((_role_permissions(db, role) | overrides["grants"]) - overrides["denies"])


def has_permission(db, user: dict, permission: str) -> bool:
    if not permission:
        return True
    return permission in effective_permissions(db, user)


def has_permission_for_request(db, user: dict) -> bool:
    """Central gate used by ``require_super_admin`` for the current request."""
    role = str((user or {}).get("role") or "").strip().lower()
    permission = permission_for_request(request.path, request.method)
    if permission is None:
        # Unmapped endpoints stay restricted to the platform super_admin.
        return role == "super_admin"
    return has_permission(db, user, permission)


def registry_payload() -> list[dict]:
    return [
        {
            "module": module,
            "permissions": [{"key": key, "label": label} for key, label in perms.items()],
        }
        for module, perms in PERMISSION_REGISTRY.items()
    ]


def role_permissions_snapshot(db) -> dict[str, list[str]]:
    return {role: sorted(_role_permissions(db, role)) for role in DEFAULT_ROLE_PERMISSIONS}
