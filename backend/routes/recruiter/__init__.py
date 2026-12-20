"""Recruiter subpackage registering all domain route modules."""
from routes.recruiter.blueprint import recruiter_bp
from routes.recruiter import jobs_scheduling, dossiers_rubrics, ats_integrations  # noqa: F401

__all__ = ["recruiter_bp"]
