"""Unit tests for the deterministic physics module (backend/app/simulation/physics.py).

These tests pin the exact signatures and numerical behaviour of the closed-form
lightweight model: orbital kinematics, illumination, power, thermal, target
geometry, quaternion pointing, and composite stepping. Determinism is asserted
explicitly so that any accidental use of randomness is caught.
"""
from __future__ import annotations

import math

import pytest

from app.domain.enums import OperatingMode, PayloadMode, PowerMode, ThermalStatus
from app.domain.spacecraft import PowerState, ThermalState
from app.simulation import physics


def test_circular_period_matches_kepler() -> None:
    a = physics.R_EARTH_M + 600_000.0
    expected = 2 * math.pi * math.sqrt(a**3 / physics.MU_EARTH_M3_S2)
    assert physics.circular_period_s(600_000.0) == pytest.approx(expected, rel=1e-9)


def test_orbital_velocity() -> None:
    r = physics.R_EARTH_M + 600_000.0
    expected = math.sqrt(physics.MU_EARTH_M3_S2 / r)
    assert physics.orbital_velocity_m_s(600_000.0) == pytest.approx(expected, rel=1e-9)


def test_wrap_two_pi_range() -> None:
    assert physics.wrap_two_pi(0.0) == 0.0
    assert physics.wrap_two_pi(2 * math.pi) == 0.0
    assert physics.wrap_two_pi(-0.1) == pytest.approx(2 * math.pi - 0.1)
    assert 0.0 <= physics.wrap_two_pi(100.0) < 2 * math.pi


def test_advance_phase_wraps() -> None:
    period = 10_000.0
    assert physics.advance_phase(0.0, 5_000.0, period) == pytest.approx(math.pi)
    # A full period returns to the same phase.
    assert physics.advance_phase(1.0, period, period) == pytest.approx(1.0)
    assert physics.advance_phase(5.0, 0.0, period) == pytest.approx(5.0)


def test_advance_phase_rejects_nonpositive_period() -> None:
    with pytest.raises(ValueError):
        physics.advance_phase(0.0, 1.0, 0.0)


def test_angular_distance() -> None:
    assert physics.angular_distance(0.1, 0.1) == 0.0
    assert physics.angular_distance(0.0, math.pi) == pytest.approx(math.pi)
    # Shortest-arc wrapping.
    assert physics.angular_distance(0.0, 2 * math.pi - 0.1) == pytest.approx(0.1)


def test_is_sunlit() -> None:
    # Phase 0 is the sub-solar point; eclipse is centred on phase pi.
    assert physics.is_sunlit(phase_rad=0.0) is True
    assert physics.is_sunlit(phase_rad=math.pi) is False
    # Just outside the eclipse half-angle is sunlit; inside it is eclipsed.
    half = physics.DEFAULT_PROFILE.ground_eclipse_half_angle_rad
    assert physics.is_sunlit(math.pi - half - 0.01) is True
    assert physics.is_sunlit(math.pi - half + 0.01) is False


def test_solar_generation_zero_in_eclipse() -> None:
    assert physics.solar_generation_w(120.0, phase_rad=0.0) == 120.0
    assert physics.solar_generation_w(120.0, phase_rad=math.pi) == 0.0


def test_load_profile_known_modes() -> None:
    nominal = physics.load_profile_w(OperatingMode.NOMINAL, PowerMode.NOMINAL, PayloadMode.READY)
    assert nominal == 60.0
    imaging = physics.load_profile_w(OperatingMode.IMAGING, PowerMode.NOMINAL, PayloadMode.IMAGING)
    assert imaging == 120.0
    low_power = physics.load_profile_w(OperatingMode.NOMINAL, PowerMode.LOW_POWER, PayloadMode.READY)
    assert low_power <= 40.0
    safe = physics.load_profile_w(OperatingMode.SAFE, PowerMode.SAFE, PayloadMode.READY)
    assert safe <= 25.0


def _power_state(
    *,
    energy_wh: float = 400.0,
    capacity_wh: float = 1000.0,
    generation_w: float = 120.0,
    consumption_w: float = 60.0,
) -> PowerState:
    return PowerState(
        battery_soc=energy_wh / capacity_wh,
        battery_capacity_wh=capacity_wh,
        battery_energy_wh=energy_wh,
        generation_w=generation_w,
        consumption_w=consumption_w,
    )


