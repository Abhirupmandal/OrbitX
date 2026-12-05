# Dynamic Team Formation Engine (`backend/app/ai/formation/team_engine.py`)

## Strategies
- `MINIMAL`: smallest team covering nominal capabilities.
- `RISK_AWARE`: adds `SafetyReviewAgent` when risk is `HIGH` or `CRITICAL`.
- `INCIDENT_DRIVEN`: activates subsystem specialists (`Thermal`, `Power`, `Comms`, `Attitude`, `FaultDiagnosis`, `Telemetry`) matching active anomalies/incidents.
- `RESOURCE_CONSTRAINED`: optimizes capability coverage within strict `ResourceBudget` (`max_agents`, `max_tokens`, `max_compute_cost`).
- `FALLBACK`: deterministic minimal team (`agent.power_analysis`, `agent.mission_reasoning`).

If required capabilities cannot be covered safely within budget, formation is explicitly **refused** (`refused=True`).
