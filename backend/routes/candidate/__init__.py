"""Candidate subpackage registering all domain route modules."""
from routes.candidate.blueprint import candidate_bp
from routes.candidate import dashboard_profile, practice, resume_skills, privacy  # noqa: F401

__all__ = ["candidate_bp"]
