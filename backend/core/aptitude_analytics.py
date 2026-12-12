"""Backward-compatible shim. Canonical home: `app.aptitude.analytics`."""
from app.aptitude import analytics as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
