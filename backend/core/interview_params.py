"""Backward-compatible shim.

Canonical home: `app.interviewer_core.params`. Existing imports
(`from core.interview_params import ...`) keep working unchanged.
"""
from app.interview.core import params as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
