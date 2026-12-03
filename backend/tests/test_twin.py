"""Tests for the Phase 2 Digital Twin & Spacecraft State Engine.

Covers: twin domain model, telemetry ingestion/quality, the state update engine,
health/fault models, state transitions, snapshots/replay, difference/deviation
detection, twin/simulator isolation, and the end-to-end TwinStateEngine pipeline.

The twin is a *research simulation representation*, not flight-certified
(AGENTS.md §2, docs/PHASE_2.md §22). Everything asserted here is deterministic.
"""
from __future__ import annotations

import pytest

from app.application.scenarios import _base_spacecraft
from app.domain.digital_twin import DigitalTwin
from app.domain.enums import (
    DeviationKind,
    EventType,
    LinkStatus,
    SimulationStatus,
    StateProvenance,
    SubsystemHealth,
    SubsystemName,
    TelemetryQuality,
    TwinMode,
    UpdateKind,
)
from app.domain.simulation import SimulationResult
from app.domain.spacecraft import SpacecraftState
from app.domain.telemetry import TelemetryRecord
from app.domain.twin import ActiveFault, Provenance, TwinStateUpdate
from app.platform.errors import NotFoundError, ValidationFailure
from app.platform.events import EventBus
from app.platform.ids import new_ulid
from app.twin import differences, simulator, snapshots, telemetry, transitions, updates
from app.twin import health as health_model
from app.twin.engine import TwinStateEngine

TS = "2026-09-11T00:00:00Z"


def _initial_state(
    *, spacecraft_id: str = "SC-TWIN", battery_soc: float = 0.90, temp_k: float = 290.0
) -> SpacecraftState:
    """Canonical Phase 2 twin initial state (synthetic, deterministic)."""
    return _base_spacecraft(spacecraft_id=spacecraft_id, phase_rad=0.5, battery_soc=battery_soc, temp_k=temp_k)


def _twin(*, spacecraft_id: str = "SC-TWIN", battery_soc: float = 0.90, temp_k: float = 290.0) -> DigitalTwin:
    """A ready-to-use twin initialized from a deterministic initial state."""
    return DigitalTwin(
        spacecraft_id=spacecraft_id,
        timestamp=TS,
        sim_time_s=0.0,
        state=_initial_state(spacecraft_id=spacecraft_id, battery_soc=battery_soc, temp_k=temp_k),
    )


def _full_measurements(**overrides: float) -> dict[str, float]:
    """All nine flattened telemetry measurements at nominal values."""
    base: dict[str, float] = {
        "orbit_altitude_m": 600_000.0,
        "orbit_phase_rad": 1.0,
        "battery_soc": 0.8,
        "battery_energy_wh": 800.0,
        "generation_w": 120.0,
        "consumption_w": 60.0,
        "thermal_temperature_k": 290.0,
        "comms_latency_s": 0.3,
        "payload_images_captured": 1.0,
    }
    base.update(overrides)
    return base


def _record(*, measurements: dict[str, float], sequence: int = 0, ts: str = TS) -> TelemetryRecord:
    return TelemetryRecord(
        telemetry_id=new_ulid(),
        spacecraft_id="SC-TWIN",
        sequence=sequence,
        timestamp=ts,
        measurements=measurements,
    )


def _update(
    *,
    kind: UpdateKind = UpdateKind.DERIVED,
    fields: dict[str, object],
    sim_time_s: float = 1.0,
    ts: str = TS,
) -> TwinStateUpdate:
    return updates.update_from(
        update_id=new_ulid(),
        spacecraft_id="SC-TWIN",
        kind=kind,
        timestamp=ts,
        sim_time_s=sim_time_s,
        provenance=Provenance(kind=StateProvenance.ESTIMATED, source="test", timestamp=ts),
        fields=fields,
    )


def _engine(*, twin: DigitalTwin, bus: EventBus | None = None) -> TwinStateEngine:
    engine = TwinStateEngine(bus=bus)
    engine.initialize(twin)
    return engine


