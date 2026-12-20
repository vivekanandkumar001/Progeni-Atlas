"""Shared structured JSON logger configuration for web, agent, and worker services."""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone


class JsonLogFormatter(logging.Formatter):
    """Compact single-line JSON log formatter safe for Docker json-file driver."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self._service,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        for key in ("session_id", "user_id", "request_id", "event"):
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_json_logging(service: str, *, level: str | None = None) -> None:
    """Attach a root StreamHandler(stdout) emitting structured JSON logs."""
    raw_level = (level or os.environ.get("LOG_LEVEL") or "INFO").strip().upper()
    numeric_level = getattr(logging, raw_level, logging.INFO)
    root = logging.getLogger()
    root.setLevel(numeric_level)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter(service))
    root.handlers.clear()
    root.addHandler(handler)
