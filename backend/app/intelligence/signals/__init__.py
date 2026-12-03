"""Signal processing: telemetry → canonical signals → features (Phase 3 §5–§8)."""

from app.intelligence.signals import baseline, features, schema, window

__all__ = ["baseline", "features", "schema", "window"]