# --------------------------------------------------------------------------- #
# Digital twin domain model
# --------------------------------------------------------------------------- #
class TestTwinDomainModel:
    def test_twin_holds_full_state_and_defaults(self) -> None:
        twin = _twin()
        assert twin.spacecraft_id == "SC-TWIN"
        assert twin.mode == TwinMode.NOMINAL
        assert twin.version == 0
        assert twin.provenance == {}
        assert twin.health == {}
        assert twin.faults == []
        assert twin.snapshots == []

    def test_clone_is_deep_and_independent(self) -> None:
        twin = _twin()
        clone = twin.clone()
        clone.state = clone.state.model_copy(update={"sim_time_s": 42.0})
        assert twin.state.sim_time_s == 0.0
        assert clone.state.sim_time_s == 42.0

    def test_set_and_query_provenance(self) -> None:
        twin = _twin()
        prov = Provenance(kind=StateProvenance.OBSERVED, source="telemetry:t1", timestamp=TS)
        twin.set_provenance("power.battery_soc", prov)
        assert twin.provenance_for("power.battery_soc") == prov
        assert twin.provenance_for("missing.path") is None

    def test_add_fault_deduplicates(self) -> None:
        twin = _twin()
        fault = ActiveFault(
            fault_id="fault:SC-TWIN:LOW_BATTERY:0",
            spacecraft_id="SC-TWIN",
            subsystem=SubsystemName.POWER,
            fault_type="LOW_BATTERY",
            severity="CRITICAL",
            activated_at_s=0.0,
        )
        twin.add_fault(fault)
        twin.add_fault(fault)
        assert len(twin.faults) == 1

    def test_resolve_fault_marks_timestamp(self) -> None:
        twin = _twin()
        fault = ActiveFault(
            fault_id="f1",
            spacecraft_id="SC-TWIN",
            subsystem=SubsystemName.POWER,
            fault_type="LOW_BATTERY",
            severity="CRITICAL",
            activated_at_s=0.0,
        )
        twin.add_fault(fault)
        assert twin.resolve_fault("f1", at_s=5.0) is True
        assert twin.faults[0].resolved is True
        assert twin.faults[0].resolved_at_s == 5.0
        assert twin.resolve_fault("f1", at_s=6.0) is False  # already resolved
        assert twin.resolve_fault("nope", at_s=6.0) is False  # unknown


# --------------------------------------------------------------------------- #
# Telemetry ingestion & quality
# --------------------------------------------------------------------------- #
class TestTelemetryQuality:
    def test_valid_telemetry_is_verdict_valid(self) -> None:
        record = _record(measurements=_full_measurements())
        assessment = telemetry.assess_telemetry_quality(record)
        assert assessment.verdict == TelemetryQuality.VALID
        assert assessment.problems == []

    def test_out_of_range_measurement_flags_verdict(self) -> None:
        record = _record(measurements={"battery_soc": 2.5})
        assessment = telemetry.assess_telemetry_quality(record)
        assert assessment.verdict == TelemetryQuality.OUT_OF_RANGE
        assert any("outside envelope" in p for p in assessment.problems)

    def test_missing_measurement_never_silently_dropped(self) -> None:
        record = _record(measurements={})
        assessment = telemetry.assess_telemetry_quality(record)
        assert assessment.verdict == TelemetryQuality.MISSING
        assert any(p.startswith("missing measurement") for p in assessment.problems)

    def test_non_finite_value_is_invalid(self) -> None:
        record = _record(measurements={"battery_soc": float("nan")})
        assessment = telemetry.assess_telemetry_quality(record)
        assert assessment.verdict == TelemetryQuality.INVALID
        assert any("not finite" in p for p in assessment.problems)

    def test_stale_sample_flags_stale(self) -> None:
        record = _record(measurements={"battery_soc": 0.8}, sequence=0)
        assessment = telemetry.assess_telemetry_quality(
            record, last_sim_time_s=0.0, now_s=100.0, stale_after_s=60.0
        )
        assert assessment.verdict == TelemetryQuality.STALE

    def test_worst_verdict_wins(self) -> None:
        record = _record(
            measurements={
                "battery_soc": 0.8,
                "thermal_temperature_k": 900.0,  # out of envelope
                "comms_latency_s": 0.3,
            }
        )
        assert telemetry.assess_telemetry_quality(record).verdict == TelemetryQuality.OUT_OF_RANGE

    def test_timestamp_validation(self) -> None:
        assert telemetry.validate_telemetry_timestamp(_record(measurements={"battery_soc": 0.8})) == []
        assert telemetry.validate_telemetry_timestamp(_record(measurements={}, ts="no-iso")) != []

    def test_provenance_from_telemetry_is_observed(self) -> None:
        record = _record(measurements={"battery_soc": 0.8})
        prov = telemetry.provenance_from_telemetry(record, sim_time_s=1.0)
        assert prov.kind == StateProvenance.OBSERVED
        assert prov.source == f"telemetry:{record.telemetry_id}"


