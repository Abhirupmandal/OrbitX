"""Deterministic scenario definitions (docs/ROADMAP.md M1, Phase 1 §16).

Each scenario is a pure function: ``(settings) -> ScenarioSeed``. The initial
states below are synthetic and explicitly labelled ``SIMULATED``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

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
from app.domain.spacecraft import (
    AttitudeState,
    CommunicationState,
    OrbitState,
    PayloadState,
    PowerState,
    SpacecraftState,
    ThermalState,
)
from app.platform.events import utc_now_iso
from app.simulation import physics


def _base_spacecraft(
    *,
    spacecraft_id: str,
    phase_rad: float,
    battery_soc: float,
    mode: OperatingMode = OperatingMode.NOMINAL,
    temp_k: float = 290.0,
) -> SpacecraftState:
    """Build a canonical Phase 1 spacecraft initial state (synthetic)."""
    altitude_m = 600_000.0
    period_s = physics.circular_period_s(altitude_m)
    capacity_wh = 1_000.0
    return SpacecraftState(
        spacecraft_id=spacecraft_id,
        timestamp=utc_now_iso(),
        sim_time_s=0.0,
        orbit=OrbitState(
            regime=OrbitRegime.LEO,
            altitude_m=altitude_m,
            inclination_rad=math.radians(51.6),
            period_s=period_s,
            phase_rad=phase_rad,
            epoch_s=0.0,
        ),
        attitude=AttitudeState(
            q=(1.0, 0.0, 0.0, 0.0),
            omega_rad_s=(0.0, 0.0, 0.0),
            pointing_target="nadir",
            valid=True,
        ),
        power=PowerState(
            battery_soc=battery_soc,
            battery_capacity_wh=capacity_wh,
            battery_energy_wh=battery_soc * capacity_wh,
            nominal_generation_w=120.0,
            generation_w=120.0,
            consumption_w=60.0,
            eclipse=False,
            power_mode=PowerMode.NOMINAL,
        ),
        thermal=ThermalState(temperature_k=temp_k, limit_k=330.0, status=ThermalStatus.NOMINAL),
        comms=CommunicationState(link_status=LinkStatus.UP, bandwidth_bps=1e6, latency_s=0.3, packet_loss=0.0),
        payload=PayloadState(
            payload_id="PL-1",
            mode=PayloadMode.READY,
            target_id=None,
            target_status=TargetStatus.UNKNOWN,
            imaging_capable=True,
            images_captured=0,
        ),
        mode=mode,
        health=HealthStatus.HEALTHY,
    )


@dataclass
class ScenarioSeed:
    """Everything needed to run one scenario deterministically."""

    scenario_name: str
    mission_type: str
    objective: str
    target_id: str | None
    spacecraft: SpacecraftState
    mission_battery_floor: float = 0.30
    human_approval_enabled: bool = False
    faults: list = field(default_factory=list)
    context: dict = field(default_factory=dict)
    seed: int | None = None


def nominal_observation_seed() -> ScenarioSeed:
    """OBSERVE_TARGET with target T1 inside its visibility window.

    T1's window half-angle is 35 deg. A phase of 5 deg keeps the target visible
    for the whole mission, and a fresh battery keeps every gate stage passing, so
    the expected outcome is: point -> capture -> MISSION_COMPLETED.
    """
    sc = _base_spacecraft(spacecraft_id="SC-1", phase_rad=math.radians(5.0), battery_soc=0.85)
    return ScenarioSeed(
        scenario_name="nominal_observation",
        mission_type="OBSERVE_TARGET",
        objective="Capture an image of target T1",
        target_id="T1",
        spacecraft=sc,
        mission_battery_floor=0.30,
        human_approval_enabled=False,
        faults=[],
        context={"target_id": "T1", "initial_images_captured": 0},
        seed=42,
    )


def low_battery_observation_seed() -> ScenarioSeed:
    """OBSERVE_TARGET with a battery below the operational (but above emergency) floor.

    battery_soc = 0.25 is below the 0.30 operational floor and above the 0.15
    emergency floor. The proposal passes schema+permission+constraint but the
    battery-floor policy rejects the state-changing action, and the mission fails
    to complete. This demonstrates a deterministic safety policy working and is
    NOT a safe-mode trip (that is what ``fault_recovery`` covers).
    """
    sc = _base_spacecraft(spacecraft_id="SC-1", phase_rad=math.radians(5.0), battery_soc=0.25)
    return ScenarioSeed(
        scenario_name="low_battery_observation",
        mission_type="OBSERVE_TARGET",
        objective="Capture an image of target T1 with a low battery",
        target_id="T1",
        spacecraft=sc,
        mission_battery_floor=0.30,
        human_approval_enabled=False,
        faults=[],
        context={"target_id": "T1", "initial_images_captured": 0},
        seed=7,
    )


def fault_recovery_seed() -> ScenarioSeed:
    """FAULT_RECOVERY after a low-battery fault.

    The initial state is already at the emergency floor, so the circuit breaker
    is latched, the gate refuses non-read-only actions, and the mission ends in
    SAFE_HOLD. This exercises the deterministic safe-mode latch.
    """
    sc = _base_spacecraft(spacecraft_id="SC-1", phase_rad=math.radians(5.0), battery_soc=0.12)
    return ScenarioSeed(
        scenario_name="fault_recovery",
        mission_type="FAULT_RECOVERY",
        objective="Recover from a low-battery fault",
        target_id="T1",
        spacecraft=sc,
        mission_battery_floor=0.15,
        human_approval_enabled=False,
        faults=[],
        context={"target_id": "T1", "initial_images_captured": 0},
        seed=99,
    )


SCENARIOS: dict[str, callable] = {
    "nominal_observation": nominal_observation_seed,
    "low_battery_observation": low_battery_observation_seed,
    "fault_recovery": fault_recovery_seed,
}


def scenario_names() -> list[str]:
    return sorted(SCENARIOS)
