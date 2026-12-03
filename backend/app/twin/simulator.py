"""Simulator ↔ twin projection (Phase 2 §11: twin/simulation separation).

The simulator may **clone** the twin state to seed a prediction, but it must
NEVER mutate the authoritative twin. This module is the only sanctioned bridge:
:func:`project_for_simulation` returns a cloned :class:`SpacecraftState` plus a
working :class:`DigitalTwin`, and :func:`project_prediction` maps a
:class:`SimulationResult` final state back onto a *cloned* twin for comparison.

Everything produced here is explicitly ``PREDICTED`` provenance and remains
synthetic. The authoritative twin is never passed by reference where it could be
mutated.
"""
from __future__ import annotations

from app.domain.digital_twin import DigitalTwin
from app.domain.enums import StateProvenance
from app.domain.simulation import SimulationResult
from app.domain.spacecraft import SpacecraftState
from app.domain.twin import Provenance


def project_for_simulation(twin: DigitalTwin) -> tuple[SpacecraftState, DigitalTwin]:
    """Return ``(initial_state_clone, twin_clone)`` for a simulator run.

    Both values are deep clones. The caller mutates only the clones; the
    authoritative ``twin`` is untouched by construction.
    """
    return twin.state.clone(), twin.clone()


def prediction_provenance(simulation_id: str, timestamp: str) -> Provenance:
    """Typed ``PREDICTED`` provenance for a simulator-derived value."""
    return Provenance(
        kind=StateProvenance.PREDICTED,
        source=f"simulation:{simulation_id}",
        timestamp=timestamp,
    )


def project_prediction(
    twin: DigitalTwin,
    result: SimulationResult,
    *,
    sim_time_s: float,
) -> DigitalTwin | None:
    """Return a *cloned, projected* twin holding the simulated final state.

    Returns ``None`` when the simulation did not complete or carried no final
    state. The authoritative twin is never modified — this projection is used
    solely by the difference engine to compare predicted vs actual.
    """
    if not result.ok or not result.predicted_final_state:
        return None
    projection = twin.clone()
    projection.state = SpacecraftState.model_validate(result.predicted_final_state)
    projection.sim_time_s = sim_time_s
    provenance = prediction_provenance(result.simulation_id, projection.timestamp)
    projection.provenance = {**projection.provenance, "__predicted__": provenance}
    return projection
