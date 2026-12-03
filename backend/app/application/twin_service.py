"""Digital Twin service (Phase 2 §11).

A thin, deterministic application service that owns one :class:`TwinStateEngine`
per spacecraft and exposes the read-mostly operations the HTTP layer needs:
state retrieval, telemetry ingestion, health, faults, deviations, snapshots.

The service never invents state (AGENTS.md §8): every value it returns traces to
the authoritative twin or a recorded event. Engines are created lazily from a
deterministic baseline state so the service is reproducible run-to-run.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.application.scenarios import _base_spacecraft
from app.domain.digital_twin import DigitalTwin
from app.domain.enums import SubsystemHealth
from app.domain.telemetry import TelemetryRecord
from app.domain.twin import ActiveFault, HealthReport, SnapshotRef, TelemetryQualityAssessment
from app.platform.events import EventBus
from app.platform.ids import new_ulid
from app.twin import differences
from app.twin import health as health_model
from app.twin.engine import TwinStateEngine


def default_twin(
    spacecraft_id: str = "SC-1",
    *,
    battery_soc: float = 0.90,
    temp_k: float = 290.0,
) -> DigitalTwin:
    """Build a deterministic baseline twin for a spacecraft.

    Synthetic by construction (AGENTS.md §2.17): this is a research twin, not a
    flight model, and its values are derived from the Phase 1 scenario baseline.
    """
    return DigitalTwin(
        spacecraft_id=spacecraft_id,
        timestamp="2026-09-11T00:00:00Z",
        sim_time_s=0.0,
        state=_base_spacecraft(
            spacecraft_id=spacecraft_id,
            phase_rad=0.5,
            battery_soc=battery_soc,
            temp_k=temp_k,
        ),
    )


@dataclass
class TwinService:
    """Owns and drives the deterministic twins for the running process."""

    session: Session | None = None
    _engines: dict[str, TwinStateEngine] = field(default_factory=dict, repr=False)

    # --- lifecycle ---
    def engine_for(self, spacecraft_id: str) -> TwinStateEngine:
        """Return (creating on first use) the engine for ``spacecraft_id``."""
        engine = self._engines.get(spacecraft_id)
        if engine is None:
            bus = EventBus(trace_id=f"twin:{spacecraft_id}", session=self.session, persist=self.session is not None)
            engine = TwinStateEngine(bus=bus)
            engine.initialize(default_twin(spacecraft_id))
            self._engines[spacecraft_id] = engine
        return engine

    def has_twin(self, spacecraft_id: str) -> bool:
        return spacecraft_id in self._engines

    # --- reads ---
    def current(self, spacecraft_id: str) -> DigitalTwin:
        return self.engine_for(spacecraft_id).current

    def health(self, spacecraft_id: str) -> dict[str, HealthReport]:
        return self.engine_for(spacecraft_id).health_report()

    def active_faults(self, spacecraft_id: str) -> list[ActiveFault]:
        return self.engine_for(spacecraft_id).active_faults()

    def deviations(self, spacecraft_id: str):
        return list(self.current(spacecraft_id).deviations)

    def snapshots(self, spacecraft_id: str) -> list[SnapshotRef]:
        return list(self.current(spacecraft_id).snapshots)

    def overall_health(self, spacecraft_id: str) -> SubsystemHealth:
        return health_model.overall_health(self.health(spacecraft_id))

    # --- writes ---
    def ingest(
        self,
        spacecraft_id: str,
        *,
        measurements: dict[str, float],
        timestamp: str,
        sequence: int = 0,
    ) -> TelemetryQualityAssessment:
        """Ingest a telemetry packet for ``spacecraft_id`` (quality-gated)."""
        record = TelemetryRecord(
            telemetry_id=new_ulid(),
            spacecraft_id=spacecraft_id,
            sequence=sequence,
            timestamp=timestamp,
            measurements=measurements,
        )
        return self.engine_for(spacecraft_id).ingest(record)

    def create_snapshot(self, spacecraft_id: str, *, timestamp: str) -> SnapshotRef:
        return self.engine_for(spacecraft_id).create_snapshot(timestamp=timestamp)

    def resolve_fault(self, spacecraft_id: str, fault_id: str) -> bool:
        return self.engine_for(spacecraft_id).resolve_fault(fault_id)

    def request_recovery(self, spacecraft_id: str) -> DigitalTwin:
        return self.engine_for(spacecraft_id).request_recovery()

    def compare_to_expected(self, spacecraft_id: str, expected: dict[str, float]):
        """Deterministically diff the current twin state against expected values."""
        twin = self.current(spacecraft_id)
        actual = _flatten_state(twin.state)
        return differences.compare_states(expected, actual)

    def detected_deviations(self, spacecraft_id: str):
        """Run pure deviation detection against the current twin."""
        return differences.detect_deviations(self.current(spacecraft_id))


def _flatten_state(state) -> dict[str, float]:
    """Flatten a :class:`SpacecraftState` into dotted numeric paths for comparison."""
    flat: dict[str, float] = {}
    for name in ("orbit", "power", "thermal", "comms"):
        sub = getattr(state, name)
        for field_name, value in sub.model_dump().items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                flat[f"{name}.{field_name}"] = float(value)
    return flat


__all__ = ["TwinService", "default_twin"]
