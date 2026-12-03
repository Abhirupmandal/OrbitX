"""Canonical spacecraft state models (docs/DATA_MODEL.md §2.3–2.9).

Phase 1 keeps these intentionally simple. Values are deterministic simulation
outputs. Attitude uses a scalar-first Hamiltonian quaternion, and all physical
quantities are SI (or clearly named normalized fractions).
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import (
    HealthStatus,
    LinkStatus,
    OperatingMode,
    OrbitRegime,
    PayloadMode,
    PowerMode,
    TargetStatus,
    ThermalStatus,
)


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class OrbitState(_Base):
    """Simplified orbit state. ``phase_rad`` drives visibility geometry.

    This is deliberately *not* high-fidelity astrodynamics. It is a deterministic
    kinematic model sufficient to drive mission logic and tests.
    """

    regime: OrbitRegime = OrbitRegime.LEO
    altitude_m: float = Field(gt=0, description="Approximate circular altitude above surface, meters.")
    inclination_rad: float = Field(ge=0, le=3.14159265358979)
    period_s: float = Field(gt=0, description="Orbital period, seconds.")
    phase_rad: float = Field(ge=0, le=6.283185307179586, default=0.0)
    epoch_s: float = Field(ge=0, description="Simulation time of this element, seconds.")


class AttitudeState(_Base):
    """Attitude representation suitable for later quaternion-based control.

    ``q`` is scalar-first ``[q0, q1, q2, q3]``; ``pointing_target`` names what the
    spacecraft is nominally pointed at (e.g. "nadir", "target:T1").
    """

    q: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)
    omega_rad_s: tuple[float, float, float] = (0.0, 0.0, 0.0)
    pointing_target: str = "nadir"
    valid: bool = True

    @field_validator("q")
    @classmethod
    def _check_quaternion(cls, value: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        norm = sum(component * component for component in value) ** 0.5
        if norm < 1e-9:
            raise ValueError("quaternion must be non-zero")
        return value


class PowerState(_Base):
    """Power subsystem state.

    ``nominal_generation_w`` is the solar-array capability in full sunlight and
    is a fixed property of the vehicle. ``generation_w`` is the *effective*
    instantaneous generation (0 W while in eclipse). Keeping both avoids the
    common modelling bug where an eclipse zeroes out the array capability.
    """

    battery_soc: float = Field(ge=0.0, le=1.0, description="State of charge, 0..1.")
    battery_capacity_wh: float = Field(gt=0)
    battery_energy_wh: float = Field(ge=0)
    nominal_generation_w: float = Field(ge=0, default=120.0, description="Array output in sunlight.")
    generation_w: float = Field(ge=0, description="Effective generation, 0 W in eclipse.")
    consumption_w: float = Field(ge=0)
    eclipse: bool = False
    power_mode: PowerMode = PowerMode.NOMINAL


class ThermalState(_Base):
    """Lumped thermal state."""

    temperature_k: float = Field(gt=0)
    limit_k: float = Field(gt=0)
    status: ThermalStatus = ThermalStatus.NOMINAL


class CommunicationState(_Base):
    """Simplified communications state."""

    link_status: LinkStatus = LinkStatus.UP
    bandwidth_bps: float = Field(ge=0)
    latency_s: float = Field(ge=0)
    packet_loss: float = Field(ge=0.0, le=1.0, default=0.0)


class PayloadState(_Base):
    """Payload / imaging state."""

    payload_id: str = "PL-1"
    mode: PayloadMode = PayloadMode.READY
    target_id: str | None = None
    target_status: TargetStatus = TargetStatus.UNKNOWN
    imaging_capable: bool = True
    images_captured: int = Field(ge=0, default=0)


class SpacecraftState(_Base):
    """Full authoritative spacecraft state snapshot."""

    spacecraft_id: str
    timestamp: str = Field(description="ISO-8601 UTC timestamp.")
    sim_time_s: float = Field(ge=0, default=0.0, description="Deterministic simulation clock, seconds.")
    orbit: OrbitState
    attitude: AttitudeState
    power: PowerState
    thermal: ThermalState
    comms: CommunicationState
    payload: PayloadState
    mode: OperatingMode = OperatingMode.NOMINAL
    health: HealthStatus = HealthStatus.HEALTHY

    def clone(self) -> "SpacecraftState":
        """Return a deep copy. Used to guarantee simulation never mutates the original."""
        return self.model_copy(deep=True)
