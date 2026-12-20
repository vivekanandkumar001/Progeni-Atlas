"""Recruiter Blueprint entry module (delegates to `routes.recruiter`)."""
from routes.recruiter import recruiter_bp  # noqa: F401

__all__ = ["recruiter_bp"]
