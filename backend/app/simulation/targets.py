"""Deterministic target catalog.

Targets are fixed, reproducible points on the simplified orbital phase circle.
They are shared by the tool runtime (visibility checks) and the simulator
(mission-success evaluation) so the two can never disagree.

This is synthetic scenario data, not real ephemeris data.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.simulation.physics import angular_distance, wrap_two_pi


@dataclass(frozen=True)
class Target:
    """A synthetic observation target."""

    target_id: str
    phase_rad: float
    half_window_rad: float
    priority: str = "NORMAL"
    requires_imaging: bool = True


def _deg(value: float) -> float:
    return math.radians(value)


#: Default synthetic target set (explicitly synthetic).
TARGETS: dict[str, Target] = {
    "T1": Target("T1", phase_rad=_deg(20.0), half_window_rad=_deg(35.0), priority="HIGH"),
    "T2": Target("T2", phase_rad=_deg(150.0), half_window_rad=_deg(25.0), priority="NORMAL"),
    "T3": Target("T3", phase_rad=_deg(240.0), half_window_rad=_deg(30.0), priority="LOW"),
}


def get_target(target_id: str) -> Target | None:
    """Return a target by ID, or ``None`` if unknown."""
    return TARGETS.get(target_id)


def visible_targets(phase_rad: float) -> list[str]:
    """Return the IDs of targets currently inside their visibility window."""
    return [
        t.target_id
        for t in TARGETS.values()
        if angular_distance(t.phase_rad, phase_rad) <= t.half_window_rad
    ]


def is_visible(target: Target, phase_rad: float) -> bool:
    """Return whether ``target`` is visible from ``phase_rad``."""
    return angular_distance(target.phase_rad, phase_rad) <= target.half_window_rad


def seconds_until_window(
    target: Target,
    phase_rad: float,
    period_s: float,
) -> float:
    """Approximate seconds until the target next enters its window.

    Returns ``0.0`` if currently visible. The estimate is a first-order
    kinematic approximation (documented, deterministic) suitable for planning,
    not a high-fidelity access calculation.
    """
    distance = angular_distance(target.phase_rad, phase_rad)
    if distance <= target.half_window_rad:
        return 0.0
    gap = wrap_two_pi(distance - target.half_window_rad)
    return (gap / (2.0 * math.pi)) * period_s
