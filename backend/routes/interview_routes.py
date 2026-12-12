"""Backward-compatible shim.

Canonical home: `app.interview.routes`. Existing imports
(`from routes.interview_routes import ...`) keep working unchanged.
"""
from app.interview import routes as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
