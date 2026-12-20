"""Super Admin Blueprint entry module (delegates to `routes.super_admin`)."""
from routes.super_admin import super_admin_bp  # noqa: F401

__all__ = ["super_admin_bp"]
