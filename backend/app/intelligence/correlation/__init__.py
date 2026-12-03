"""Deterministic correlation (Phase 3 §12–§13).

Correlation answers *"are multiple signals related?"* by grouping anomaly signals
by temporal proximity (simulation-time anchors). It reports association only:
kinds are ``SIMULTANEOUS`` / ``NEAR_SIMULTANEOUS`` / ``REPEATED`` / ``ESCALATING``
/ ``FOLLOWED_BY`` — never "caused by".
"""

from app.intelligence.correlation import engine

__all__ = ["engine"]
