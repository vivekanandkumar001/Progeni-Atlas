"""Backward-compatible shim. Canonical home: `app.aptitude.families`."""
from app.aptitude import families as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
