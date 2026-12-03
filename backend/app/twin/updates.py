"""State update engine for the Digital Twin (Phase 2 §4, §7).

This module is the *single* place that mutates the authoritative digital-twin
state. Updates are typed (:class:`UpdateKind`) and carry typed provenance:

- ``TELEMETRY``: direct observations (provenance ``OBSERVED``).
- ``DERIVED``: best-estimate values computed from observations/models (``ESTIMATED``).
- ``EXECUTED``: post-approval authoritative results of executed actions (``EXECUTED``).
- ``SIMULATED``: simulator output — **never** applied to the authoritative state.
  Predicted values are applied only to a cloned projection used for comparison
  (twin/simulator separation, Phase 2 §11).

There is no hidden mutation: every field change goes through
:func:`apply_update`, which validates the update, applies it via immutable
``model_copy`` chains, records per-path provenance, and emits ``STATE_UPDATED``.
"""
from __future__ import annotations

from app.domain.digital_twin import DigitalTwin
from app.domain.enums import UpdateKind
from app.domain.spacecraft import SpacecraftState
from app.domain.twin import Provenance, TwinStateUpdate
from app.platform.errors import ValidationFailure

#: Measurement name -> authoritative state dotted path.
TELEMETRY_PATH_MAP: dict[str, str] = {
    "orbit_altitude_m": "orbit.altitude_m",
    "orbit_phase_rad": "orbit.phase_rad",
    "battery_soc": "power.battery_soc",
    "battery_energy_wh": "power.battery_energy_wh",
    "generation_w": "power.generation_w",
    "consumption_w": "power.consumption_w",
    "thermal_temperature_k": "thermal.temperature_k",
    "comms_latency_s": "comms.latency_s",
    "payload_images_captured": "payload.images_captured",
}

#: Kinds that may be applied to the authoritative twin state.
_AUTHORITATIVE_KINDS = frozenset(
    {UpdateKind.TELEMETRY, UpdateKind.DERIVED, UpdateKind.EXECUTED}
)

#: Kinds that may be applied to a projection (never the authoritative state).
_PROJECTION_KINDS = frozenset({UpdateKind.SIMULATED})


def _set_nested(model, parts: list[str], value: object):
    """Return a new ``model`` with ``parts`` resolved to ``value`` (immutable)."""
    if len(parts) == 1:
        return model.model_copy(update={parts[0]: value})
    child = getattr(model, parts[0])
    new_child = _set_nested(child, parts[1:], value)
    return model.model_copy(update={parts[0]: new_child})


def apply_path(twin: DigitalTwin, path: str, value: object) -> DigitalTwin:
    """Apply one dotted ``path`` update to ``twin.state`` (returns new twin)."""
    parts = path.split(".")
    if not parts or not parts[0]:
        raise ValidationFailure("invalid empty state path")
    new_state = _set_nested(twin.state, parts, value)
    return twin.model_copy(update={"state": new_state})


def _known_attr_path(state: SpacecraftState, path: str) -> bool:
    current: object = state
    for part in path.split("."):
        if not hasattr(current, part):
            return False
        current = getattr(current, part)
    return True


def apply_update(
    twin: DigitalTwin,
    update: TwinStateUpdate,
) -> DigitalTwin:
    """Apply a validated update to the authoritative twin state.

    Only ``TELEMETRY``, ``DERIVED``, and ``EXECUTED`` updates are accepted.
    ``SIMULATED`` updates raise :class:`ValidationFailure` — predicted values
    must never mutate the authoritative twin (see :func:`apply_simulated`).
    """
    if update.kind not in _AUTHORITATIVE_KINDS:
        raise ValidationFailure(
            f"kind '{update.kind}' may not touch the authoritative twin state "
            "(use apply_simulated for projections)"
        )
    if not update.fields:
        raise ValidationFailure("update carries no fields")

    work = twin
    for path, value in update.fields.items():
        if not _known_attr_path(work.state, path):
            raise ValidationFailure(f"unknown state path '{path}'")
        work = apply_path(work, path, value)
        work = work.model_copy(
            update={"provenance": {**work.provenance, path: update.provenance}}
        )
    work = work.model_copy(
        update={
            "sim_time_s": update.sim_time_s,
            "timestamp": update.timestamp,
            "version": work.version + 1,
        }
    )
    return work


def apply_simulated(twin: DigitalTwin, update: TwinStateUpdate) -> DigitalTwin:
    """Apply a ``SIMULATED`` update to a *clone* (never the authoritative twin).

    The caller receives a projected twin used only for comparison/differences.
    ``twin`` itself is never mutated — this is the Phase 2 twin/simulator
    separation guarantee.
    """
    if update.kind not in _PROJECTION_KINDS:
        raise ValidationFailure(
            f"kind '{update.kind}' is not a projection update (expected SIMULATED)"
        )
    projection = twin.clone()
    for path, value in update.fields.items():
        if not _known_attr_path(projection.state, path):
            raise ValidationFailure(f"unknown state path '{path}'")
        projection = apply_path(projection, path, value)
        projection = projection.model_copy(
            update={"provenance": {**projection.provenance, path: update.provenance}}
        )
    projection = projection.model_copy(update={"sim_time_s": update.sim_time_s})
    return projection


def update_from(
    *,
    update_id: str,
    spacecraft_id: str,
    kind: UpdateKind,
    timestamp: str,
    sim_time_s: float,
    provenance: Provenance,
    fields: dict[str, object],
    source_id: str | None = None,
) -> TwinStateUpdate:
    """Factory for :class:`TwinStateUpdate`."""
    return TwinStateUpdate(
        update_id=update_id,
        spacecraft_id=spacecraft_id,
        kind=kind,
        timestamp=timestamp,
        sim_time_s=sim_time_s,
        provenance=provenance,
        fields=fields,
        source_id=source_id,
    )


def telemetry_fields(measurements: dict[str, float]) -> dict[str, object]:
    """Map flattened telemetry measurements to authoritative state paths."""
    fields: dict[str, object] = {}
    for name, value in measurements.items():
        path = TELEMETRY_PATH_MAP.get(name)
        if path is None:
            continue  # unknown measurements are handled by quality assessment
        fields[path] = value
    return fields
