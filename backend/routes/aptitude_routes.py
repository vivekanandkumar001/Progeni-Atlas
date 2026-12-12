"""Backward-compatible shim.

Canonical home: `app.aptitude.routes`. Existing imports
(`from routes.aptitude_routes import aptitude_bp`) keep working unchanged.
"""
from app.aptitude import routes as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
