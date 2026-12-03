"""AI Tool Broker: permission-filtered, read/simulation-only façade (docs/PHASE_4_TOOL_CONTRACT.md)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.ai.contracts import (
    AiContext,
    AiPermissionLevel,
    EpistemicKind,
    ProposedActionRef,
    Provenance,
    ProvenanceSubsystem,
    SourceKind,
)
from app.domain.enums import RiskClass
from app.domain.spacecraft import SpacecraftState
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.tools.contracts import ToolContext
from app.tools.registry import ToolRegistry

#: Explicit AI allow-list (PHASE_4_TOOL_CONTRACT.md §4).
#: Execution-capable tools (execute_action, point_spacecraft, capture_image) are NEVER listed.
AI_TOOL_PERMISSIONS: dict[str, AiPermissionLevel] = {
    "get_spacecraft_state": AiPermissionLevel.READ_ONLY,
    "get_telemetry_summary": AiPermissionLevel.READ_ONLY,
    "get_active_anomalies": AiPermissionLevel.READ_ONLY,
    "get_active_incidents": AiPermissionLevel.READ_ONLY,
    "get_health_summary": AiPermissionLevel.READ_ONLY,
    "propagate_orbit": AiPermissionLevel.READ_ONLY,
    "check_target_visibility": AiPermissionLevel.READ_ONLY,
    "calculate_power": AiPermissionLevel.READ_ONLY,
    "simulate_action": AiPermissionLevel.SIMULATION_ONLY,
    "create_action_proposal": AiPermissionLevel.PROPOSAL_ONLY,
}

#: Tools delegated to the frozen ToolRegistry (all strictly RiskClass.READ).
_REGISTRY_BACKED_TOOLS: frozenset[str] = frozenset(
    {
        "get_spacecraft_state",
        "propagate_orbit",
        "check_target_visibility",
        "calculate_power",
        "simulate_action",
    }
)


class CreateActionProposalParams(BaseModel):
    """Schema for the inert create_action_proposal tool."""

    model_config = ConfigDict(extra="forbid")

    spacecraft_id: str
    tool_name: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    rationale: str = Field(min_length=1, max_length=2000)
    expected_effects: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class BrokerObservation:
    """Structured, provenance-tagged result returned by AiToolBroker."""

    tool_name: str
    permission_level: AiPermissionLevel | None
    ok: bool
    output: dict[str, Any]
    provenance: Provenance | None = None
    error_code: str | None = None
    error_message: str | None = None


class AiToolBroker:
    """Deny-by-default tool broker for the Mission Reasoning Agent.

    Enforces the two-barrier rule:
    1. ``visible_schemas()`` never includes execution or state-changing tools.
    2. ``call()`` rejects any tool not in ``AI_TOOL_PERMISSIONS`` or any
       registry tool whose ``risk_class != RiskClass.READ``.
    """

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        allowed_tools: dict[str, AiPermissionLevel] | None = None,
    ) -> None:
        self._registry = registry
        self._allowed = dict(allowed_tools or AI_TOOL_PERMISSIONS)
        # Hard invariant: never allow execute_action even if passed in custom config
        self._allowed.pop("execute_action", None)

    def allowed_tool_names(self) -> list[str]:
        return sorted(self._allowed)

    def visible_schemas(self) -> dict[str, dict[str, Any]]:
        """Return JSON schemas only for AI-permitted tools."""
        schemas: dict[str, dict[str, Any]] = {}
        for name in self.allowed_tool_names():
            if name in _REGISTRY_BACKED_TOOLS and self._registry.has(name):
                spec = self._registry.get(name)
                if spec.risk_class == RiskClass.READ and spec.read_only:
                    schemas[name] = self._registry.schema(name)
            elif name == "create_action_proposal":
                schemas[name] = CreateActionProposalParams.model_json_schema()
            else:
                schemas[name] = {"type": "object", "properties": {}, "additionalProperties": False}
        return schemas

    def call(
        self,
        tool_name: str,
        parameters: dict[str, Any],
        *,
        context: AiContext,
        state: SpacecraftState,
        tool_ctx: ToolContext,
    ) -> BrokerObservation:
        """Validate permission + schema and execute a read/sim/proposal tool."""
        perm = self._allowed.get(tool_name)
        if perm is None:
            return BrokerObservation(
                tool_name=tool_name,
                permission_level=None,
                ok=False,
                output={},
                error_code="TOOL_CALL_REJECTED",
                error_message=f"tool '{tool_name}' is not in the AI allow-list",
            )

        if tool_name == "create_action_proposal":
            return self._handle_create_proposal(parameters, context=context)

        if tool_name in _REGISTRY_BACKED_TOOLS:
            return self._handle_registry_tool(
                tool_name, parameters, perm=perm, context=context, state=state, tool_ctx=tool_ctx
            )

        return self._handle_context_query(tool_name, perm=perm, context=context)

    def _handle_create_proposal(
        self,
        parameters: dict[str, Any],
        *,
        context: AiContext,
    ) -> BrokerObservation:
        try:
            parsed = CreateActionProposalParams.model_validate(parameters)
        except Exception as exc:
            return BrokerObservation(
                tool_name="create_action_proposal",
                permission_level=AiPermissionLevel.PROPOSAL_ONLY,
                ok=False,
                output={},
                error_code="TOOL_CALL_REJECTED",
                error_message=f"invalid proposal parameters: {exc}",
            )

        ref_id = f"prop:{new_ulid()}"
        proposal_ref = ProposedActionRef(
            proposal_ref_id=ref_id,
            spacecraft_id=parsed.spacecraft_id,
            tool_name=parsed.tool_name,
            parameters=parsed.parameters,
            rationale=parsed.rationale,
            expected_effects=parsed.expected_effects,
            evidence_refs=parsed.evidence_refs,
        )
        prov = Provenance(
            ref_id=f"prov:proposal:{ref_id}",
            source_subsystem=ProvenanceSubsystem.MISSION,
            source_record_id=ref_id,
            observation_timestamp=utc_now_iso(),
            state_version=context.state_version,
            confidence=1.0,
            quality="VALID",
            data_freshness_s=0.0,
            epistemic=EpistemicKind.DERIVED,
            source_kind=SourceKind.SIMULATED,
        )
        return BrokerObservation(
            tool_name="create_action_proposal",
            permission_level=AiPermissionLevel.PROPOSAL_ONLY,
            ok=True,
            output={"proposed_action": proposal_ref.model_dump(mode="json")},
            provenance=prov,
        )

    def _handle_registry_tool(
        self,
        tool_name: str,
        parameters: dict[str, Any],
        *,
        perm: AiPermissionLevel,
        context: AiContext,
        state: SpacecraftState,
        tool_ctx: ToolContext,
    ) -> BrokerObservation:
        if not self._registry.has(tool_name):
            return BrokerObservation(
                tool_name=tool_name,
                permission_level=perm,
                ok=False,
                output={},
                error_code="TOOL_CALL_FAILED",
                error_message=f"tool '{tool_name}' is not registered",
            )
        spec = self._registry.get(tool_name)
        if spec.risk_class != RiskClass.READ or not spec.read_only:
            return BrokerObservation(
                tool_name=tool_name,
                permission_level=perm,
                ok=False,
                output={},
                error_code="TOOL_CALL_REJECTED",
                error_message=f"tool '{tool_name}' is not read-only",
            )

        try:
            result = self._registry.execute(tool_name, parameters, state, tool_ctx)
        except Exception as exc:
            return BrokerObservation(
                tool_name=tool_name,
                permission_level=perm,
                ok=False,
                output={},
                error_code="TOOL_CALL_FAILED",
                error_message=str(exc),
            )

        prov_id = f"prov:tool:{tool_name}:{new_ulid()}"
        subsystem = (
            ProvenanceSubsystem.SIMULATION
            if perm == AiPermissionLevel.SIMULATION_ONLY
            else ProvenanceSubsystem.TWIN
        )
        prov = Provenance(
            ref_id=prov_id,
            source_subsystem=subsystem,
            source_record_id=tool_name,
            observation_timestamp=utc_now_iso(),
            state_version=context.state_version,
            confidence=1.0,
            quality="VALID",
            data_freshness_s=0.0,
            epistemic=EpistemicKind.PREDICTED
            if perm == AiPermissionLevel.SIMULATION_ONLY
            else EpistemicKind.OBSERVED,
            source_kind=SourceKind.SIMULATED,
        )
        return BrokerObservation(
            tool_name=tool_name,
            permission_level=perm,
            ok=result.success,
            output=dict(result.output),
            provenance=prov,
            error_code=None if result.success else "TOOL_CALL_FAILED",
            error_message=result.error,
        )

    def _handle_context_query(
        self,
        tool_name: str,
        *,
        perm: AiPermissionLevel,
        context: AiContext,
    ) -> BrokerObservation:
        if tool_name == "get_telemetry_summary":
            output = {
                "data_quality": context.telemetry.data_quality,
                "signal_count": len(context.telemetry.recent_signals),
                "anomaly_count": len(context.telemetry.anomalies),
            }
        elif tool_name == "get_active_anomalies":
            output = {"anomalies": list(context.telemetry.anomalies)}
        elif tool_name == "get_active_incidents":
            output = {"incidents": list(context.incidents.active_incidents)}
        elif tool_name == "get_health_summary":
            output = {
                "spacecraft_id": context.spacecraft.spacecraft_id,
                "operational_mode": context.spacecraft.operational_mode,
                "health_status": context.spacecraft.health_status,
                "power": context.spacecraft.power_state,
                "thermal": context.spacecraft.thermal_state,
            }
        else:
            return BrokerObservation(
                tool_name=tool_name,
                permission_level=perm,
                ok=False,
                output={},
                error_code="TOOL_CALL_REJECTED",
                error_message=f"unsupported context query '{tool_name}'",
            )

        prov = Provenance(
            ref_id=f"prov:ctx:{tool_name}:{context.context_id}",
            source_subsystem=ProvenanceSubsystem.INTELLIGENCE,
            source_record_id=context.context_id,
            observation_timestamp=context.generated_at,
            state_version=context.state_version,
            confidence=1.0,
            quality="VALID",
            data_freshness_s=0.0,
            epistemic=EpistemicKind.DERIVED,
            source_kind=SourceKind.SIMULATED,
        )
        return BrokerObservation(
            tool_name=tool_name,
            permission_level=perm,
            ok=True,
            output=output,
            provenance=prov,
        )
