"""Backward-compatible shim.

Canonical home: `app.interview.worker`. Existing imports
(`import agent_worker`) keep working unchanged.
"""
from app.interview import worker as _impl

globals().update({name: value for name, value in vars(_impl).items() if not name.startswith("__")})

if __name__ == "__main__":  # pragma: no cover - process entry point
    _impl.main()
