"""Super Admin subpackage registering all domain route modules."""
from routes.super_admin.blueprint import super_admin_bp
from routes.super_admin import overview, ai_config, billing, cost, aptitude, governance, approvals, feature_flags, email_templates, audit  # noqa: F401

__all__ = ["super_admin_bp"]
