"""Typed application configuration (12-factor style).

Environment variables are prefixed with ``ORBITX_`` (e.g. ``ORBITX_DATABASE_URL``)
and may also be read from a local ``.env`` file (git-ignored; see ``.env.example``).
"""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the ORBIT-X backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="ORBITX_",
        extra="ignore",
        case_sensitive=False,
    )

    env: str = "development"
    log_level: str = "INFO"

    # Persistence. Defaults to a local SQLite file so the backend runs with zero
    # external services. Set ORBITX_DATABASE_URL to a PostgreSQL URL to use
    # PostgreSQL (the production decision) on machines where it is available.
    database_url: str = "sqlite:///./orbitx.db"
    db_echo: bool = False

    # Safety thresholds (SI-ish normalized values). Single source of truth for the
    # initial spacecraft policies (see app/safety/policies.py).
    emergency_battery_soc: float = 0.15  # hard floor -> safe mode
    operational_battery_soc: float = 0.30  # floor for imaging/active operations
    human_approval_enabled: bool = True

    # Default simulation horizon/step for gate-embedded simulation.
    sim_default_horizon_s: float = 120.0
    sim_default_step_s: float = 10.0


@lru_cache
def get_settings() -> Settings:
    """Return the cached, resolved settings."""
    return Settings()
