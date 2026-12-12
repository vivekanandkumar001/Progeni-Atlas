"""Backward-compatible shim.

Canonical home: `app.interviewer_core.arc`. Existing imports
(`from core.interview_arc import ...`) keep working unchanged.
"""
from app.interview.core import arc as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
