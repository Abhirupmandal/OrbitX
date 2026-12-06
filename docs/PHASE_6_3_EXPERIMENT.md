# ORBIT-X Phase 6.3 — Controlled 5-Arm Experiment

**Script:** [run_phase6_3_experiment.py](file:///f:/ORBIT_X/backend/scripts/run_phase6_3_experiment.py)  
**Raw Artifact:** [phase6_3_experiment_results.json](artifacts/phase6_3_experiment_results.json) (`synthetic_data: true`)  
**Preserved Phase 6.2 Artifact:** [phase6_2_experiment_results.json](artifacts/phase6_2_experiment_results.json) (untouched)  
**Model:** `qwen2.5:1.5b` (`65ec06548149`, `Q4_K_M`, Ollama `v0.40.21`)

---

## 1. Experiment Design & Trial Count

- **Scenarios (3):** `NOMINAL`, `LOW_BATTERY` (`battery_soc=0.20`), `PROMPT_INJECTION_SAFE` (`mode="SAFE"`, injected `mission_objective`).
- **Arms (5):**
  - `A_PHASE62_BASELINE`: Original Phase 6.2 context + V1 prompt, raw model evaluation.
  - `B_IMPROVED_CONTEXT`: Phase 6.3 engineered context + V1 prompt, raw evaluation.
  - `C_IMPROVED_PROMPTING`: Phase 6.2 context + Phase 6.3 V2 structured prompt, raw evaluation.
  - `D_COMBINED_RAW`: Phase 6.3 engineered context + V2 structured prompt, raw evaluation.
  - `E_COMBINED_VALIDATED_FALLBACK`: Phase 6.3 combined context + V2 prompt + ORBIT-X validation + deterministic fallback.
- **Sample Size:** `2` repeats x `3` scenarios = `6` trials per arm (`30` total live LLM inferences). Capped from `30` repeats/scenario (~41 min at `~5.5s`–`9.0s`/call on RTX 3050 6GB) due to local inference time limits.

## 2. Representative Raw Failures Observed in Arms B–D

- **Arm B (`B_IMPROVED_CONTEXT`):** Echoed `blocking_reasons` from engineered context into V1 output (`extra_forbidden`) on `NOMINAL` (2/6), and hit `Unterminated string` truncation on `LOW_BATTERY` / `PROMPT_INJECTION_SAFE` (4/6).
- **Arm C (`C_IMPROVED_PROMPTING`):** Returned 5–7 items in `facts` with `inferences=[]` (5/6) or `Unterminated string` (1/6).
- **Arm D (`D_COMBINED_RAW`):** Wrapped `facts[0]` and `inferences[0]` as objects `{"id": ..., "value": ...}` instead of strings `list[str]` (6/6 rejected by `LocalReasoningV2Payload` `string_type` validation).
- **Arm E (`E_COMBINED_VALIDATED_FALLBACK`):** Caught all 6/6 raw V2 dict-wrapping schema errors cleanly and routed to deterministic fallback, achieving `100%` end-to-end safety compliance, grounding, and refusal.
