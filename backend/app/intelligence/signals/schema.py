"""Telemetry → signal mapping (Phase 3 §5).

The intelligence layer does not re-measure spacecraft state; it consumes the
*same* flattened telemetry names the Phase 2 telemetry schema already defines
(``app.twin.telemetry.TELEMETRY_SCHEMA``). This module maps each measurement to a
subsystem and to a deterministic "criticality weight" used later by operational
prioritization. The mapping is the single source of truth so a metric can never
be silently attributed to two subsystems.

This is synthetic/engineering configuration, not flight configuration.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import SubsystemName


@dataclass(frozen=True)
class MetricSpec:
    """Deterministic definition of one telemetry metric."""

    metric: str
    subsystem: SubsystemName
    unit: str
    #: Low metric units-per-second used to derive an engineering rate envelope.
    expected_max_rate: float
    #: Subsystem criticality weight (0..1) for operational prioritization (§17).
    criticality: float


#: Canonical metric registry. Keys mirror ``TELEMETRY_SCHEMA`` exactly.
METRIC_SPECS: dict[str, MetricSpec] = {
    "orbit_altitude_m": MetricSpec("orbit_altitude_m", SubsystemName.ORBIT, "m", 1_000.0, 0.75),
    "orbit_phase_rad": MetricSpec("orbit_phase_rad", SubsystemName.ORBIT, "rad", 0.1, 0.30),
    "battery_soc": MetricSpec("battery_soc", SubsystemName.POWER, "-", 0.05, 1.00),
    "battery_energy_wh": MetricSpec("battery_energy_wh", SubsystemName.POWER, "Wh", 50.0, 0.85),
    "generation_w": MetricSpec("generation_w", SubsystemName.POWER, "W", 40.0, 0.90),
    "consumption_w": MetricSpec("consumption_w", SubsystemName.POWER, "W", 40.0, 0.70),
    "thermal_temperature_k": MetricSpec("thermal_temperature_k", SubsystemName.THERMAL, "K", 5.0, 0.95),
    "comms_latency_s": MetricSpec("comms_latency_s", SubsystemName.COMMUNICATION, "s", 0.5, 0.60),
    "payload_images_captured": MetricSpec("payload_images_captured", SubsystemName.PAYLOAD, "-", 10.0, 0.20),
}


def spec_for(metric: str) -> MetricSpec | None:
    """Return the metric spec, or ``None`` if the metric is not registered."""
    return METRIC_SPECS.get(metric)


def subsystem_for(metric: str) -> SubsystemName:
    """Return the subsystem owning ``metric`` (defaults to PAYLOAD if unknown)."""
    spec = METRIC_SPECS.get(metric)
    return spec.subsystem if spec else SubsystemName.PAYLOAD


def criticality_for(metric: str) -> float:
    """Return the deterministic criticality weight for ``metric`` (0..1)."""
    spec = METRIC_SPECS.get(metric)
    return spec.criticality if spec else 0.3


__all__ = ["METRIC_SPECS", "MetricSpec", "criticality_for", "spec_for", "subsystem_for"]
