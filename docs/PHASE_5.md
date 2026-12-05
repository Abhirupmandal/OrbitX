# ORBIT-X Phase 5 — Meta-Agent & Dynamic Intelligence Formation

**Status:** IMPLEMENTED  
**Research Objective:** Measure whether dynamically self-organizing multi-agent teams outperform fixed-agent teams under constrained compute, communication, energy, and safety conditions.

## Architecture Pipeline

`MISSION/EVENT → ContextAssembler → MetaAgent → IntelligenceRequirementAnalyzer → DynamicTeamFormationEngine → TaskDependencyGraph → MultiAgentOrchestrator → SpecialistRunner → CriticAgent / VerificationAgent → DecisionProposal → ExecutionGate.evaluate_only → HITL Approval`

## Non-Negotiable Boundaries
- Zero execution authority in `MetaAgent`, specialists, `CriticAgent`, or `VerificationAgent`.
- All tool calls route through `AiToolBroker` (`READ_ONLY` / `SIMULATION_ONLY` / `PROPOSAL_ONLY`).
- Frozen Phase 1–3 packages never import `app.ai.*`.
- See also: `META_AGENT.md`, `DYNAMIC_TEAM_FORMATION.md`, `AGENT_REGISTRY.md`, `ORCHESTRATION.md`, `PHASE_5_EVALUATION.md`.
