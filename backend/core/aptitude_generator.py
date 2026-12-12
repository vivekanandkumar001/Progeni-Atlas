"""Backward-compatible shim. Canonical home: `app.aptitude.generator`."""
from app.aptitude import generator as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