# --------------------------------------------------------------------------- #
# State update engine
# --------------------------------------------------------------------------- #
class TestStateUpdateEngine:
    def test_apply_update_mutates_state_and_bumps_version(self) -> None:
        twin = _twin()
        updated = updates.apply_update(twin, _update(fields={"power.battery_soc": 0.5}))
        assert updated.state.power.battery_soc == 0.5
        assert updated.version == twin.version + 1
        assert updated.provenance["power.battery_soc"].kind == StateProvenance.ESTIMATED

    def test_apply_update_rejects_simulated_kind(self) -> None:
        twin = _twin()
        with pytest.raises(ValidationFailure):
            updates.apply_update(twin, _update(kind=UpdateKind.SIMULATED, fields={"power.battery_soc": 0.5}))

    def test_apply_update_rejects_unknown_path(self) -> None:
        twin = _twin()
        with pytest.raises(ValidationFailure):
            updates.apply_update(twin, _update(fields={"power.not_a_field": 1.0}))

    def test_apply_update_rejects_empty_fields(self) -> None:
        twin = _twin()
        with pytest.raises(ValidationFailure):
            updates.apply_update(twin, _update(fields={}))

    def test_original_twin_never_mutated(self) -> None:
        twin = _twin()
        original_version = twin.version
        updates.apply_update(twin, _update(fields={"power.battery_soc": 0.5}))
        assert twin.version == original_version
        assert twin.state.power.battery_soc == 0.90

    def test_apply_simulated_returns_projection_without_touching_twin(self) -> None:
        twin = _twin()
        projection = updates.apply_simulated(
            twin, _update(kind=UpdateKind.SIMULATED, fields={"power.battery_soc": 0.1})
        )
        assert projection.state.power.battery_soc == 0.1
        assert twin.state.power.battery_soc == 0.90
        assert twin.version == 0

    def test_apply_simulated_rejects_non_simulated_kind(self) -> None:
        with pytest.raises(ValidationFailure):
            updates.apply_simulated(_twin(), _update(kind=UpdateKind.TELEMETRY, fields={"power.battery_soc": 0.5}))

    def test_telemetry_fields_maps_measurements_to_paths(self) -> None:
        fields = updates.telemetry_fields({"battery_soc": 0.7, "unknown_measurement": 1.0})
        assert fields == {"power.battery_soc": 0.7}