def test_integrate_power_drains_battery() -> None:
    p = _power_state(energy_wh=400.0, generation_w=0.0, consumption_w=60.0)
    out = physics.integrate_power(p, dt_s=60.0, generation_w=0.0, consumption_w=60.0)
    assert out.battery_energy_wh < 400.0
    assert out.battery_soc < 0.4
    # soc always equals energy / capacity.
    assert out.battery_soc == pytest.approx(out.battery_energy_wh / out.battery_capacity_wh)
    assert out.generation_w == 0.0
    assert out.consumption_w == 60.0


def test_integrate_power_clips_to_capacity() -> None:
    p = _power_state(energy_wh=990.0, generation_w=120.0, consumption_w=0.0)
    out = physics.integrate_power(p, dt_s=3600.0, generation_w=120.0, consumption_w=0.0)
    assert out.battery_energy_wh == pytest.approx(1000.0)
    assert out.battery_soc == pytest.approx(1.0)


def test_integrate_power_never_goes_negative() -> None:
    p = _power_state(energy_wh=1.0, generation_w=0.0, consumption_w=60.0)
    out = physics.integrate_power(p, dt_s=3600.0, generation_w=0.0, consumption_w=60.0)
    assert out.battery_energy_wh == 0.0
    assert out.battery_soc == 0.0


def test_integrate_thermal_moves_toward_equilibrium() -> None:
    thermal = ThermalState(temperature_k=280.0, limit_k=330.0)
    out = physics.integrate_thermal(
        thermal,
        dt_s=120.0,
        consumption_w=60.0,
        generation_w=120.0,
    )
    assert 270.0 <= out.temperature_k <= 340.0
    assert out.status == ThermalStatus.NOMINAL


def test_integrate_thermal_marks_critical_above_limit() -> None:
    thermal = ThermalState(temperature_k=350.0, limit_k=330.0)
    out = physics.integrate_thermal(
        thermal,
        dt_s=60.0,
        consumption_w=60.0,
        generation_w=120.0,
    )
    assert out.temperature_k >= thermal.limit_k * 1.05
    assert out.status == ThermalStatus.CRITICAL


def test_integrate_thermal_never_drops_below_one_kelvin() -> None:
    thermal = ThermalState(temperature_k=2.0, limit_k=330.0)
    out = physics.integrate_thermal(
        thermal,
        dt_s=3600.0,
        consumption_w=0.0,
        generation_w=0.0,
    )
    assert out.temperature_k >= 1.0


def test_target_visible() -> None:
    assert physics.target_visible(1.0, 0.9, 0.2) is True
    assert physics.target_visible(1.5, 0.9, 0.2) is False
    # Inside the window (0.15 rad offset) is visible.
    assert physics.target_visible(1.05, 0.9, 0.2) is True


def test_pointing_quaternion_is_unit() -> None:
    q = physics.pointing_quaternion(0.6)
    norm = math.sqrt(sum(c * c for c in q))
    assert norm == pytest.approx(1.0, abs=1e-12)
    assert q[0] == pytest.approx(math.cos(0.3))
    assert q[1] == 0.0
    assert q[2] == 0.0
    assert q[3] == pytest.approx(math.sin(0.3))
    # Zero rotation is the identity quaternion.
    assert physics.pointing_quaternion(0.0) == (1.0, 0.0, 0.0, 0.0)


def test_step_state_advances_time_and_phase() -> None:
    from app.application.scenarios import nominal_observation_seed

    state = nominal_observation_seed().spacecraft
    dt = 10.0
    advanced = physics.step_state(state, dt_s=dt)
    assert advanced is not state  # never mutates the input
    assert advanced.sim_time_s == pytest.approx(state.sim_time_s + dt)
    assert advanced.orbit.epoch_s == pytest.approx(state.orbit.epoch_s + dt)
    expected_phase = physics.advance_phase(state.orbit.phase_rad, dt, state.orbit.period_s)
    assert advanced.orbit.phase_rad == pytest.approx(expected_phase)
    # The original is untouched.
    assert state.sim_time_s == advanced.sim_time_s - dt


def test_physics_deterministic() -> None:
    from app.application.scenarios import nominal_observation_seed

    s1 = nominal_observation_seed().spacecraft
    s2 = nominal_observation_seed().spacecraft
    a = physics.step_state(s1, dt_s=10.0)
    b = physics.step_state(s2, dt_s=10.0)
    # ``timestamp`` is wall-clock provenance, not physics: two runs of the same
    # computation started at different instants legitimately differ only there.
    # Determinism is therefore asserted over the physical state (everything else),
    # mirroring the scenario-level determinism test.
    da = a.model_dump(mode="json")
    db = b.model_dump(mode="json")
    da.pop("timestamp")
    db.pop("timestamp")
    assert da == db
