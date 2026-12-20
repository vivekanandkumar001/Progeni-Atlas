"""
Progeni Atlas — Unified Application Package
===========================================
Exposes `create_app` and a lazily constructed `app` WSGI instance so `wsgi:app`,
`app:app`, and `api/index.py` import cleanly without dual-package hacks.
"""
from __future__ import annotations

import os
import sys

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)

from app.factory import create_app  # noqa: E402

_app_instance = None


def get_app():
    global _app_instance
    if _app_instance is None:
        _app_instance = create_app()
    return _app_instance


def __getattr__(name: str):
    if name == "app":
        return get_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["app", "create_app", "get_app"]