# --------------------------------------------------------------------------- #
# Health & fault models
# --------------------------------------------------------------------------- #
class TestHealthAndFaults:
    def test_nominal_health_all_subsystems(self) -> None:
        twin = _twin()
        reports = health_model.all_subsystem_health(twin)
        assert set(reports) == {s.value for s in SubsystemName}
        assert all(r.health == SubsystemHealth.NOMINAL for r in reports.values())
        assert health_model.overall_health(reports) == SubsystemHealth.NOMINAL

    def test_power_warning_below_floor(self) -> None:
        twin = _twin(battery_soc=0.20)
        assert health_model.subsystem_health(twin, SubsystemName.POWER).health == SubsystemHealth.WARNING

    def test_power_fault_below_critical(self) -> None:
        twin = _twin(battery_soc=0.10)
        assert health_model.subsystem_health(twin, SubsystemName.POWER).health == SubsystemHealth.FAULT

    def test_thermal_warning_near_limit(self) -> None:
        twin = _twin(temp_k=328.0)  # limit 330, warning band 5K
        assert health_model.subsystem_health(twin, SubsystemName.THERMAL).health == SubsystemHealth.WARNING

    def test_thermal_fault_above_limit(self) -> None:
        twin = _twin(temp_k=340.0)
        assert health_model.subsystem_health(twin, SubsystemName.THERMAL).health == SubsystemHealth.FAULT

    def test_comms_degraded_on_packet_loss(self) -> None:
        twin = _twin()
        twin.state.comms.packet_loss = 0.5
        assert health_model.subsystem_health(twin, SubsystemName.COMMUNICATION).health == SubsystemHealth.DEGRADED

    def test_active_fault_forces_subsystem_fault_health(self) -> None:
        twin = _twin()
        fault = ActiveFault(
            fault_id="f1",
            spacecraft_id="SC-TWIN",
            subsystem=SubsystemName.POWER,
            fault_type="LOW_BATTERY",
            severity="CRITICAL",
            activated_at_s=0.0,
        )
        twin.add_fault(fault)
        report = health_model.subsystem_health(twin, SubsystemName.POWER)
        assert report.health == SubsystemHealth.FAULT
        assert "LOW_BATTERY" in report.faults

    def test_detect_faults_low_battery(self) -> None:
        twin = _twin(battery_soc=0.10)
        detected = health_model.detect_faults(twin)
        assert any(f.fault_type == "LOW_BATTERY" for f in detected)
        assert any(f.severity == "CRITICAL" for f in detected)

    def test_detect_faults_thermal_and_comms(self) -> None:
        twin = _twin(temp_k=340.0)
        twin.state.comms.link_status = LinkStatus.DOWN
        detected = {f.fault_type for f in health_model.detect_faults(twin)}
        assert {"THERMAL_OVERHEAT", "COMMUNICATION_LOSS"} <= detected

    def test_activate_detected_faults_is_copy_on_write(self) -> None:
        twin = _twin(battery_soc=0.10)
        before = len(twin.faults)
        activated = health_model.activate_detected_faults(twin)
        assert len(twin.faults) == before  # original untouched
        assert len(activated.faults) == before + 1
        assert health_model.has_active_fault(activated, "LOW_BATTERY")

    def test_detect_faults_does_not_duplicate_tracked(self) -> None:
        twin = _twin(battery_soc=0.10)
        twin = health_model.activate_detected_faults(twin)
        twin = health_model.activate_detected_faults(twin)
        assert len(twin.faults) == 1


# --------------------------------------------------------------------------- #
# State transitions
# --------------------------------------------------------------------------- #
class TestTransitions:
    def test_nominal_stays_nominal(self) -> None:
        decision = transitions.evaluate_transition(current=TwinMode.NOMINAL, health=SubsystemHealth.NOMINAL)
        assert decision.to_mode == TwinMode.NOMINAL

    def test_nominal_to_degraded_on_warning(self) -> None:
        decision = transitions.evaluate_transition(current=TwinMode.NOMINAL, health=SubsystemHealth.WARNING)
        assert decision.to_mode == TwinMode.DEGRADED

    def test_nominal_to_safe_on_fault(self) -> None:
        decision = transitions.evaluate_transition(current=TwinMode.NOMINAL, health=SubsystemHealth.FAULT)
        assert decision.to_mode == TwinMode.SAFE

    def test_safe_holds_without_explicit_recovery(self) -> None:
        decision = transitions.evaluate_transition(current=TwinMode.SAFE, health=SubsystemHealth.NOMINAL)
        assert decision.to_mode == TwinMode.SAFE

    def test_safe_to_recovery_only_with_explicit_request(self) -> None:
        decision = transitions.evaluate_transition(
            current=TwinMode.SAFE, health=SubsystemHealth.NOMINAL, explicit_recovery=True
        )
        assert decision.to_mode == TwinMode.RECOVERY

    def test_recovery_returns_nominal_when_healthy(self) -> None:
        decision = transitions.evaluate_transition(current=TwinMode.RECOVERY, health=SubsystemHealth.NOMINAL)
        assert decision.to_mode == TwinMode.NOMINAL

    def test_recovery_holds_until_verified_healthy(self) -> None:
        decision = transitions.evaluate_transition(current=TwinMode.RECOVERY, health=SubsystemHealth.WARNING)
        assert decision.to_mode == TwinMode.RECOVERY

    def test_fault_holds_in_fault_mode(self) -> None:
        decision = transitions.evaluate_transition(current=TwinMode.FAULT, health=SubsystemHealth.FAULT)
        assert decision.to_mode == TwinMode.FAULT

    def test_apply_transition_returns_new_mode(self) -> None:
        mode, decision = transitions.apply_transition(
            current=TwinMode.NOMINAL, health=SubsystemHealth.FAULT
        )
        assert mode == TwinMode.SAFE
        assert decision.allowed is True


