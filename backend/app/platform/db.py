"""Database engine/session management.

The schema is defined with SQLAlchemy 2.0 declarative mappings and created via
Alembic migrations (see ``backend/alembic``). The URL is configurable, defaulting
to local SQLite for zero-setup local development and tests; PostgreSQL is used
when ``ORBITX_DATABASE_URL`` points at one.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.platform.config import Settings, get_settings

_engine: Engine | None = None
_SessionFactory: sessionmaker[Session] | None = None


def _connect_args(url: str) -> dict[str, object]:
    if url.startswith("sqlite"):
        return {"check_same_thread": False}
    return {}


def get_engine(settings: Settings | None = None) -> Engine:
    """Return a process-wide engine for the configured database URL."""
    global _engine
    settings = settings or get_settings()
    if _engine is None:
        _engine = create_engine(
            settings.database_url,
            echo=settings.db_echo,
            future=True,
            connect_args=_connect_args(settings.database_url),
        )
    return _engine


def get_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    """Return a process-wide session factory."""
    global _SessionFactory
    if _SessionFactory is None:
        _SessionFactory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    return _SessionFactory


def reset_engine() -> None:
    """Dispose of the cached engine/session factory (used by tests)."""
    global _engine, _SessionFactory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionFactory = None


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope: commit on success, roll back on error."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
