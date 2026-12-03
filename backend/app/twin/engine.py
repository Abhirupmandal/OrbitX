"""Digital Twin state engine (Phase 2 §4, §7).

The engine is the single, explicit path that evolves the authoritative twin:

    telemetry packet -> schema/timestamp validation -> quality assessment
      -> OBSERVED state update (state update engine) -> health recompute
      -> fault activation -> mode transition -> snapshot -> events

Everything is deterministic. Telemetry is observation, never authority, and no
path here bypasses the safety layer (the Execution Gate remains the only route
from intent to effect — AGENTS.md §2.4).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain.digital_twin import DigitalTwin
from app.domain.enums import (
    EventSeverity,
    EventSubsystem,
    EventType,
    StateProvenance,
    SubsystemHealth,
    TelemetryQuality,
    UpdateKind,
)
from app.domain.telemetry import TelemetryRecord
from app.domain.twin import (
    ActiveFault,
    HealthReport,
    Provenance,
    SnapshotRef,
    TelemetryQualityAssessment,
)
from app.platform.errors import ValidationFailure
from app.platform.events import EventBus
from app.platform.ids import new_ulid
from app.twin import differences, snapshots, telemetry, transitions, updates
from app.twin import health as health_model


@dataclass
class TwinStateEngine:
    """Deterministic state engine for one spacecraft's digital twin."""

    bus: EventBus | None = None

    #: Simulation-time staleness budget for telemetry quality.
    stale_after_s: float = telemetry.DEFAULT_STALE_AFTER_S
    #: Thresholds fed to health/fault/deviation models.
    emergency_battery_soc: float = 0.15
    operational_battery_soc: float = 0.30
    thermal_limit_k: float | None = None

    _current: DigitalTwin | None = field(default=None, repr=False)
    _version: int = 0
    _last_telemetry_at_s: float = 0.0

    # --- lifecycle ---
    def initialize(self, twin: DigitalTwin) -> DigitalTwin:
        """Adopt an initial twin, compute initial health, and snapshot it."""
        self._current = twin
        self._version = twin.version
        twin = self._refresh(twin, reason="initial")
        # Baseline snapshot: the initial twin sits at history-version 0, so the
        # version-change snapshot block in _refresh never fires for it. Create it
        # explicitly so every twin starts with an immutable baseline.
        if not twin.snapshots:
            snapshot_id = new_ulid()
            event = self._emit(
                EventType.SNAPSHOT_CREATED,
                payload={"snapshot_id": snapshot_id, "version": twin.version, "sim_time_s": twin.sim_time_s},
            )
            twin, _ = snapshots.create_snapshot(
                twin,
                snapshot_id=snapshot_id,
                timestamp=twin.timestamp,
                event_id=event.event_id if event else None,
            )
        self._current = twin
        return twin

    @property
    def current(self) -> DigitalTwin:
        """Return the authoritative twin (never mutated by callers)."""
        if self._current is None:
            raise ValidationFailure("twin engine has not been initialized")
        return self._current

    # --- telemetry ingestion ---
    def ingest(
        self,
        record: TelemetryRecord,
        *,
        now_s: float | None = None,
    ) -> TelemetryQualityAssessment:
        """Ingest one telemetry packet end-to-end (Phase 2 §3, §6).

        Pipeline: schema -> timestamp -> quality -> update -> health -> faults
        -> transition -> snapshot -> events. Returns the quality assessment.
        """
        twin = self.current

        # Stage 1: timestamp validation (deterministic; no wall-clock).
        problems = telemetry.validate_telemetry_timestamp(record)

        # Stage 2: quality validation (never silently discarded).
        assessment = telemetry.assess_telemetry_quality(
            record,
            stale_after_s=self.stale_after_s,
            last_sim_time_s=twin.sim_time_s,
            now_s=now_s,
        )
        problems.extend(assessment.problems)

        # Stage 3: emit TELEMETRY_RECEIVED (observation, not authority).
        self._emit(
            EventType.TELEMETRY_RECEIVED,
            severity=EventSeverity.INFO if assessment.verdict == TelemetryQuality.VALID else EventSeverity.WARNING,
            payload={
                "telemetry_id": record.telemetry_id,
                "quality": assessment.verdict.value,
                "problems": problems,
            },
        )

        # Record the explicit quality verdict on the twin (never silently dropped).
        twin = twin.model_copy(
            update={"last_telemetry_id": record.telemetry_id, "telemetry_quality": assessment}
        )

        # Stage 4: apply OBSERVED update through the state update engine.
        # Quality gating (Phase 2 §6): only VALID measurements touch the
        # authoritative OBSERVED state. MISSING / OUT_OF_RANGE / INVALID
        # measurements are recorded explicitly in the assessment — never silently
        # dropped, and never allowed to corrupt the twin's authoritative state.
        fields: dict[str, object] = {}
        for name, value in record.measurements.items():
            path = updates.TELEMETRY_PATH_MAP.get(name)
            if path is None:
                continue  # unknown measurements are handled by quality assessment
            _normalized, _unit, verdict = telemetry.measurement_quality(record, name)
            if verdict != TelemetryQuality.VALID.value:
                continue
            # Deterministic normalization: discrete counters are integers even
            # though telemetry carries them as floats.
            fields[path] = int(value) if path == "payload.images_captured" else value
        provenance = Provenance(
            kind=StateProvenance.OBSERVED,
            source=f"telemetry:{record.telemetry_id}",
            timestamp=record.timestamp,
        )
        update = updates.update_from(
            update_id=new_ulid(),
            spacecraft_id=record.spacecraft_id,
            kind=UpdateKind.TELEMETRY,
            timestamp=record.timestamp,
            sim_time_s=twin.sim_time_s + 1.0,
            provenance=provenance,
            fields=fields,
            source_id=record.telemetry_id,
        )
        if fields:
            twin = updates.apply_update(twin, update)
            self._emit(
                EventType.STATE_UPDATED,
                payload={
                    "update_id": update.update_id,
                    "kind": update.kind.value,
                    "sim_time_s": twin.sim_time_s,
                    "paths": sorted(fields),
                },
            )
            self._current = twin

        # Stage 5: recompute health, activate faults, transition, snapshot.
        twin = self._refresh(twin, reason=f"telemetry:{record.telemetry_id}")
        self._current = twin
        self._last_telemetry_at_s = twin.sim_time_s

        # Persist twin telemetry link (provenance already on the twin).
        return assessment

    # --- state updates (derived/executed) ---
    def apply_state_update(self, update) -> DigitalTwin:
        """Apply a validated DERIVED/EXECUTED update and refresh the twin."""
        if update.kind not in (UpdateKind.DERIVED, UpdateKind.EXECUTED):
            raise ValidationFailure(f"engine accepts only DERIVED/EXECUTED updates, got '{update.kind}'")
        twin = updates.apply_update(self.current, update)
        self._emit(
            EventType.STATE_UPDATED,
            payload={
                "update_id": update.update_id,
                "kind": update.kind.value,
                "sim_time_s": twin.sim_time_s,
                "paths": sorted(update.fields),
            },
        )
        twin = self._refresh(twin, reason=f"update:{update.update_id}")
        self._current = twin
        return twin

    # --- health / faults / transitions ---
    def health_report(self) -> dict[str, HealthReport]:
        """Return the cached deterministic health for every subsystem."""
        return dict(self.current.health)

    def active_faults(self) -> list[ActiveFault]:
        """Return currently unresolved faults on the twin."""
        return [f for f in self.current.faults if not f.resolved]

    def resolve_fault(self, fault_id: str) -> bool:
        """Resolve a fault explicitly (recovery is never autonomous)."""
        twin = self.current
        fault = next((f for f in twin.faults if f.fault_id == fault_id and not f.resolved), None)
        if fault is None:
            return False
        twin.resolve_fault(fault_id, at_s=twin.sim_time_s)
        self._emit(
            EventType.FAULT_RESOLVED,
            severity=EventSeverity.INFO,
            payload={
                "fault_id": fault_id,
                "fault_type": fault.fault_type,
                "subsystem": fault.subsystem.value,
            },
        )
        twin = self._refresh(twin, reason=f"resolve-fault:{fault_id}")
        self._current = twin
        return True

    def request_recovery(self) -> DigitalTwin:
        """Explicit operator disposition: allow SAFE/FAULT -> RECOVERY.

        Recovery is *not* autonomous: it requires this explicit request and then
        a verified-health outcome before returning to NOMINAL.
        """
        twin = self.current
        overall = health_model.overall_health(twin.health)
        decision = transitions.evaluate_transition(
            current=twin.mode,
            health=overall,
            explicit_recovery=True,
            fault_states=frozenset(f.fault_type for f in twin.faults if not f.resolved),
        )
        if decision.to_mode != twin.mode:
            twin = twin.model_copy(update={"mode": decision.to_mode})
            self._emit(
                EventType.STATE_TRANSITIONED,
                severity=EventSeverity.WARNING,
                payload={"from": decision.from_mode.value, "to": decision.to_mode.value, "reason": decision.reason},
            )
            self._current = self._refresh(twin, reason="transition")
        return self.current

    # --- snapshots ---
    def create_snapshot(self, *, timestamp: str) -> SnapshotRef:
        """Create an immutable snapshot and emit ``SNAPSHOT_CREATED``."""
        twin = self.current
        snapshot_id = new_ulid()
        event = self._emit(
            EventType.SNAPSHOT_CREATED,
            payload={"snapshot_id": snapshot_id, "version": twin.version, "sim_time_s": twin.sim_time_s},
        )
        twin, snapshot = snapshots.create_snapshot(
            twin,
            snapshot_id=snapshot_id,
            timestamp=timestamp,
            event_id=event.event_id if event else None,
        )
        self._current = twin
        return snapshot

    # --- internals ---
    def _refresh(self, twin: DigitalTwin, *, reason: str) -> DigitalTwin:
        """Recompute health, activate detected faults, transition mode, snapshot."""
        # Health recompute (deterministic from real state).
        previous_health = {name: r.health for name, r in twin.health.items()}
        reports = health_model.all_subsystem_health(twin)
        twin = twin.model_copy(update={"health": reports})
        overall = health_model.overall_health(reports)
        changed = [name for name, report in reports.items() if previous_health.get(name) != report.health]
        if previous_health and changed:
            self._emit(
                EventType.HEALTH_CHANGED,
                severity=(
                    EventSeverity.WARNING
                    if overall in (SubsystemHealth.DEGRADED, SubsystemHealth.WARNING)
                    else EventSeverity.ERROR
                    if overall == SubsystemHealth.FAULT
                    else EventSeverity.INFO
                ),
                payload={"changed": changed, "overall": overall.value},
            )

        # Fault activation (deterministic, tracked, never duplicated).
        work = health_model.activate_detected_faults(twin)
        if len(work.faults) != len(twin.faults):
            for fault in work.faults:
                if all(f.fault_id != fault.fault_id for f in twin.faults):
                    self._emit(
                        EventType.FAULT_ACTIVATED,
                        severity=(
                            EventSeverity.ERROR if fault.severity in ("HIGH", "CRITICAL") else EventSeverity.WARNING
                        ),
                        payload={
                            "fault_id": fault.fault_id,
                            "fault_type": fault.fault_type,
                            "subsystem": fault.subsystem.value,
                            "severity": fault.severity,
                        },
                    )
            twin = work

        # Mode transition (deterministic; no autonomous recovery).
        active_types = frozenset(f.fault_type for f in twin.faults if not f.resolved)
        decision = transitions.evaluate_transition(
            current=twin.mode,
            health=overall,
            fault_states=active_types,
        )
        if decision.to_mode != twin.mode:
            twin = twin.model_copy(update={"mode": decision.to_mode})
            self._emit(
                EventType.STATE_TRANSITIONED,
                severity=EventSeverity.WARNING,
                payload={"from": decision.from_mode.value, "to": decision.to_mode.value, "reason": decision.reason},
            )

        # Snapshot on version change (immutable history).
        if twin.version > self._version:
            self._version = twin.version
            snapshot_id = new_ulid()
            event = self._emit(
                EventType.SNAPSHOT_CREATED,
                payload={"snapshot_id": snapshot_id, "version": twin.version, "sim_time_s": twin.sim_time_s},
            )
            twin, _ = snapshots.create_snapshot(
                twin,
                snapshot_id=snapshot_id,
                timestamp=twin.timestamp,
                event_id=event.event_id if event else None,
            )

        # Deviation detection (deterministic foundation classes, Phase 2 §13).
        age_s = max(0.0, twin.sim_time_s - self._last_telemetry_at_s)
        active_kinds = {d.kind for d in twin.deviations}
        for deviation in differences.detect_deviations(twin, last_telemetry_age_s=age_s):
            if deviation.kind in active_kinds:
                continue
            twin = twin.model_copy(update={"deviations": [*twin.deviations, deviation]})
            self._emit(
                EventType.DEVIATION_DETECTED,
                severity=(
                    EventSeverity.ERROR
                    if deviation.severity in ("HIGH", "CRITICAL")
                    else EventSeverity.WARNING
                    if deviation.severity == "WARNING"
                    else EventSeverity.INFO
                ),
                payload={
                    "deviation_id": deviation.deviation_id,
                    "kind": deviation.kind.value,
                    "severity": deviation.severity,
                    "message": deviation.message,
                },
            )
            active_kinds.add(deviation.kind)
        return twin

    def _emit(
        self,
        event_type: EventType,
        *,
        severity: EventSeverity = EventSeverity.INFO,
        payload: dict[str, Any] | None = None,
    ):
        """Emit an event through the bus (no-op when no bus is wired)."""
        if self.bus is None:
            return None
        return self.bus.emit(
            event_type,
            subsystem=EventSubsystem.DIGITAL_TWIN,
            component="twin_state_engine",
            severity=severity,
            payload=payload or {},
        )
