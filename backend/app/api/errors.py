"""Structured error handling for the HTTP layer.

All ``OrbitXError`` subclasses carry a stable ``code`` and optional ``details``;
we translate them into a uniform JSON error envelope so clients never have to
parse free-form strings. Unknown errors fail closed with a generic 500 payload
(no stack traces or secrets are leaked to clients; see docs/SECURITY.md).
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.platform.errors import NotFoundError, OrbitXError, ValidationFailure
from app.platform.logging import get_logger

_log = get_logger("orbitx.api.errors")

_STATUS_BY_ERROR: dict[type[OrbitXError], int] = {
    NotFoundError: 404,
    ValidationFailure: 422,
}


def _envelope(code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def install_exception_handlers(app: FastAPI) -> None:
    """Register structured handlers on ``app``."""

    @app.exception_handler(OrbitXError)
    async def _handle_orbitx(_: Request, exc: OrbitXError) -> JSONResponse:
        status = next(
            (code for cls, code in _STATUS_BY_ERROR.items() if isinstance(exc, cls)),
            400,
        )
        return JSONResponse(status_code=status, content=_envelope(exc.code, str(exc), exc.details))

    @app.exception_handler(Exception)
    async def _handle_unexpected(_: Request, exc: Exception) -> JSONResponse:  # noqa: BLE001
        _log.exception("unhandled api error: %s", exc)
        return JSONResponse(
            status_code=500,
            content=_envelope("INTERNAL_ERROR", "an unexpected error occurred"),
        )
