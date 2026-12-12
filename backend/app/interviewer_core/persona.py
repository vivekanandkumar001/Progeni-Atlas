"""Backward-compatible shim. Canonical home: `app.interview.core.persona`."""
from app.interview.core import persona as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
