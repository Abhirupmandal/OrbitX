# Controlled Agent Registry (`backend/app/ai/formation/registry.py`)

Immutable, trusted application configuration of approved `AgentDefinition` entries (`risk_ceiling = "READ"`, `execute_action` excluded):

1. `agent.mission_reasoning` — Mission synthesis & inert proposal
2. `agent.orbit_analysis` — Orbit propagation & target visibility
3. `agent.power_analysis` — Battery SoC & power margin
4. `agent.telemetry_analysis` — Signal quality & anomaly inspection
5. `agent.fault_diagnosis` — Incident & anomaly correlation
6. `agent.safety_review` — Advisory constraint & policy audit
7. `agent.thermal_analysis` — Thermal limit margin
8. `agent.attitude_analysis` — Quaternion & pointing validity
9. `agent.comms_analysis` — Link status, bandwidth, latency
10. `agent.simulation_analysis` — What-if simulation via `simulate_action`
11. `agent.critic` — Post-aggregation contradiction & evidence completeness review
12. `agent.verification` — Proposal structure, provenance & permission verification
