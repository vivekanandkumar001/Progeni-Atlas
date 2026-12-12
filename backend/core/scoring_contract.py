"""Backward-compatible shim.

Canonical home: `app.interviewer_core.scoring`. Existing imports
(`from core.scoring_contract import ...`) keep working unchanged.
"""
from app.interview.core import scoring as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
