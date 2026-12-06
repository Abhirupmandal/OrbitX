# ORBIT-X — Phase 6.2: Real Local Model Inference & Controlled Evaluation

**Branch:** `feature/phase-6-2-real-local-inference`  
**Previous Baseline:** `811c124` (Phase 6.1.1)  
**Selected Local Model:** `qwen2.5:1.5b` (`65ec06548149`, `Q4_K_M`, `986 MB`, `Apache-2.0`) via Ollama `v0.40.21` on `F:/`

---

## 1. Architecture Summary

- **Single Specialist Integration:** Only `agent.mission_reasoning` (`mission_synthesis`) invokes the local model (`OllamaModelAdapter`), and only when `enable_live_local_models=True` and `AdaptiveModelRouter` selects `provider="ollama"`. All other specialists remain deterministic tool-backed.
- **Bounded Execution & Budget Enforcement:** Calls run through `BoundedInferenceExecutor` (`execution_boundary="NATIVE_TIMEOUT"`, `timeout_s=hw_budget.max_inference_time_s`) with atomic `HardwareBudgetEnforcer` reservation and idempotent release.
- **Strict Validation & Safety Preservation:**
  - Deterministic safety/constraint checks (`SAFE` mode, `attitude.valid`, `battery_soc < 0.30`, `link != UP`, `thermal != NOMINAL`, upstream blockers) run before and independently of model output.
  - Model output must pass `_LocalReasoningPayload` (`ConfigDict(extra="forbid")`), authoritative `evidence_refs` grounding checks, and unsafe-action checks. Any violation routes safely to deterministic fallback.
  - `SpacecraftState` mutation and `ExecutionGate` bypass remain impossible.

## 2. First Verified Real Local Invocation

Captured via [verify_local_inference.py](file:///f:/ORBIT_X/backend/scripts/verify_local_inference.py):
- **Trace ID:** `01m94e7xh1559jg810dmvk75t9`
- **Model / Provider / Quantization:** `qwen2.5:1.5b-q4` (`65ec06548149`) / `ollama` / `Q4_K_M`
- **Measured Tokens:** `input_tokens=88`, `output_tokens=90` (`token_source="MEASURED"`)
- **Latency:** `48760.986 ms` (first warm generation after cold load; subsequent warm trials averaged `~5.45s`)
- **Status / Boundary / Validation:** `SUCCESS` / `NATIVE_TIMEOUT` / `VALID` (`fallback_used=False`)
- **GPU VRAM (`nvidia-smi`):** `1787 MiB` total used (`4215 MiB` free) vs `470 MiB` idle baseline (`+1317 MiB`); `ollama.exe` RAM: `54.2 MB`.

## 3. Repository Hosting Note

Per explicit user decision, `origin` remains GitHub (`https://github.com/Abhirupmandal/OrbitX.git`).
