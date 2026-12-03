"""FastAPI dependencies: the application container and database sessions.

The application container is a process-wide singleton built once (``lru_cache``)
so that request handling shares the same immutable tool/agent registries. A new
database session is opened per request and closed in ``finally``.
"""
from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy.orm import Session

from app.application.container import Application, build_application
from app.application.twin_service import TwinService
from app.platform.config import Settings
from app.platform.db import get_session_factory


@lru_cache(maxsize=1)
def get_application() -> Application:
    """Return the process-wide application container (built once)."""
    return build_application()


def get_twin_service() -> TwinService:
    """Return the process-wide deterministic twin service.

    The twin service is a long-lived, evolving state machine (Phase 2), so it is
    a singleton on the application container rather than a per-request object.
    """
    return get_application().twin_service


def get_app_settings() -> Settings:
    """Return the resolved settings for the running application."""
    return get_application().settings


def get_db() -> Iterator[Session]:
    """Yield a request-scoped database session.

    The session commits on success and rolls back on any exception, so handlers
    do not need to manage transactions themselves.
    """
    factory = get_session_factory(get_application().settings)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_application() -> None:
    """Clear the cached container (used by tests)."""
    get_application.cache_clear()
