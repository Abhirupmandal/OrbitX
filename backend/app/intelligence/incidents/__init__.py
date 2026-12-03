"""Incident formation, deduplication, and escalation (Phase 3 §14–§16).

An *incident* groups related anomaly signals into one operational object. It is an
intelligence artefact: an incident's ``RESOLVED`` status refers only to the
intelligence layer and never means a spacecraft fault was autonomously fixed.

Deduplication prevents alert storms: repeated anomalies sharing a deterministic
``correlation_key`` update the *same* open incident rather than spawning new ones.
Escalation is deterministic (severity growth, new affected subsystem, strengthened
evidence) and records every reason.
"""

from app.intelligence.incidents import engine

__all__ = ["engine"]
