"""Phase 4 AI application service: orchestrates context -> reasoning -> gate validation."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

from app.ai.context import ContextAssembler
from app.ai.contracts import AiContext, AiRunTrace, ContextTrigger, DecisionProposal
from app.ai.model import DeterministicFallbackModelAdapter, ModelInterface
from app.ai.runtime import AgentRuntime
from app.ai.tools import AiToolBroker
from app.ai.validation import DecisionProposalValidator
from app.domain.agent import AgentCard
from app.domain.mission import Mission
from app.domain.spacecraft import SpacecraftState
from app.safety.gate import ExecutionGate
from app.tools.contracts import ToolContext
from app.tools.registry import ToolRegistry


@dataclass
class AiService:
    """Stateless-core + append-only proposal/trace store for Phase 4."""

    registry: ToolRegistry
    model: ModelInterface = field(default_factory=DeterministicFallbackModelAdapter)
    assembler: ContextAssembler = field(default_factory=ContextAssembler)
    proposals: dict[str, DecisionProposal] = field(default_factory=dict)
    traces: list[AiRunTrace] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._broker = AiToolBroker(self.registry)
        self._runtime = AgentRuntime(broker=self._broker, model=self.model)
        self._validator = DecisionProposalValidator(self.registry)

    def assemble_context(
        self,
        *,
        state: SpacecraftState,
        mission: Mission,
        state_version: int = 0,
        trigger: ContextTrigger = ContextTrigger.OPERATOR,
        recent_signals: Sequence[dict[str, Any]] = (),
        anomalies: Sequence[dict[str, Any]] = (),
        incidents: Sequence[dict[str, Any]] = (),
        correlations: Sequence[dict[str, Any]] = (),
        priorities: Sequence[dict[str, Any]] = (),
    ) -> AiContext:
        return self.assembler.assemble(
            state=state,
            mission=mission,
            state_version=state_version,
            trigger=trigger,
            recent_signals=recent_signals,
            anomalies=anomalies,
            incidents=incidents,
            correlations=correlations,
            priorities=priorities,
            available_tools=self._broker.allowed_tool_names(),
        )

    def propose(
        self,
        *,
        state: SpacecraftState,
        mission: Mission,
        gate: ExecutionGate,
        tool_ctx: ToolContext,
        agent_card: AgentCard | None = None,
        state_version: int = 0,
        trigger: ContextTrigger = ContextTrigger.OPERATOR,
        recent_signals: Sequence[dict[str, Any]] = (),
        anomalies: Sequence[dict[str, Any]] = (),
        incidents: Sequence[dict[str, Any]] = (),
    ) -> tuple[AiContext, DecisionProposal, AiRunTrace]:
        """Assemble context, run MissionReasoningAgent, and validate via ExecutionGate."""
        context = self.assemble_context(
            state=state,
            mission=mission,
            state_version=state_version,
            trigger=trigger,
            recent_signals=recent_signals,
            anomalies=anomalies,
            incidents=incidents,
        )
        run_res = self._runtime.run(context=context, state=state, tool_ctx=tool_ctx)
        outcome = self._validator.evaluate(
            run_res.proposal,
            state=state,
            mission=mission,
            gate=gate,
            agent_card=agent_card,
        )
        self.proposals[outcome.proposal.proposal_id] = outcome.proposal
        self.traces.append(run_res.trace)
        return context, outcome.proposal, run_res.trace

    def list_proposals(self) -> list[DecisionProposal]:
        return list(reversed(list(self.proposals.values())))

    def get_proposal(self, proposal_id: str) -> DecisionProposal | None:
        return self.proposals.get(proposal_id)

    def list_traces(self) -> list[AiRunTrace]:
        return list(reversed(self.traces))
