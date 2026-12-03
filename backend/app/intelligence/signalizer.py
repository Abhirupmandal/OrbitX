"""Telemetry → canonical signals (Phase 3 §5, §18).

The signalizer is a pure mapping: given a validated :class:`TelemetryRecord` it
produces one :class:`Signal` per measurement, preserving the source telemetry
identity (``telemetry_id`` / ``sequence``) and the deterministic simulation-time
anchor. It never drops a non-valid reading silently: the telemetry quality verdict
is carried onto the signal so the anomaly engine can classify a data-quality
problem instead of pretending it is spacecraft behaviour.

No wall-clock time is consulted; ``observed_at_s`` is the supplied simulation-time
anchor.
"""
from __future__ import annotations

import math

from app.domain.enums import StateProvenance, TelemetryQuality
from app.domain.telemetry import TelemetryRecord
from app.intelligence.models import Signal
from app.intelligence.signals import schema


def signalize_record(
    record: TelemetryRecord,
    *,
    observed_at_s: float,
    quality: TelemetryQuality = TelemetryQuality.VALID,
    new_id=None,
) -> list[Signal]:
    """Map one telemetry record to its canonical signals (deterministic order)."""
    factory = new_id
    signals: list[Signal] = []
    for metric in sorted(record.measurements):
        value = float(record.measurements[metric])
        # A non-finite reading (NaN/inf) is a *data-quality* problem, never spacecraft
        # behaviour (Phase 3 §18, §32). It is forced to INVALID regardless of the
        # caller's declared quality, so it can never become a physical anomaly.
        signal_quality = quality if math.isfinite(value) else TelemetryQuality.INVALID
        # Unknown metrics are still preserved as signals (nothing is hidden), but
        # they fall back to the schema default subsystem and are never thresholded.
        spec = schema.spec_for(metric)
        signals.append(
            Signal(
                signal_id=_new_id(factory),
                spacecraft_id=record.spacecraft_id,
                subsystem=spec.subsystem if spec else schema.subsystem_for(metric),
                metric=metric,
                value=value,
                unit=spec.unit if spec else "",
                timestamp=record.timestamp,
                quality=signal_quality,
                provenance=StateProvenance.OBSERVED,
                source="telemetry",
                telemetry_id=record.telemetry_id,
                sequence=record.sequence,
                observed_at_s=float(observed_at_s),
            )
        )
    return signals


def _new_id(factory) -> str:
    if callable(factory):
        return str(factory())
    from app.platform.ids import new_ulid

    return new_ulid()


__all__ = ["signalize_record"]
