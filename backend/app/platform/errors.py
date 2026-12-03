"""Structured error types.

Every failure path in ORBIT-X raises or returns a structured error with a stable
machine-readable ``code`` so callers and the API can reason about failures
without string matching.
"""
from __future__ import annotations

from typing import Any


class OrbitXError(Exception):
    """Base structured error."""

    code = "ORBITX_ERROR"

    def __init__(self, message: str, *, code: str | None = None, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class ConfigurationError(OrbitXError):
    """Invalid or missing configuration."""

    code = "CONFIG_ERROR"


class NotFoundError(OrbitXError):
    """Requested entity does not exist."""

    code = "NOT_FOUND"


class ValidationFailure(OrbitXError):
    """Structured validation failure (schema / constraint level)."""

    code = "VALIDATION_FAILED"


class ActionRejectedError(OrbitXError):
    """An action was rejected by the Execution Gate at a specific stage.

    ``stage`` names the rejecting stage: schema | permission | constraint |
    policy | simulation | verification | human_approval.
    """

    code = "ACTION_REJECTED"

    def __init__(self, message: str, *, stage: str, reason: str, details: dict[str, Any] | None = None):
        merged = dict(details or {})
        merged["stage"] = stage
        merged["reason"] = reason
        super().__init__(message, code=self.code, details=merged)
        self.stage = stage
        self.reason = reason


class ExecutionFailure(OrbitXError):
    """An approved action failed during execution."""

    code = "EXECUTION_FAILED"
