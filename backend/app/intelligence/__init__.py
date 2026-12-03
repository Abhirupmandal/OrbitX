"""Telemetry intelligence package (Phase 3).

Deterministic, statistical telemetry intelligence — the layer that transforms
validated telemetry into anomaly signals, correlations, incidents, and
operational alerts for later autonomous consumers.

Guiding principle (AGENTS.md §2, docs/PHASE_3.md):

    TELEMETRY -> SIGNAL PROCESSING -> ANOMALY DETECTION -> CORRELATION
              -> INCIDENT FORMATION -> OPERATIONAL INTELLIGENCE

This package contains **no** LLM, no meta-agent, no dynamic team formation and
no execution authority (Phase 3 §2, §33). It is read/analysis infrastructure:
an anomaly, an incident, or a priority can never execute a command.
"""