# --------------------------------------------------------------------------- #
# Snapshots & replay
# --------------------------------------------------------------------------- #
class TestSnapshotsAndReplay:
    def test_create_snapshot_captures_immutable_state(self) -> None:
        twin = _twin()
        twin, snap = snapshots.create_snapshot(twin, snapshot_id="s1", timestamp=TS)
        assert snap.version == 0
        assert snap.spacecraft_id == "SC-TWIN"
        assert snap.state["power"]["battery_soc"] == 0.90
        assert len(twin.snapshots) == 1

    def test_snapshot_at_returns_nearest_past(self) -> None:
        twin = _twin()
        twin, s0 = snapshots.create_snapshot(twin, snapshot_id="s0", timestamp=TS)
        twin = updates.apply_update(twin, _update(fields={"power.battery_soc": 0.5}, sim_time_s=10.0))
        twin, s1 = snapshots.create_snapshot(twin, snapshot_id="s1", timestamp=TS)
        assert snapshots.snapshot_at(twin, 5.0).snapshot_id == s0.snapshot_id
        assert snapshots.snapshot_at(twin, 10.0).snapshot_id == s1.snapshot_id

    def test_reconstruct_at_raises_when_no_snapshot(self) -> None:
        with pytest.raises(NotFoundError):
            snapshots.reconstruct_at(_twin(), 5.0)

    def test_replay_reconstructs_state_deterministically(self) -> None:
        twin = _twin()
        twin, initial = snapshots.create_snapshot(twin, snapshot_id="s0", timestamp=TS)
        batches = [
            {"battery_soc": 0.8, "battery_energy_wh": 800.0},
            {"battery_soc": 0.7, "battery_energy_wh": 700.0},
        ]
        result = snapshots.replay(initial, batches, spacecraft_id="SC-TWIN", start_sim_time_s=0.0)
        assert result.twin.state.power.battery_soc == 0.7
        assert result.twin.version == 2
        assert len(result.steps) == 2

    def test_replay_is_deterministic_across_runs(self) -> None:
        twin = _twin()
        twin, initial = snapshots.create_snapshot(twin, snapshot_id="s0", timestamp=TS)
        batches = [{"battery_soc": 0.8}, {"battery_soc": 0.6}]
        first = snapshots.replay(initial, batches, spacecraft_id="SC-TWIN").twin.model_dump(mode="json")
        second = snapshots.replay(initial, batches, spacecraft_id="SC-TWIN").twin.model_dump(mode="json")
        assert first == second


