# ORBIT-X Research Design

Status: **Phase 0 — Research protocol design. Nothing here is implemented or benchmarked yet.**

---

## 1. Research question

> **Can a dynamically self-organizing multi-agent architecture outperform fixed-agent
> architectures for autonomous spacecraft operations under constrained compute,
> communication, energy, and safety conditions?**

The hypothesis: when missions vary in difficulty and fault conditions, an architecture that
forms and reforms teams *per mission* (and *per situation*) achieves higher mission success,
better recovery, and lower resource use than any fixed team — without sacrificing safety.

This document defines how that hypothesis will eventually be tested. No baselines are run in
Phase 0; the architecture to support them is defined in [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## 2. Baselines (A–H)

| ID | Baseline | Notes |
| --- | --- | --- |
| A | Single LLM / single agent | One generalist agent, no team |
| B | Static multi-agent | Fixed roster for every mission (e.g., always Mission+Orbit+Power+...) |
| C | Static multi-agent + RAG | B + retrieval over ops knowledge |
| D | Static multi-agent + Debate/Critic | B + critic/debate between agents |
| E | **Adaptive multi-agent** | Meta-Agent forms team per mission (core ORBIT-X mechanic) |
| F | Adaptive multi-agent + LoRA | E + fine-tuned small models per role |
| G | Adaptive multi-agent + Quantization | E + quantized models (lightweight deployment) |
| H | **Full ORBIT-X** | E + RAG + critic + memory + safety + simulation-driven replanning |

Baselines are deliberately incremental so differences are attributable. E and H are the
research focus; A–D are controls.

---

## 3. Evaluation protocol (design)

- **Scenarios:** versioned scenario library (nominal, single faults, multi-fault, comms
  constrained, energy constrained). Each scenario has a defined success criteria set.
- **Seed discipline:** every run seeds all stochastic elements (sensor noise, fault onset,
  model sampling where permitted). Same seed + same config ⇒ same outcome (tolerance-based).
- **Repetitions:** multiple seeds per (baseline, scenario) cell; report mean ± spread.
- **One run = one trace:** full event/trace capture for post-hoc analysis.
- **Controlled confounds:** same simulator version, same hardware collection, same tool
  implementations across baselines; only the *organization* of intelligence differs.
- **No leakage:** RAG corpora fixed and versioned; models pinned.

---

## 4. Metrics

Primary:

- **Mission Success** (defined per scenario via success criteria)
- **Fault Detection Accuracy** / **Fault Diagnosis Accuracy**
- **Recovery Success** (recovery-plan success rate)
- **Planning Quality** (plan validity + goal coverage; verifier-scored, human-audited sample)
- **Safety Violations** (count) — a hard constraint; fewer is better but never tolerated
- **Human Interventions** (count)

Resource & operational:

- **Latency** (decision → action), **Replanning Count**
- **Model Calls**, **Token Usage**
- **CPU Usage**, **RAM Usage**, **GPU/VRAM Usage**
- **Estimated Energy Consumption** (compute-derived)
- **Communication Usage** (simulated comms budget spent)
- **Confidence Calibration** (reliability diagram, Brier score of self-reported confidence)
- **Resource Utilization** (team size, tool calls, memory writes)

Each metric has a canonical definition + unit (schema `Metric` in
[`DATA_MODEL.md`](DATA_MODEL.md#226-metric)) so comparisons across baselines are apples-to-apples.

---

## 5. Reproducibility requirements

Every mission run produces structured experiment metadata. Required fields:

| Field | Meaning |
| --- | --- |
| `mission_id` | run identity |
| `scenario_id` + version | scenario identity |
| `agents_selected` | final roster (+ timeline of formations) |
| `model_configuration` | provider, model, quantization, temperature, seeds |
| `initial_state` | canonical snapshot |
| `final_state` | canonical snapshot |
| `faults` | injected/emergent faults with onset and parameters |
| `actions` | all gate-approved actions (with gate results) |
| `metrics` | metric values per the metric catalog |
| `mission_success` | boolean |
| `random_seeds` | all seeds used |
| `config_version` | resolved config hash |
| `simulator_version` | sim engine + version |
| `tool_versions` | tool implementations hash |
| `dataset_version` | RAG/scenario corpus version |
| `hardware` | CPU/GPU/RAM (collected, not asserted) |
| `environment` | OS, Python, key lib versions |
| `timestamps` | start/end UTC |

Example envelope (normative shape, not exhaustive):

```json
{
  "mission_id": "01J...",
  "scenario_id": "scn/low_battery_v1",
  "agents_selected": ["mission", "orbit", "power", "fault_diagnosis", "recovery"],
  "model_configuration": {"provider": "ollama", "model": "qwen2.5:3b-instruct-q4_K_M"},
  "initial_state": {},
  "final_state": {},
  "faults": [{"type": "battery", "onset_s": 900, "severity": "HIGH"}],
  "actions": [],
  "metrics": {"mission_success": true, "safety_violations": 0, "latency_ms": 420},
  "mission_success": true
}
```

Artifacts are stored under `experiments/runs/<run_id>/` with the config, event log, trace,
and metrics — everything needed to replay or audit a run.

---

## 6. Dataset strategy

Candidate external resources (evaluated; **nothing is downloaded in Phase 0**, and no
copyrighted content enters the repo without verification):

| Dataset | Source | Purpose | License | Format | Size (approx) | ORBIT-X use | Limitations |
| --- | --- | --- | --- | --- | --- | --- | --- |
| OPS-SAT telemetry/data | ESA | Real spacecraft telemetry, ops experiment data | ESA-specific terms; check per asset | CSV/parquet/API | varies | Real-data validation, anomaly patterns, semantic-memory corpus | Access/registration; some assets restricted; licensing per asset |
| ESA anomaly detection challenge datasets (e.g., SMAP/MSL benchmark telemetry) | ESA / NASA (challenge data) | Anomaly detection benchmarking | Challenge terms (research) | CSV | small–medium | Baseline anomaly-detection validation | Not full-vehicle state; challenge terms |
| NASA spacecraft anomaly/telemetry public data | NASA (e.g., PDS, public challenge sets) | Real anomaly patterns, telemetry | NASA public use terms | CSV/JSON | varies | Validation, corpus, fault-injection realism | Incomplete coverage; per-set terms |
| NASA SPICE data | NASA NAIF | Ephemerides, frames, geometry | NASA public (free) | SPK/PCK/FK | large | Frame/ephemeris correctness for sim | Data volume; tooling (spiceypy) needed |
| Synthetic ORBIT-X telemetry | ORBIT-X itself | Self-generated labeled data | Project-owned | CSV/parquet | as needed | Primary training/eval data; always labeled synthetic | Not real; must never be presented as real |

Rules:
- Only redistribute datasets whose license explicitly permits redistribution; otherwise link
  and document access, keep data out of the repo.
- Provenance (`source`, `license`, `version`, `hash`) is stored with every dataset reference.
- Synthetic data is always `synthetic: true` and clearly named (e.g., `syn_orbitx_battery_v1`).

---

## 7. Model strategy

ORBIT-X is **model-agnostic**. No provider is hard-coded.

### 7.1 Abstractions (specified in Phase 0, implemented later)

```
Model                  # capabilities, context window, quantization level, resource profile
ModelProvider          # adapter: local-transformers | ollama | vllm | optional remote API
ModelRouter            # maps InferenceRequest -> Model given routing policy
InferenceRequest       # messages, task type, latency class, criticality, budget
InferenceResponse      # content, usage (tokens), latency, provider, model_id, confidence hint
ModelCapabilities      # reasoning, tool use, structured output, context size
ResourceRequirements   # VRAM/RAM footprint, quantization, CPU fallback
```

### 7.2 Router considerations (future)

- task complexity (simple tool call vs deep recovery planning)
- latency class (realtime telemetry decisions vs offline analysis)
- mission criticality (safety-adjacent reasoning prefers deterministic + verified path regardless)
- available VRAM/RAM, CPU load
- model capability (needs tool calling / structured output)
- confidence expectations
- energy/compute budget (research metric)

### 7.3 Local-first policy (hardware-driven)

- 6 GB VRAM ceiling ⇒ small/quantized models (≤ ~4B params at Q4) or CPU inference for the
  research stack; optional remote APIs only as a documented, non-default provider.
- Baselines F/G/H (LoRA, quantization) are research subjects, not Phase-1 requirements.
- Model weights are pinned by version/hash; cached locally; no run depends on network.

---

## 8. Experiment harness design (future)

- Runs (baseline, scenario) cells with seed matrices.
- Collects canonical `ExperimentRun` metadata and metric set.
- Produces comparison tables: mean ± std per cell, significance tests where applicable.
- Emits `EXPERIMENT_RUN_STARTED/COMPLETED` events; all runs traceable.
- Frontend Experiment Lab (screen 7) reads these runs.

---

## 9. Validity & limitations (intellectual honesty)

- Findings generalize to the **simulated vehicle + scenario library**, not to real flight.
- Sim fidelity is bounded by the chosen physics profile; higher-fidelity (Basilisk/Orekit)
  runs are the confirmation tier.
- Baselines differ in model-organization complexity; resource metrics disambiguate "better"
  vs "cheaper".
- No conclusion about real-spacecraft autonomy is drawn from ORBIT-X alone.
