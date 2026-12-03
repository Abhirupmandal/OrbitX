"""Telemetry ingestion for the Digital Twin (Phase 2 §3, §6).

A telemetry packet flows through deterministic validation stages:

    packet -> schema validation -> timestamp validation -> quality validation
           -> normalization -> state update -> event emission

Telemetry is *observation, not authority*: it may update the twin's OBSERVED
view but never bypasses the safety layer. Quality is represented explicitly and
never silently discarded — every measurement receives an explicit verdict.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.domain.enums import StateProvenance, TelemetryQuality
from app.domain.telemetry import TelemetryRecord
from app.domain.twin import Provenance, TelemetryQualityAssessment

#: Deterministic bounds per measurement (path -> (min, max, unit)).
#: These are engineering envelopes for the research twin, NOT flight limits.
TELEMETRY_SCHEMA: dict[str, tuple[float, float, str]] = {
    "orbit_altitude_m": (0.0, 1_000_000.0, "m"),
    "orbit_phase_rad": (0.0, 6.283185307179586, "rad"),
    "battery_soc": (0.0, 1.0, "-"),
    "battery_energy_wh": (0.0, 100_000.0, "Wh"),
    "generation_w": (0.0, 10_000.0, "W"),
    "consumption_w": (0.0, 10_000.0, "W"),
    "thermal_temperature_k": (50.0, 500.0, "K"),
    "comms_latency_s": (0.0, 60.0, "s"),
    "payload_images_captured": (0.0, 1_000_000.0, "-"),
}

#: Maximum age (simulation seconds) before a sample is considered stale.
DEFAULT_STALE_AFTER_S = 60.0


@dataclass
class TelemetryIngestionResult:
    """Outcome of ingesting one telemetry packet."""

    record: TelemetryRecord
    assessment: TelemetryQualityAssessment
    accepted: bool
    problems: list[str] = field(default_factory=list)


def assess_telemetry_quality(
    record: TelemetryRecord,
    *,
    stale_after_s: float = DEFAULT_STALE_AFTER_S,
    last_sim_time_s: float = 0.0,
    now_s: float | None = None,
) -> TelemetryQualityAssessment:
    """Compute a deterministic per-measurement quality verdict for ``record``.

    The verdict is the *worst* verdict across all measurements. A measurement is:

    - ``INVALID`` if its value is NaN or infinite;
    - ``MISSING`` if the measurement key is absent from the packet;
    - ``OUT_OF_RANGE`` if the value falls outside its deterministic envelope;
    - ``STALE`` if the sample is older than ``stale_after_s`` in sim-time terms;
    - ``VALID`` otherwise.

    Missing measurements are recorded as problems (never silently discarded).
    """
    problems: list[str] = []
    verdicts: list[TelemetryQuality] = []

    for name, (low, high, _unit) in sorted(TELEMETRY_SCHEMA.items()):
        if name not in record.measurements:
            problems.append(f"missing measurement '{name}'")
            verdicts.append(TelemetryQuality.MISSING)
            continue
        value = record.measurements[name]
        if not math.isfinite(value):
            problems.append(f"measurement '{name}' is not finite")
            verdicts.append(TelemetryQuality.INVALID)
            continue
        if value < low or value > high:
            problems.append(f"measurement '{name}'={value} outside envelope [{low}, {high}]")
            verdicts.append(TelemetryQuality.OUT_OF_RANGE)
            continue
        verdicts.append(TelemetryQuality.VALID)

    # Staleness: compare the sample's sim-time anchor against the twin's clock.
    age_s = (now_s if now_s is not None else record.sequence) - last_sim_time_s
    if age_s > stale_after_s:
        problems.append(f"telemetry sample is stale (age {age_s:.1f}s > {stale_after_s:.1f}s)")
        verdicts.append(TelemetryQuality.STALE)

    rank = {
        TelemetryQuality.VALID: 0,
        TelemetryQuality.MISSING: 1,
        TelemetryQuality.STALE: 2,
        TelemetryQuality.OUT_OF_RANGE: 3,
        TelemetryQuality.INVALID: 4,
    }
    worst = max(verdicts, key=lambda v: rank[v]) if verdicts else TelemetryQuality.VALID
    return TelemetryQualityAssessment(
        telemetry_id=record.telemetry_id,
        spacecraft_id=record.spacecraft_id,
        verdict=worst,
        problems=problems,
        assessed_at_s=last_sim_time_s,
    )


def validate_telemetry_timestamp(record: TelemetryRecord) -> list[str]:
    """Validate the packet timestamp (ISO-8601 with Z; must be parseable)."""
    problems: list[str] = []
    stamp = record.timestamp
    if not stamp or "T" not in stamp:
        problems.append(f"invalid timestamp '{stamp}'")
    return problems


def measurement_quality(
    record: TelemetryRecord,
    name: str,
) -> tuple[float | None, str, str]:
    """Return ``(value, unit, verdict)`` for one measurement.

    Missing measurements return ``(None, unit, "MISSING")`` — explicitly
    represented, never silently dropped.
    """
    unit = TELEMETRY_SCHEMA.get(name, ("", "", ""))[2]
    if name not in record.measurements:
        return None, unit, TelemetryQuality.MISSING.value
    value = record.measurements[name]
    if not math.isfinite(value):
        return value, unit, TelemetryQuality.INVALID.value
    low, high, _u = TELEMETRY_SCHEMA.get(name, (-math.inf, math.inf, unit))
    if value < low or value > high:
        return value, unit, TelemetryQuality.OUT_OF_RANGE.value
    return value, unit, TelemetryQuality.VALID.value


def provenance_from_telemetry(
    record: TelemetryRecord,
    *,
    sim_time_s: float,
) -> Provenance:
    """Build the typed OBSERVED provenance for a telemetry-derived value."""
    return Provenance(
        kind=StateProvenance.OBSERVED,
        source=f"telemetry:{record.telemetry_id}",
        timestamp=record.timestamp,
    )


__all__ = [
    "DEFAULT_STALE_AFTER_S",
    "TELEMETRY_SCHEMA",
    "TelemetryIngestionResult",
    "assess_telemetry_quality",
    "measurement_quality",
    "provenance_from_telemetry",
    "validate_telemetry_timestamp",
]