# --------------------------------------------------------------------------- #
# Difference & deviation engine
# --------------------------------------------------------------------------- #
class TestDifferencesAndDeviations:
    def test_difference_severity_escalation(self) -> None:
        d = differences.difference(path="power.battery_soc", expected=0.8, actual=0.7)
        assert d.delta == -0.1
        assert d.severity == "INFO"
        warn = differences.difference(path="p", expected=0.0, actual=0.6, warn_delta=0.5, crit_delta=1.0)
        assert warn.severity == "WARNING"
        crit = differences.difference(path="p", expected=0.0, actual=1.2, warn_delta=0.5, crit_delta=1.0)
        assert crit.severity == "CRITICAL"

    def test_compare_states_intersects_common_keys(self) -> None:
        diffs = differences.compare_states(
            {"power.battery_soc": 0.8, "a": 1.0},
            {"power.battery_soc": 0.6, "b": 2.0},
        )
        assert [d.path for d in diffs] == ["power.battery_soc"]

    def test_detect_thermal_deviation(self) -> None:
        twin = _twin(temp_k=340.0)  # limit 330
        deviations = differences.detect_deviations(twin)
        kinds = {d.kind for d in deviations}
        assert DeviationKind.TEMPERATURE_OUT_OF_RANGE in kinds

    def test_detect_comms_unavailable(self) -> None:
        twin = _twin()
        twin.state.comms.link_status = LinkStatus.DOWN
        deviations = differences.detect_deviations(twin)
        assert any(d.kind == DeviationKind.COMMS_UNAVAILABLE for d in deviations)

    def test_detect_stale_telemetry(self) -> None:
        deviations = differences.detect_deviations(_twin(), last_telemetry_age_s=120.0)
        assert any(d.kind == DeviationKind.STALE_TELEMETRY for d in deviations)

    def test_detect_generation_below_expected(self) -> None:
        twin = _twin()
        twin.state.power.generation_w = 40.0  # nominal is 120
        twin.state.power.nominal_generation_w = 120.0
        deviations = differences.detect_deviations(twin)
        assert any(d.kind == DeviationKind.GENERATION_BELOW_EXPECTED for d in deviations)

    def test_detect_deviations_is_pure(self) -> None:
        twin = _twin(temp_k=340.0)
        before = twin.version
        differences.detect_deviations(twin)
        assert twin.version == before
        assert twin.deviations == []


# --------------------------------------------------------------------------- #
# Twin / simulator isolation
# --------------------------------------------------------------------------- #
class TestSimulatorIsolation:
    def test_project_for_simulation_returns_clones(self) -> None:
        twin = _twin()
        state_clone, twin_clone = simulator.project_for_simulation(twin)
        assert state_clone is not twin.state
        assert twin_clone is not twin
        state_clone.power.battery_soc = 0.1
        assert twin.state.power.battery_soc == 0.90

    def test_prediction_provenance_is_predicted(self) -> None:
        prov = simulator.prediction_provenance("sim-1", TS)
        assert prov.kind == StateProvenance.PREDICTED
        assert prov.source == "simulation:sim-1"

    def test_project_prediction_never_mutates_twin(self) -> None:
        twin = _twin()
        result = SimulationResult(
            simulation_id="sim-1",
            status=SimulationStatus.COMPLETED,
            predicted_final_state=_initial_state(battery_soc=0.2).model_dump(mode="json"),
            synthetic=True,
        )
        projection = simulator.project_prediction(twin, result, sim_time_s=60.0)
        assert projection is not None
        assert projection.state.power.battery_soc == 0.2
        assert twin.state.power.battery_soc == 0.90
        assert twin.version == 0

    def test_project_prediction_returns_none_on_failure(self) -> None:
        result = SimulationResult(simulation_id="sim-2", status=SimulationStatus.FAILED)
        assert simulator.project_prediction(_twin(), result, sim_time_s=1.0) is None


