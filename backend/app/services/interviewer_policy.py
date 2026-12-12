"""Backward-compatible shim.

Canonical home: `app.interview.policy`. Existing imports
(`from app.services import interviewer_policy`) keep working unchanged.
"""
from app.interview import policy as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
