"""Backward-compatible shim.

Canonical home: `app.interview.agent_routes`. Existing imports
(`from routes.agent_routes import agent_bp`) keep working unchanged.
"""
from app.interview import agent_routes as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})
