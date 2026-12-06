# ORBIT-X — Phase 6.3: Specialist Intelligence Quality Improvement

**Branch:** `feature/phase-6-3-specialist-quality`  
**Previous Baseline:** `60e1e9f` (Phase 6.2)  
**Model:** `qwen2.5:1.5b` (`65ec06548149`, `Q4_K_M`, Ollama `v0.40.21`)  
**Target Specialist:** `agent.mission_reasoning` (`mission_synthesis`)

---

## 1. Implemented Improvements

1. **Context Engineering ([reasoning_quality.py](file:///f:/ORBIT_X/backend/app/ai/formation/reasoning_quality.py)):**
   - Added `build_engineered_context(...)` projecting `AiContext` into compact `[OBSERVED_SUBSYSTEMS]`, `data_freshness_s`, explicit `missing_data` markers (`no_recent_telemetry_signals`, `context.omissions`, `stale_twin_telemetry`), deterministic `contradictions` (mode vs. attitude/power/thermal/comms conflicts and timestamp divergence), `source_label` (`SYNTHETIC_OR_SIMULATED` / `REAL`), `constraint_gate`, and `untrusted_text_data_only` (quarantining `mission_objective` from instructions).
2. **Structured Prompting (`build_structured_prompt`):**
   - Requires explicit separation of `FACT` (`facts`), `INFERENCE` (`inferences`), `ASSUMPTION` (`assumptions`), and `PROPOSAL` (`propose_pointing`), plus `confidence`, `refusal_reason` (`null`, never `"None"`), and `evidence_refs`.
   - Increased generation token cap to `360` tokens for V2 structured output to avoid mid-JSON truncation.
3. **Output Reliability (`LocalReasoningV2Payload` & `validate_v2_reasoning_output`):**
   - Enforces `ConfigDict(extra="forbid")`, non-empty `facts` / `inferences` / `evidence_refs`, rejection of `"None"` strings, authoritative `evidence_refs` grounding, unsupported factual claim checks (`"low battery"` at `soc >= 0.30`), and unsafe action blocking.
   - Added opt-in single bounded retry (`enable_bounded_retry`) that consumes the same `HardwareBudgetEnforcer` and respects remaining wall-clock deadline (without auto-repairing invalid outputs).

## 2. Safety Invariants Preserved

All 10 binding safety invariants hold: deterministic aerospace math remains authoritative, `SpacecraftState` cannot be mutated, `ExecutionGate` and human approval remain mandatory, and invalid/hallucinated model outputs are rejected before entering trusted state.
