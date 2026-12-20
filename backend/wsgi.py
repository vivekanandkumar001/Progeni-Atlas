"""
Progeni Atlas — Production WSGI Entry Point
===========================================
Standard WSGI entry point for the Progeni Atlas Flask backend.

Usage:
    gunicorn wsgi:app
    gunicorn app:app
    python wsgi.py
"""
from __future__ import annotations

import os
import sys

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

_base_env = os.path.join(BASE_DIR, ".env")
if os.path.isfile(_base_env):
    load_dotenv(_base_env)
_root_env = os.path.abspath(os.path.join(BASE_DIR, "..", ".env"))
if os.path.isfile(_root_env):
    load_dotenv(_root_env)

if BASE_DIR in sys.path:
    sys.path.remove(BASE_DIR)
sys.path.insert(0, BASE_DIR)

from app import app  # noqa: E402

if __name__ == "__main__":
    _port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=_port, debug=False)
