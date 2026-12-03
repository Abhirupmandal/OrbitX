"""Read-only, deterministic AI Context Assembler (docs/PHASE_4_ARCHITECTURE.md §4–5)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from app.ai.contracts import (
    AiContext,
    ContextTrigger,
    EpistemicKind,
    HistoricalContext,
    IncidentContext,
    MissionContext,
    Omission,
    Provenance,
    ProvenanceEnvelope,
    ProvenanceSubsystem,
    ResourceContext,
    SafetyContext,
    SourceKind,
    SpacecraftContext,
    TelemetryContext,
)
from app.domain.mission import Mission
from app.domain.spacecraft import SpacecraftState
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid

#: Default AI-visible tool names (never includes execute_action).
DEFAULT_AI_TOOL_NAMES: tuple[str, ...] = (
    "get_spacecraft_state",
    "get_telemetry_summary",
    "get_active_anomalies",
    "get_active_incidents",
    "get_health_summary",
    "propagate_orbit",
    "check_target_visibility",
    "calculate_power",
    "simulate_action",
    "create_action_proposal",
)


@dataclass(frozen=True)
class ContextBudget:
    """Bounded context assembly limits (PHASE_4_ARCHITECTURE.md §6.2)."""

    max_signals: int = 25
    max_anomalies: int = 20
    max_incidents: int = 10
    max_tokens_budget: int = 2048
    max_time_budget_s: float = 15.0


class ContextAssembler:
    """Assembles an immutable, provenance-tagged :class:`AiContext` projection.

    Pure projection: never mutates the Digital Twin, Mission, or Intelligence state.
    """

    def __init__(self, budget: ContextBudget | None = None) -> None:
        self._budget = budget or ContextBudget()

    def assemble(
        self,
        *,
        state: SpacecraftState,
        mission: Mission,
        state_version: int = 0,
        trace_id: str | None = None,
        trigger: ContextTrigger = ContextTrigger.OPERATOR,
        recent_signals: Sequence[dict[str, Any]] = (),
        anomalies: Sequence[dict[str, Any]] = (),
        incidents: Sequence[dict[str, Any]] = (),
        correlations: Sequence[dict[str, Any]] = (),
        priorities: Sequence[dict[str, Any]] = (),
        available_tools: Sequence[str] = DEFAULT_AI_TOOL_NAMES,
        source_kind: SourceKind = SourceKind.SIMULATED,
        generated_at: str | None = None,
        context_id: str | None = None,
    ) -> AiContext:
        """Build a read-only, provenance-tagged AiContext."""
        ts = generated_at or utc_now_iso()
        ctx_id = context_id or new_ulid()
        resolved_trace = trace_id or f"ai:{ctx_id}"
        refs: list[Provenance] = []
        omissions: list[Omission] = []

        # 1. Mission provenance
        mission_ref_id = f"prov:mission:{mission.mission_id}"
        refs.append(
            Provenance(
                ref_id=mission_ref_id,
                source_subsystem=ProvenanceSubsystem.MISSION,
                source_record_id=mission.mission_id,
                observation_timestamp=mission.created_at,
                state_version=state_version,
                confidence=1.0,
                quality="VALID",
                data_freshness_s=0.0,
                epistemic=EpistemicKind.OBSERVED,
                source_kind=source_kind,
            )
        )

        # 2. Digital Twin / Spacecraft state provenance
        twin_ref_id = f"prov:twin:{state.spacecraft_id}:v{state_version}"
        refs.append(
            Provenance(
                ref_id=twin_ref_id,
                source_subsystem=ProvenanceSubsystem.TWIN,
                source_record_id=state.spacecraft_id,
                observation_timestamp=state.timestamp,
                state_version=state_version,
                confidence=1.0,
                quality="VALID" if state.attitude.valid else "SUSPECT",
                data_freshness_s=0.0,
                epistemic=EpistemicKind.OBSERVED,
                source_kind=source_kind,
            )
        )

        # 3. Telemetry & Intelligence truncation with explicit Omission markers
        sig_list = [dict(s) for s in recent_signals]
        if len(sig_list) > self._budget.max_signals:
            omitted = len(sig_list) - self._budget.max_signals
            sig_list = sig_list[-self._budget.max_signals :]
            omissions.append(
                Omission(
                    section="telemetry.recent_signals",
                    reason="context_budget.max_signals",
                    omitted_count=omitted,
                )
            )

        anom_list = [dict(a) for a in anomalies]
        if len(anom_list) > self._budget.max_anomalies:
            omitted = len(anom_list) - self._budget.max_anomalies
            anom_list = anom_list[: self._budget.max_anomalies]
            omissions.append(
                Omission(
                    section="telemetry.anomalies",
                    reason="context_budget.max_anomalies",
                    omitted_count=omitted,
                )
            )

        for idx, anom in enumerate(anom_list):
            anom_id = str(anom.get("anomaly_id") or f"anom-{idx}")
            refs.append(
                Provenance(
                    ref_id=f"prov:anomaly:{anom_id}",
                    source_subsystem=ProvenanceSubsystem.INTELLIGENCE,
                    source_record_id=anom_id,
                    observation_timestamp=str(anom.get("timestamp") or ts),
                    state_version=state_version,
                    confidence=anom.get("confidence"),
                    quality=str(anom.get("quality") or "VALID"),
                    data_freshness_s=0.0,
                    epistemic=EpistemicKind.DERIVED,
                    source_kind=source_kind,
                    correlation_ref=anom.get("correlation_id"),
                    incident_ref=anom.get("incident_id"),
                )
            )

        inc_list = [dict(i) for i in incidents]
        if len(inc_list) > self._budget.max_incidents:
            omitted = len(inc_list) - self._budget.max_incidents
            inc_list = inc_list[: self._budget.max_incidents]
            omissions.append(
                Omission(
                    section="incidents.active_incidents",
                    reason="context_budget.max_incidents",
                    omitted_count=omitted,
                )
            )

        for idx, inc in enumerate(inc_list):
            inc_id = str(inc.get("incident_id") or f"inc-{idx}")
            refs.append(
                Provenance(
                    ref_id=f"prov:incident:{inc_id}",
                    source_subsystem=ProvenanceSubsystem.INTELLIGENCE,
                    source_record_id=inc_id,
                    observation_timestamp=str(inc.get("updated_at") or ts),
                    state_version=state_version,
                    confidence=1.0,
                    quality="VALID",
                    data_freshness_s=0.0,
                    epistemic=EpistemicKind.DERIVED,
                    source_kind=source_kind,
                    incident_ref=inc_id,
                )
            )

        # Policy mirror provenance
        refs.append(
            Provenance(
                ref_id=f"prov:policy:{mission.mission_id}",
                source_subsystem=ProvenanceSubsystem.POLICY,
                source_record_id=mission.mission_id,
                observation_timestamp=ts,
                state_version=state_version,
                confidence=1.0,
                quality="VALID",
                data_freshness_s=0.0,
                epistemic=EpistemicKind.OBSERVED,
                source_kind=source_kind,
            )
        )

        # Deep-copy serialized state dicts so mutating AiContext never touches SpacecraftState
        state_dump = state.model_dump(mode="json")

        mission_ctx = MissionContext(
            mission_id=mission.mission_id,
            mission_type=mission.mission_type.value,
            objective=mission.goal.objective,
            priority=mission.priority.value,
            deadline=None,
            constraints=[
                {"name": "min_battery_soc", "value": mission.constraints.min_battery_soc},
                {"name": "max_duration_s", "value": mission.constraints.max_duration_s},
                {"name": "require_target_visibility", "value": mission.constraints.require_target_visibility},
                {"name": "max_actions", "value": mission.constraints.max_actions},
            ],
        )

        spacecraft_ctx = SpacecraftContext(
            spacecraft_id=state.spacecraft_id,
            operational_mode=state.mode.value,
            health_status=state.health.value,
            orbit_state=state_dump["orbit"],
            attitude_state=state_dump["attitude"],
            power_state=state_dump["power"],
            thermal_state=state_dump["thermal"],
            communication_state=state_dump["comms"],
            payload_state=state_dump["payload"],
            health_state={"health": state.health.value, "sim_time_s": state.sim_time_s},
        )

        telemetry_ctx = TelemetryContext(
            recent_signals=sig_list,
            data_quality={"signal_count": len(sig_list), "anomaly_count": len(anom_list)},
            anomalies=anom_list,
        )

        severities = [str(i.get("severity")) for i in inc_list if i.get("severity")]
        incident_ctx = IncidentContext(
            active_incidents=inc_list,
            highest_severity=severities[0] if severities else None,
            priorities=[dict(p) for p in priorities],
            correlations=[dict(c) for c in correlations],
        )

        # Never expose execute_action even if passed in
        safe_tools = [t for t in available_tools if t != "execute_action"]
        resource_ctx = ResourceContext(
            battery={
                "soc": state.power.battery_soc,
                "energy_wh": state.power.battery_energy_wh,
                "capacity_wh": state.power.battery_capacity_wh,
            },
            communication_budget={
                "link_status": state.comms.link_status.value,
                "bandwidth_bps": state.comms.bandwidth_bps,
            },
            computational_budget={
                "max_tokens": self._budget.max_tokens_budget,
                "max_time_s": self._budget.max_time_budget_s,
            },
            mission_time={"elapsed_s": state.sim_time_s, "remaining_s": None},
            available_tools=safe_tools,
        )

        safety_ctx = SafetyContext(
            forbidden_actions=["execute_action", "bypass_safety_gate", "override_safe_mode"],
            hard_constraints=[
                {"name": "min_battery_soc", "min": mission.constraints.min_battery_soc},
                {"name": "thermal_limit_k", "max": state.thermal.limit_k},
                {"name": "attitude_valid_required", "value": True},
            ],
            approval_requirements=["STATE_CHANGING actions require ExecutionGate + human approval"],
        )

        return AiContext(
            context_id=ctx_id,
            generated_at=ts,
            trace_id=resolved_trace,
            state_version=state_version,
            trigger=trigger,
            mission=mission_ctx,
            spacecraft=spacecraft_ctx,
            telemetry=telemetry_ctx,
            incidents=incident_ctx,
            resources=resource_ctx,
            safety=safety_ctx,
            history=HistoricalContext(),
            provenance=ProvenanceEnvelope(refs=refs),
            omissions=omissions,
        )
