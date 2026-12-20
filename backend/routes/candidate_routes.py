"""Candidate Blueprint entry module (delegates to `routes.candidate`)."""
from routes.candidate import candidate_bp  # noqa: F401

__all__ = ["candidate_bp"]
