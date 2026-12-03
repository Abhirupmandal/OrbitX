"""Structured logging with correlation identifiers.

Logs are emitted as single-line key=value records with a stable set of trace
identifiers so that a mission run can be reconstructed from logs alone. Secrets
and unrestricted model reasoning are never logged (see docs/SECURITY.md).
"""
from __future__ import annotations

import json
import logging
import sys
from typing import Any

_LOG_FORMAT_KEYS = (
    "mission_id",
    "task_id",
    "action_id",
    "event_id",
    "agent_id",
    "experiment_id",
    "span_id",
)


class JsonFormatter(logging.Formatter):
    """Minimal JSON log formatter (no third-party dependency)."""

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in _LOG_FORMAT_KEYS:
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, separators=(",", ":"))


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once, idempotently."""
    root = logging.getLogger()
    if getattr(root, "_orbitx_configured", False):
        root.setLevel(level.upper())
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.handlers = [handler]
    root.setLevel(level.upper())
    root._orbitx_configured = True  # type: ignore[attr-defined]


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger."""
    return logging.getLogger(name)
