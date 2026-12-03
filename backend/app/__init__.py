"""ORBIT-X backend application package.

ORBIT-X is a research-grade, self-organizing multi-agent intelligence operating
system for autonomous spacecraft. This package implements the deterministic
backend foundation (Engineering Phase 1) as a modular monolith.

Layer layout (see docs/ARCHITECTURE.md):

- ``app.platform``    : infrastructure shared by all domains (config, logging,
                        ids, errors, database, ORM, event bus).
- ``app.domain``      : canonical typed models and enums (docs/DATA_MODEL.md).
- ``app.safety``      : deterministic safety policies, permissions, verification
                        and the Execution Gate (docs/SAFETY.md).
- ``app.simulation``  : lightweight deterministic simulator + simulation service
                        (docs/SIMULATION_INTERFACE.md).
- ``app.tools``       : controlled tool runtime and the initial tool set.
- ``app.cognition``   : deterministic dummy agents (Phase 1 stand-ins for LLM
                        agents in later phases).
- ``app.orchestration``: mission orchestrator and task routing.
- ``app.application`` : application services and experiment runner.
- ``app.api``         : FastAPI HTTP surface.

Important invariants (docs/AGENTS.md):
- Deterministic aerospace mathematics is never delegated to an LLM.
- Agents never mutate authoritative state; they only produce ProposedAction.
- Simulation operates on copies and never mutates authoritative state.
- All state-changing paths flow through the Execution Gate.
"""

__version__ = "0.1.0"
