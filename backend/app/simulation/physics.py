"""Deterministic lightweight physics primitives.

This module contains the *only* place in Phase 1 where physical quantities are
integrated. Everything here is closed-form, pure, unit-tested, and free of
randomness, so that identical inputs always yield identical outputs.

Scope and honesty about fidelity
--------------------------------
This is deliberately **not** high-fidelity astrodynamics. It is a kinematic
"phase-on-a-circle" model plus a lumped power/thermal budget, adequate to drive
mission logic, safety policy, and end-to-end tests deterministically. It is not
scientifically authoritative (see ``docs/SIMULATION_INTERFACE.md`` §2). Real
orbit propagation is provided by future Basilisk/Orekit adapters behind the same
Simulation Interface.

All quantities are SI unless a name states otherwise. Angles are radians.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.enums import OperatingMode, PayloadMode, PowerMode, ThermalStatus
from app.domain.spacecraft import PowerState, SpacecraftState, ThermalState

# --- Physical constants (SI) ------------------------------------------------
MU_EARTH_M3_S2 = 3.986004418e14
R_EARTH_M = 6_371_000.0
TWO_PI = 2.0 * math.pi
SECONDS_PER_HOUR = 3600.0

# --- Thermal model constants (lumped, single node) --------------------------
THERMAL_CAPACITY_J_PER_K = 50_000.0
THERMAL_RADIATIVE_COEFF = 1.8e-9  # W / K^4, tuned for ~290 K equilibrium
THERMAL_SINK_K = 200.0
THERMAL_HEAT_FRACTION = 0.10  # fraction of consumed power rejected as heat


@dataclass(frozen=True)
class DynamicsProfile:
    """Named, versioned set of deterministic model constants.

    A profile pins every number that influences a simulated trajectory so that a
    result can be reproduced exactly given (profile, initial state, actions,
    faults, seed). Bumping any constant requires a new profile name.
    """

    name: str = "lightweight_v1"
    ground_eclipse_half_angle_rad: float = math.radians(35.0)
    thermal_capacity_j_per_k: float = THERMAL_CAPACITY_J_PER_K
    thermal_radiative_coeff: float = THERMAL_RADIATIVE_COEFF
    thermal_sink_k: float = THERMAL_SINK_K
    thermal_heat_fraction: float = THERMAL_HEAT_FRACTION


DEFAULT_PROFILE = DynamicsProfile()


# --- Orbital kinematics -----------------------------------------------------
def circular_period_s(altitude_m: float) -> float:
    """Return the Keplerian period of a circular orbit at ``altitude_m``."""
    semi_major = R_EARTH_M + altitude_m
    return TWO_PI * math.sqrt(semi_major**3 / MU_EARTH_M3_S2)


def orbital_velocity_m_s(altitude_m: float) -> float:
    """Return circular orbital speed at ``altitude_m``."""
    semi_major = R_EARTH_M + altitude_m
    return math.sqrt(MU_EARTH_M3_S2 / semi_major)


def wrap_two_pi(angle_rad: float) -> float:
    """Wrap an angle into ``[0, 2*pi)``."""
    return angle_rad % TWO_PI


def advance_phase(phase_rad: float, dt_s: float, period_s: float) -> float:
    """Advance an orbital phase by ``dt_s`` seconds, wrapped to ``[0, 2*pi)``."""
    if period_s <= 0:
        raise ValueError("period_s must be positive")
    return wrap_two_pi(phase_rad + TWO_PI * (dt_s / period_s))


def angular_distance(a_rad: float, b_rad: float) -> float:
    """Return the shortest absolute angular distance between two angles."""
    delta = abs(wrap_two_pi(a_rad) - wrap_two_pi(b_rad))
    return min(delta, TWO_PI - delta)


# --- Power / illumination ---------------------------------------------------
def is_sunlit(phase_rad: float, profile: DynamicsProfile = DEFAULT_PROFILE) -> bool:
    """Return whether the spacecraft is in sunlight at ``phase_rad``.

    Phase 0 is the sub-solar point; eclipse is centred on phase pi.
    """
    return angular_distance(phase_rad, 0.0) <= (math.pi - profile.ground_eclipse_half_angle_rad)


def solar_generation_w(
    nominal_generation_w: float,
    phase_rad: float,
    profile: DynamicsProfile = DEFAULT_PROFILE,
) -> float:
    """Return effective array output (0 W in eclipse, nominal in sunlight)."""
    return nominal_generation_w if is_sunlit(phase_rad, profile) else 0.0


def load_profile_w(
    mode: OperatingMode,
    power_mode: PowerMode,
    payload_mode: PayloadMode,
) -> float:
    """Return the instantaneous electrical load for the current subsystem modes."""
    base = {
        OperatingMode.NOMINAL: 60.0,
        OperatingMode.IMAGING: 80.0,
        OperatingMode.SAFE: 20.0,
        OperatingMode.LOW_POWER: 35.0,
        OperatingMode.FAULT: 50.0,
    }[mode]
    if payload_mode == PayloadMode.IMAGING:
        base += 40.0
    if power_mode == PowerMode.LOW_POWER:
        base = min(base, 40.0)
    elif power_mode == PowerMode.SAFE:
        base = min(base, 25.0)
    return base


def integrate_power(
    power: PowerState,
    *,
    dt_s: float,
    generation_w: float,
    consumption_w: float,
) -> PowerState:
    """Return a new :class:`PowerState` after integrating ``dt_s`` seconds.

    Energy is clipped to ``[0, capacity]``; ``battery_soc`` is derived from the
    clipped energy so the two never disagree.
    """
    delta_wh = (generation_w - consumption_w) * dt_s / SECONDS_PER_HOUR
    energy = min(max(power.battery_energy_wh + delta_wh, 0.0), power.battery_capacity_wh)
    soc = energy / power.battery_capacity_wh
    return power.model_copy(
        update={
            "battery_energy_wh": energy,
            "battery_soc": soc,
            "generation_w": generation_w,
            "consumption_w": consumption_w,
        }
    )


def integrate_thermal(
    thermal: ThermalState,
    *,
    dt_s: float,
    consumption_w: float,
    generation_w: float,
    profile: DynamicsProfile = DEFAULT_PROFILE,
) -> ThermalState:
    """Return a new :class:`ThermalState` after integrating ``dt_s`` seconds.

    Single-node lumped model: heat in from dissipated electrical power and a
    small solar term, heat out by grey-body radiation.
    """
    heat_in_w = (consumption_w * profile.thermal_heat_fraction) + (generation_w * 0.02)
    temp = thermal.temperature_k
    heat_out_w = profile.thermal_radiative_coeff * (temp**4 - profile.thermal_sink_k**4)
    d_temp = (heat_in_w - heat_out_w) / profile.thermal_capacity_j_per_k * dt_s
    new_temp = max(temp + d_temp, 1.0)
    if new_temp >= thermal.limit_k * 1.05:
        status = ThermalStatus.CRITICAL
    elif new_temp >= thermal.limit_k:
        status = ThermalStatus.WARNING
    else:
        status = ThermalStatus.NOMINAL
    return thermal.model_copy(update={"temperature_k": new_temp, "status": status})


# --- Target geometry --------------------------------------------------------
def target_visible(
    target_phase_rad: float,
    spacecraft_phase_rad: float,
    half_window_rad: float,
) -> bool:
    """Return whether a target is inside its visibility window."""
    return angular_distance(target_phase_rad, spacecraft_phase_rad) <= half_window_rad


def pointing_quaternion(angle_rad: float) -> tuple[float, float, float, float]:
    """Return a scalar-first quaternion for a rotation of ``angle_rad`` about +Z."""
    half = angle_rad / 2.0
    return (math.cos(half), 0.0, 0.0, math.sin(half))


# --- Composite stepping -----------------------------------------------------
def step_state(
    state: SpacecraftState,
    *,
    dt_s: float,
    profile: DynamicsProfile = DEFAULT_PROFILE,
) -> SpacecraftState:
    """Advance one deterministic timestep of the whole spacecraft state."""
    new_state = state.clone()
    new_state.sim_time_s = state.sim_time_s + dt_s
    new_state.orbit.phase_rad = advance_phase(state.orbit.phase_rad, dt_s, state.orbit.period_s)
    new_state.orbit.epoch_s = state.orbit.epoch_s + dt_s

    generation = solar_generation_w(state.power.nominal_generation_w, new_state.orbit.phase_rad, profile)
    consumption = load_profile_w(state.mode, state.power.power_mode, state.payload.mode)

    new_state.power = integrate_power(
        state.power, dt_s=dt_s, generation_w=generation, consumption_w=consumption
    )
    new_state.power.eclipse = not is_sunlit(new_state.orbit.phase_rad, profile)
    new_state.thermal = integrate_thermal(
        state.thermal,
        dt_s=dt_s,
        consumption_w=consumption,
        generation_w=generation,
        profile=profile,
    )
    return new_state
