"""Shared pytest fixtures.

The database is isolated per-test via a SQLite in-memory engine, and the
``Application`` container is reset after each test so no mutable registries leak
between tests (reproducibility invariant).
"""
from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.container import Application, build_application
from app.platform import db
from app.platform.config import Settings
from app.platform.orm import Base

# In-memory SQLite with a shared cache so every session sees the same schema.
_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    future=True,
)
_SessionFactory = sessionmaker(bind=_engine, expire_on_commit=False)


@pytest.fixture()
def session() -> Iterator[Session]:
    """A per-test in-memory database session (schema created once)."""
    Base.metadata.create_all(_engine)
    s = _SessionFactory()
    try:
        yield s
    finally:
        s.close()
    Base.metadata.drop_all(_engine)


@pytest.fixture()
def app() -> Application:
    """A fresh application container for the test (registries reset)."""
    # Use the same in-memory settings the session fixture uses.
    return build_application()


@pytest.fixture(autouse=True)
def _reset_engine_cache() -> Iterator[None]:
    """Reset the global engine cache so tests never share state."""
    db.reset_engine()
    yield
    db.reset_engine()


@pytest.fixture()
def settings() -> Settings:
    return Settings(env="test", database_url="sqlite://", db_echo=False)
