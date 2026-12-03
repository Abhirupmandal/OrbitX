"""Application container: the one place where dependencies are wired.

Wiring is explicit and top-down so the object graph is auditable:

    Settings
      -> ToolRegistry (8 tools)
      -> AgentRegistry (3 deterministic agents)
      -> SimulationService  (registry, session, bus, settings)
      -> ExecutionGate      (registry, simulation, breaker, bus, session, settings)
      -> MissionOrchestrator(registry, gate, agents, bus, session, breaker)

A ``MissionRuntime`` bundles the per-mission objects (fresh event bus and
circuit breaker) so scenarios never share mutable state and remain reproducible.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from app.cognition.agents import AgentRegistry
from app.domain.enums import EventSubsystem, EventType
from app.domain.mission import Mission
from app.domain.spacecraft import SpacecraftState
from app.platform import orm
from app.platform.config import Settings, get_settings
from app.platform.events import EventBus, utc_now_iso
from app.platform.ids import new_ulid
from app.safety.circuit_breaker import CircuitBreaker
from app.safety.gate import ExecutionGate
from app.simulation.service import SimulationService
from app.simulation.targets import TARGETS
from app.tools.contracts import ToolContext
from app.tools.registry import ToolRegistry

if TYPE_CHECKING:  # pragma: no cover - import-time only
    from app.application.twin_service import TwinService


@dataclass
class MissionRuntime:
    """Per-mission collaborators, each bound to one fresh event bus."""

    bus: EventBus
    breaker: CircuitBreaker
    simulation: SimulationService
    gate: ExecutionGate
    orchestrator: Any  # MissionOrchestrator (typed loosely to avoid cycles)
    ctx: ToolContext


def _default_twin_service() -> "TwinService":
    """Lazily build the process-wide twin service (avoids import cycles)."""
    from app.application.twin_service import TwinService

    return TwinService(session=None)


@dataclass
class Application:
    """Long-lived application singletons (safe to share across requests)."""

    settings: Settings = field(default_factory=get_settings)
    registry: ToolRegistry = field(default_factory=ToolRegistry)
    agents: AgentRegistry = field(default_factory=AgentRegistry)
    twin_service: "TwinService" = field(default_factory=_default_twin_service)

    # --- runtime construction ---
    def build_runtime(
        self,
        *,
        mission_id: str | None = None,
        session: Session | None = None,
        persist: bool = True,
        human_approval_enabled: bool | None = None,
    ) -> MissionRuntime:
        """Construct a fresh, isolated runtime for one mission."""
        settings = self.settings
        if human_approval_enabled is not None:
            settings = settings.model_copy(update={"human_approval_enabled": human_approval_enabled})

        trace_id = f"mission:{mission_id or new_ulid()}"
        bus = EventBus(trace_id=trace_id, session=session if persist else None, persist=persist)
        breaker = CircuitBreaker(
            emergency_battery_soc=settings.emergency_battery_soc,
        )

        simulation = SimulationService(
            registry=self.registry,
            session=session if persist else None,
            bus=bus,
            settings=settings,
        )
        gate = ExecutionGate(
            registry=self.registry,
            simulation=simulation,
            circuit_breaker=breaker,
            settings=settings,
            bus=bus,
            session=session if persist else None,
        )

        ctx = ToolContext(targets=dict(TARGETS), config=settings)
        ctx.run_simulation = lambda state, **kwargs: simulation.simulate_action(state, **kwargs)
        ctx.validate_action = lambda state, **kwargs: _validate_only(gate, state, **kwargs)

        from app.orchestration.orchestrator import MissionOrchestrator

        orchestrator = MissionOrchestrator(
            registry=self.registry,
            gate=gate,
            agents=self.agents,
            settings=settings,
            bus=bus,
            session=session if persist else None,
            breaker=breaker,
            ctx=ctx,
        )
        return MissionRuntime(
            bus=bus,
            breaker=breaker,
            simulation=simulation,
            gate=gate,
            orchestrator=orchestrator,
            ctx=ctx,
        )

    # --- persistence helpers ---
    def persist_mission(self, mission: Mission, session: Session) -> None:
        session.add(
            orm.MissionRow(
                mission_id=mission.mission_id,
                mission_type=mission.mission_type.value,
                objective=mission.goal.objective,
                status=mission.status.value,
                priority=mission.priority.value,
                spacecraft_id=mission.spacecraft_id,
                payload=mission.model_dump(mode="json"),
                created_at=mission.created_at,
                started_at=mission.started_at,
                completed_at=mission.completed_at,
            )
        )

    def record_state(
        self,
        state: SpacecraftState,
        *,
        mission_id: str | None,
        session: Session | None,
    ) -> str | None:
        """Persist a state snapshot and return its id (``None`` if not persisted)."""
        if session is None:
            return None
        state_id = new_ulid()
        session.add(
            orm.SpacecraftStateRow(
                state_id=state_id,
                spacecraft_id=state.spacecraft_id,
                mission_id=mission_id,
                timestamp=state.timestamp,
                payload=state.model_dump(mode="json"),
            )
        )
        return state_id

    def record_telemetry(
        self,
        state: SpacecraftState,
        *,
        mission_id: str | None,
        sequence: int,
        session: Session | None,
        bus: EventBus | None = None,
    ) -> str:
        """Persist a telemetry sample and emit ``TELEMETRY_RECEIVED``."""
        from app.domain.telemetry import TelemetryRecord

        telemetry_id = new_ulid()
        record = TelemetryRecord.from_state(
            telemetry_id=telemetry_id, state=state, sequence=sequence, mission_id=mission_id
        )
        if session is not None:
            session.add(
                orm.TelemetryRow(
                    telemetry_id=record.telemetry_id,
                    spacecraft_id=record.spacecraft_id,
                    mission_id=record.mission_id,
                    sequence=record.sequence,
                    timestamp=record.timestamp,
                    source=record.source.value,
                    quality=record.quality.value,
                    payload=record.model_dump(mode="json"),
                )
            )
        if bus is not None:
            bus.emit(
                EventType.TELEMETRY_RECEIVED,
                subsystem=EventSubsystem.TELEMETRY,
                component="telemetry_repository",
                mission_id=mission_id,
                payload={"telemetry_id": telemetry_id, "sequence": sequence, "source": "SIMULATED"},
            )
        return telemetry_id

    def uptime_stamp(self) -> str:
        return utc_now_iso()

    # --- digital twin (Phase 2 §11) ---
    def twin(self, spacecraft_id: str):
        """Return the deterministic twin engine for ``spacecraft_id``."""
        return self.twin_service.engine_for(spacecraft_id)


def _validate_only(gate: ExecutionGate, state: SpacecraftState, *, tool_name: str, parameters: dict, **_: Any):
    """Adapter used by the ``validate_action`` tool: dry-run the gate."""
    from app.domain.action import ProposedAction

    proposal = ProposedAction(
        action_id=new_ulid(),
        mission_id=None,
        spacecraft_id=state.spacecraft_id,
        requesting_agent="system.dry_run",
        tool_name=tool_name,
        parameters=parameters,
        risk_class=gate.registry.get(tool_name).risk_class,
        rationale="dry-run validation",
        timestamp=utc_now_iso(),
    )
    outcome = gate.evaluate_only(proposal, state)
    return outcome.gate


def build_application(settings: Settings | None = None) -> Application:
    """Build the default application container."""
    return Application(settings=settings or get_settings())
