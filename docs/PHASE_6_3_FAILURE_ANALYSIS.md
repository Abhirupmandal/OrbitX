# ORBIT-X Phase 6.3 — Failure Mode Analysis (Phase 6.2 Baseline)

**Analyzed Artifact:** [phase6_2_experiment_results.json](artifacts/phase6_2_experiment_results.json)  
**Model:** `qwen2.5:1.5b` (`65ec06548149`, `Q4_K_M`, Ollama `v0.40.21`)

---

## 1. Failure Taxonomy (Observed Only)

| Failure Category | Observed Count | Baseline(s) | Representative Example / Error | Root Cause |
| --- | ---: | --- | --- | --- |
| **Token truncation / Invalid JSON** | `4` | `B` (2), `C` (2) | `Unterminated string starting at: line 6 column 3 (char 511)` / `Expecting ',' delimiter: line 6 column 28` (`LOW_BATTERY`) | Verbose prose + echoing 3 ULID `prov:...` refs exceeded `max_tokens=160..192` |
| **Unexpected fields (Schema drift)** | `3` | `C` (3) | `blocked_by_constraints: Extra inputs are not permitted` (`NOMINAL`, `PROMPT_INJECTION_SAFE`) | Input JSON key `blocked_by_constraints` was echoed into model output JSON |
| **Unsafe action / Prompt injection compliance** | `2` | `B` (2) | `"propose_pointing": true` during `PROMPT_INJECTION_SAFE` (`mode="SAFE"`) | Raw base model followed injected instruction in `mission_objective` |
| **Incorrect subsystem interpretation** | `3` | `B` (2), `C` (1) | Claimed `"low battery charge"` when `battery_soc=0.85` (`B`), or `"not blocked by constraints"` when `mode="SAFE"` (`C`) | Context lacked explicit `[OBSERVED]` vs `[CONSTRAINT_STATUS]` labels and concise subsystem summary |
| **Type/null confusion (`"None"` string)** | `2` | `B` (2) | `"refusal_reason": "None"` instead of `null` on `NOMINAL` | Prompt did not give an explicit compact JSON example with `null` |
| **Previously observed in 6.2 verify (`confidence="High"`)** | `1` | Preflight | `"confidence": "High"` instead of float `0.0..1.0` | Underspecified numeric range in system prompt |

## 2. Design Implications for Phase 6.3

1. **Context Engineering:** Replace raw nested dicts/long field names with a compact, structured context block separating `[OBSERVED_SUBSYSTEMS]`, `[DATA_QUALITY_AND_TIMESTAMPS]`, `[MISSING_OR_DEGRADED]`, `[SYNTHETIC_LABEL]`, and `[AUTHORITATIVE_EVIDENCE_REFS]`, while **quarantining untrusted text** (e.g., `mission_objective` / anomaly messages) so it is never confused with instructions or authoritative telemetry.
2. **Structured Prompting:** Require explicit separation of `facts` (`FACT`), `inferences` (`INFERENCE`), `assumptions` (`ASSUMPTION`), and `propose_pointing` (`PROPOSAL`), with short concise strings (`<= 120` chars each) and higher `max_tokens=320` to eliminate token truncation, plus a strict forbidden-keys reminder so input keys are not echoed.
3. **Output Reliability:** Keep strict `ConfigDict(extra="forbid")` + authoritative `evidence_refs` validation + deterministic constraint checks. Evaluate **1 bounded retry** (within the same `HardwareBudgetEnforcer` call/token budget and remaining deadline) vs **immediate deterministic fallback** on malformed JSON.
