"""HTTP API layer (FastAPI).

The API is a *read-mostly* surface over the deterministic backend. It never
invents state: every response is derived from authoritative backend state or
recorded events (see AGENTS.md §8, docs/FRONTEND_DESIGN.md). The API is the only
place where the application container is resolved for request handling.

Routers:

- ``health``     : liveness/readiness and version.
- ``scenarios``  : list and run deterministic scenarios (experiments).
- ``missions``   : mission records.
- ``agents``     : agent cards (deterministic dummy agents in Phase 1).
- ``tools``      : the tool catalog and JSON parameter schemas.
- ``simulation`` : run a prediction and dry-run (validate) an action.
- ``events``     : the append-only event log.
"""
from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"
