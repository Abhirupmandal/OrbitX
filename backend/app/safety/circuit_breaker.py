"""Deterministic safe-mode latch (fail-closed safety backstop).

The circuit breaker is *not* probabilistic and has no timers. It is a pure
predicate over the current state plus a per-run latch:

* Every state change is evaluated after execution.
* If a trip is observed, the latch is set and the spacecraft is placed in
  deterministic safe mode, and the mission ends in ``SAFE_HOLD``.
* While latched, the gate refuses all non-read-only actions.

The latch is per-run, so the demo scenario remains reproducible and passes do not
leak state into one another.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.domain.spacecraft import SpacecraftState
from app.simulation.engine import enter_safe_mode


@dataclass
class CircuitBreaker:
    """Latching safe-mode trip."""

    emergency_battery_soc: float = 0.15
    latched: bool = False
    trip_reason: str | None = None

    def trip_reason_for(self, state: SpacecraftState) -> str | None:
        """Return the reason ``state`` should trip the breaker, or ``None``."""
        if state.power.battery_soc <= self.emergency_battery_soc:
            return (
                f"battery soc {state.power.battery_soc:.3f} at or below emergency floor "
                f"{self.emergency_battery_soc:.3f}"
            )
        if state.thermal.temperature_k > state.thermal.limit_k:
            return (
                f"temperature {state.thermal.temperature_k:.1f} K exceeds limit "
                f"{state.thermal.limit_k:.1f} K"
            )
        if state.attitude.valid is False:
            return "attitude solution is invalid"
        return None

    def should_enter_safe_mode(self, state: SpacecraftState) -> bool:
        """Return whether normal actions must be halted.

        True if the latch is already set, or if the current state alone mandates a
        trip (defensive: the gate may see an untripped breaker after a fault
        injection).
        """
        return self.latched or self.trip_reason_for(state) is not None

    def observe(self, state: SpacecraftState) -> bool:
        """Update the latch from ``state``; return ``True`` if newly tripped."""
        reason = self.trip_reason_for(state)
        if reason is None:
            return False
        newly = not self.latched or self.trip_reason != reason
        self.latched = True
        self.trip_reason = reason
        return newly

    def reason(self, state: SpacecraftState) -> str | None:
        return self.trip_reason or self.trip_reason_for(state)

    def reset(self) -> None:
        self.latched = False
        self.trip_reason = None

    @staticmethod
    def safe_mode(state: SpacecraftState) -> SpacecraftState:
        return enter_safe_mode(state)