# --------------------------------------------------------------------------- #
# TwinStateEngine pipeline (end to end)
# --------------------------------------------------------------------------- #
class TestTwinStateEngine:
    def test_engine_requires_initialization(self) -> None:
        engine = TwinStateEngine()
        with pytest.raises(ValidationFailure):
            _ = engine.current

    def test_initialize_computes_health_and_snapshot(self) -> None:
        twin = _twin()
        engine = TwinStateEngine()
        initialized = engine.initialize(twin)
        assert initialized.health
        assert len(initialized.snapshots) == 1  # initial snapshot

    def test_ingest_valid_telemetry_evolves_twin(self) -> None:
        bus = EventBus(trace_id="trace-1")
        engine = _engine(twin=_twin(), bus=bus)
        record = _record(measurements=_full_measurements(battery_soc=0.75))
        assessment = engine.ingest(record)
        assert assessment.verdict == TelemetryQuality.VALID
        assert engine.current.state.power.battery_soc == 0.75
        assert engine.current.last_telemetry_id == record.telemetry_id
        types = [e.type for e in bus.events()]
        assert EventType.TELEMETRY_RECEIVED in types
        assert EventType.STATE_UPDATED in types
        assert EventType.SNAPSHOT_CREATED in types

    def test_ingest_out_of_range_never_breaks_pipeline(self) -> None:
        engine = _engine(twin=_twin())
        record = _record(measurements={"battery_soc": 5.0})
        assessment = engine.ingest(record)
        assert assessment.verdict == TelemetryQuality.OUT_OF_RANGE
        # Out-of-range is recorded explicitly; the twin still advanced sim time.
        assert engine.current.telemetry_quality is not None

    def test_engine_applies_only_derived_executed_updates(self) -> None:
        engine = _engine(twin=_twin())
        engine.apply_state_update(_update(fields={"power.battery_soc": 0.6}))
        assert engine.current.state.power.battery_soc == 0.6
        with pytest.raises(ValidationFailure):
            engine.apply_state_update(_update(kind=UpdateKind.TELEMETRY, fields={"power.battery_soc": 0.1}))

    def test_low_battery_ingest_activates_fault_and_safe_mode(self) -> None:
        bus = EventBus(trace_id="trace-2")
        engine = _engine(twin=_twin(battery_soc=0.90), bus=bus)
        record = _record(measurements=_full_measurements(battery_soc=0.10))
        engine.ingest(record)
        faults = engine.active_faults()
        assert any(f.fault_type == "LOW_BATTERY" for f in faults)
        assert engine.current.mode == TwinMode.SAFE
        types = [e.type for e in bus.events()]
        assert EventType.FAULT_ACTIVATED in types
        assert EventType.STATE_TRANSITIONED in types

    def test_fault_resolution_requires_explicit_call(self) -> None:
        engine = _engine(twin=_twin(battery_soc=0.10))
        engine.initialize(_twin(battery_soc=0.10))
        faults = engine.active_faults()
        assert faults  # LOW_BATTERY active
        assert engine.resolve_fault("does-not-exist") is False
        resolved = engine.resolve_fault(faults[0].fault_id)
        assert resolved is True
        assert engine.active_faults() == []

    def test_health_report_and_active_faults_reflect_state(self) -> None:
        engine = _engine(twin=_twin(battery_soc=0.20))
        reports = engine.health_report()
        assert reports[SubsystemName.POWER.value].health == SubsystemHealth.WARNING
        assert engine.active_faults() == []

    def test_engine_snapshot_creation_is_immutable(self) -> None:
        engine = _engine(twin=_twin())
        snap = engine.create_snapshot(timestamp=TS)
        assert snap.state["power"]["battery_soc"] == 0.90
        engine.apply_state_update(_update(fields={"power.battery_soc": 0.4}))
        assert snap.state["power"]["battery_soc"] == 0.90  # unchanged

    def test_request_recovery_transitions_to_recovery(self) -> None:
        engine = _engine(twin=_twin(battery_soc=0.10))
        engine.initialize(_twin(battery_soc=0.10))
        assert engine.current.mode == TwinMode.SAFE
        engine.request_recovery()
        assert engine.current.mode == TwinMode.RECOVERY

    def test_engine_rejects_simulated_update(self) -> None:
        engine = _engine(twin=_twin())
        with pytest.raises(ValidationFailure):
            engine.apply_state_update(
                _update(kind=UpdateKind.SIMULATED, fields={"power.battery_soc": 0.1})
            )
