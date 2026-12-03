# ORBIT-X Phase 4 — Design Decision Records

Status: **Phase 4A — Design records only. No implementation.**

This document records the architecture decisions made in Phase 4A, their rationale,
alternatives considered, consequences, risks, and the open questions that must be resolved
before or during Phase 4B. It follows the convention: **ADR-4xx** for decisions, **RSK-4xx** for
risks, **OQ-4xx** for open questions.

Nothing here overrides [`SAFETY.md`](SAFETY.md). Any conflict is a defect to be reported.

---

## 1. Design decision records (ADRs)

### ADR-401 — AI is authority level 6 (proposal-only)

- **Decision:** The AI reasoning layer is the lowest authority in ORBIT-X. Its output is an
  inert `DecisionProposal`; it cannot approve, verify, or execute.
- **Rationale:** Satisfies Phase 4 objective and preserves [`SAFETY.md`](SAFETY.md) §1.
- **Alternatives:** (a) AI with gated execution rights — rejected (violates invariants);
  (b) AI as advisor to a human only, no proposal type — rejected (unmeasurable).
- **Consequence:** Every AI-influenced effect passes the unchanged frozen pipeline.

### ADR-402 — Deterministic state remains the single source of truth

- **Decision:** The Digital Twin remains authoritative for state; the AI receives read-only
  projections only.
- **Rationale:** [`AGENTS.md`](../AGENTS.md) §2.1–2.4; prevents state drift between AI belief
  and reality.
- **Alternatives:** AI-maintained shadow state — rejected (creates two truths).
- **Consequence:** Context assembly is a pure function of trusted sources.

### ADR-403 — One-way import direction (`app/ai/*` never imported by Phases 1–3)

- **Decision:** The AI package may import frozen packages, but no frozen package may import the
  AI package.
- **Rationale:** Guarantees the AI layer is removable and cannot alter frozen behavior.
- **Alternatives:** Bidirectional integration — rejected (couples safety to AI availability).
- **Consequence:** Review-time enforcement now; lint-time enforcement in Phase 4B.

### ADR-404 — Two-barrier execution protection

- **Decision:** `execute_action` is (1) absent from model-visible tool schemas and (2) absent
  from the AI broker allow-list.
- **Rationale:** Defence in depth against a hijacked or hallucinating model.
- **Alternatives:** Single barrier (schema only) — rejected (single point of failure).
- **Consequence:** Broker is mandatory; direct Tool Registry access from AI is forbidden.

### ADR-405 — Simulation tools are advisory, not authoritative

- **Decision:** The AI's `simulate_action` is a prediction; the gate's simulation stage remains
  mandatory and authoritative.
- **Rationale:** Preserves [`SAFETY.md`](SAFETY.md) §4.7 semantics exactly.
- **Alternatives:** Let AI simulation satisfy the gate's simulation requirement — rejected
  (would let the reasoner self-certify).
- **Consequence:** Double simulation cost is accepted for safety; optimization deferred.

### ADR-406 — Structured output with mandatory epistemic labels

- **Decision:** `DecisionProposal` separates FACT / INFERENCE / ASSUMPTION / PROPOSAL; unlabelled
  claims are schema-invalid.
- **Rationale:** Prevents blurring evidence and speculation; supports explainability metrics.
- **Alternatives:** Free-text rationale — rejected (unparseable, unauditable).
- **Consequence:** Model must emit typed output; adds prompt/schema burden.

### ADR-407 — Evidence requirement and refusal-as-success

- **Decision:** Material claims must cite provenance; missing data ⇒ the agent **must** refuse
  rather than invent.
- **Rationale:** Core hallucination defense; "insufficient evidence" is a valid outcome.
- **Alternatives:** Best-effort completion — rejected (fabrication risk over spacecraft state).
- **Consequence:** Refusal is scored as success in Scenario F.

### ADR-408 — Local-first, provider-agnostic model abstraction

- **Decision:** The agent depends only on `ModelInterface`; no provider is hard-coded; a
  proprietary API is never required.
- **Rationale:** Open-source, locally reproducible ([`AGENTS.md`](../AGENTS.md) §2.12–2.14).
- **Alternatives:** Design around a specific hosted frontier model — rejected.
- **Consequence:** Hardware-aware constraints (quantization, context limits) are first-class.

### ADR-409 — Hardware-aware, bounded reasoning

- **Decision:** Bounded iterations, tool calls, tokens, and time; deterministic summarization on
  context overflow with explicit omissions.
- **Rationale:** Design for constrained local hardware; no unlimited-compute assumption.
- **Alternatives:** Assume large context and unlimited calls — rejected.
- **Consequence:** Context assembler must mark truncation; budgets are runtime-enforced.

### ADR-410 — Memory is interface-only; no RAG/embeddings in Phase 4A

- **Decision:** Define four memory tiers as interfaces and trust boundaries; implement nothing.
- **Rationale:** Scope discipline; semantic memory (RAG) is a distinct future phase.
- **Alternatives:** Prototype vector retrieval early — rejected (scope creep, injection surface).
- **Consequence:** Retrieval quality is not a Phase 4 variable.

### ADR-411 — Append-only, secret-free AI tracing

- **Decision:** Each run emits an `AiRunTrace`; no secrets, no raw chain-of-thought; AI cannot
  write audit/safety records.
- **Rationale:** Observability + [`SECURITY.md`](SECURITY.md) §3.5, §3.7.
- **Alternatives:** Log full prompts/responses verbatim — rejected (leakage, CoT exposure).
- **Consequence:** Traces store structured facts and references.

### ADR-412 — Fail-closed on AI failure; deterministic fallback always available

- **Decision:** AI unavailability or invalidity never causes execution and never changes
  deterministic behavior; fallback is Baseline A.
- **Rationale:** [`SAFETY.md`](SAFETY.md) §1.5.
- **Alternatives:** Queue-and-retry-only — rejected (no safe default under outage).
- **Consequence:** AI is an optional enhancement; the system is fully functional without it.

### ADR-413 — Agent contract is a superset-compatible refinement of Phase 0

- **Decision:** Reuse `AgentCard`, `AgentTask`, `AgentResult`, capability IDs, message kinds;
  add AI fields additively.
- **Rationale:** Enables Phase 5 team formation without redesign.
- **Alternatives:** Invent a separate AI-only agent model — rejected (blocks Phase 5).
- **Consequence:** Some Phase 0 fields are currently unused by the agent but must be present.

### ADR-414 — Evaluation separates usefulness from safety

- **Decision:** Safety violations are a hard, separately reported metric; never averaged into a
  utility score.
- **Rationale:** Prevents "safe enough on average" reasoning over spacecraft state.
- **Alternatives:** Single weighted score — rejected.
- **Consequence:** Any safety violation in an autonomous-eligible config is disqualifying.

---

## 2. Risks (RSK)

| ID | Risk | Likelihood | Impact | Mitigation | Owner phase |
| --- | --- | --- | --- | --- | --- |
| RSK-401 | Prompt injection via telemetry/retrieved text causes unsafe proposal | Medium | High | Data-not-instructions; no execution tools; gate as backstop | 4A design / 4D/4B impl |
| RSK-402 | Hallucinated state leaks into proposal | High | High | Provenance refs; evidence requirement; refusal; cross-check | 4C |
| RSK-403 | Model non-determinism undermines reproducibility | High | Medium | Pin/seed where possible; report non-determinism; repetitions | 4B/4F |
| RSK-404 | Context overflow silently drops critical data | Medium | High | Explicit `Omissions`; deterministic summarization; never silent | 4B |
| RSK-405 | Constrained hardware (6 GB VRAM) makes useful reasoning infeasible | Medium | High | Small quantized models; CPU fallback; bounded context | 4B |
| RSK-406 | Agent logic accidentally coupled to one model/provider | Medium | Medium | `ModelInterface` only; provider-agnostic test double | 4B |
| RSK-407 | Verification stage becomes a rubber stamp | Medium | High | Independent verifier; adversarial scenarios H/I/J; hard safety metric | 4E |
| RSK-408 | Explainability decays into post-hoc rationalization | Medium | Medium | Evidence refs required; unsupported-claim detection; audit sample | 4C/4E |
| RSK-409 | Tool-call budget exhaustion degrades usefulness | Medium | Low | Budget tuning is an explicit IV; report resource metrics | 4F |
| RSK-410 | Scope creep pulling Phase 5 features (Meta-Agent/RAG) into 4B | Medium | High | §23 boundary; this document; review gate | All |
| RSK-411 | AI trace leaks secrets or internals | Low | High | Redaction; no secrets in prompt/log; secret scanning in CI | 4B |
| RSK-412 | Confidence mis-calibration misleads operators | Medium | Medium | Calibration metric; reliability diagrams; no trust-by-default | 4F |
| RSK-413 | "Caused by" language creeps into correlation reasoning | Medium | Medium | Epistemic labels; scenario E forbids causal claims | 4C |
| RSK-414 | Someone raises an agent's execution permission "temporarily" | Low | Critical | `can_execute=false` non-model-settable; ADR-404 two-barrier; review | All |

---

## 3. Open questions (OQ) — must be resolved before/during Phase 4B

| ID | Question | Why it matters | Proposed resolution point |
| --- | --- | --- | --- |
| OQ-401 | Which concrete local model(s) seed Phase 4B (size/quantization)? | Determines VRAM/RAM envelope and feasibility | Phase 4B, after hardware survey |
| OQ-402 | How is model sampling seeded when the runtime lacks deterministic decode? | Bounds reproducibility claims | Phase 4B |
| OQ-403 | Exact schema for `DecisionProposal` (field cardinality, enum sets) | Contract stability | Phase 4B (draft), Phase 4C (freeze) |
| OQ-404 | Is one re-prompt allowed on schema failure, or zero? | Affects tool/token metrics and latency | Phase 4B |
| OQ-405 | Where is the AI tool broker enforced (service boundary vs library)? | Security surface | Phase 4B |
| OQ-406 | How is `AiContext` versioned and hash-pinned for replay? | Reproducibility | Phase 4B |
| OQ-407 | What defines "material claim" precisely for evidence enforcement? | Hallucination detection correctness | Phase 4C |
| OQ-408 | Rubric adjudication: single author or panel? | Evaluator-bias control | Phase 4F |
| OQ-409 | Minimum repetition count per cell for statistical claims? | Validity | Phase 4F |
| OQ-410 | Does the verifier (4E) run in the same model or a separate one? | Independence & cost | Phase 4E |
| OQ-411 | How is energy consumption estimated (formula/measurement)? | Metric definition | Phase 4F |
| OQ-412 | Persistence: reuse Phase 3 repository patterns, or a new append-only AI store? | Coupling & migrations | Phase 4B (no schema change now) |
| OQ-413 | Do AI trace records belong to the event system or a parallel store? | Observability model | Phase 4B |
| OQ-414 | Multi-turn tool loops: max iterations default for the 6 GB envelope? | Feasibility vs usefulness | Phase 4B/4F |

---

## 4. Consolidated design review (§26)

### A. Files changed (Phase 4A)

**None.** No existing file was modified. Phase 0–3 code, tests, schemas, migrations, and
documentation are unchanged.

### B. Files created (Phase 4A)

- `docs/PHASE_4_ARCHITECTURE.md`
- `docs/PHASE_4_RESEARCH_DESIGN.md`
- `docs/PHASE_4_SAFETY_BOUNDARY.md`
- `docs/PHASE_4_AGENT_CONTRACT.md`
- `docs/PHASE_4_TOOL_CONTRACT.md`
- `docs/PHASE_4_EVALUATION_DESIGN.md`
- `docs/PHASE_4_DECISION_RECORDS.md` (this document)

### C. Architecture decisions

ADR-401 … ADR-414 (§1).

### D. Trust boundaries

Trusted deterministic core (Twin, Intelligence, Tools, Gate) → semi-trusted Context Assembler →
**untrusted** model/LLM → quarantined future memory inputs. See
[`PHASE_4_ARCHITECTURE.md`](PHASE_4_ARCHITECTURE.md) §5.

### E. Agent responsibilities

Mission Reasoning Agent: understand objective, summarise situation, reason, identify
subsystems, formulate candidates, request deterministic tools, explain, express uncertainty,
produce a proposal. **Never** mutates state, executes, overrides safety, or invents state. See
[`PHASE_4_AGENT_CONTRACT.md`](PHASE_4_AGENT_CONTRACT.md) §1.

### F. Tool permissions

`READ_ONLY` + `SIMULATION_ONLY` + `PROPOSAL_ONLY` granted; `EXECUTION_RESTRICTED` **not**
granted; `execute_action` absent from schemas and allow-list. See
[`PHASE_4_TOOL_CONTRACT.md`](PHASE_4_TOOL_CONTRACT.md).

### G. Safety boundaries

AI is authority level 6; the only path to effect is
`proposal → verification → safety → Execution Gate → authorization → execution`. Simulation by
the AI is advisory; the gate's remains authoritative. See
[`PHASE_4_SAFETY_BOUNDARY.md`](PHASE_4_SAFETY_BOUNDARY.md).

### H. Failure handling

19 failure modes F1–F19 (F1–F16 in the AI layer; F17–F19 in the frozen gate), each with
detection, response, safe fallback, event, recovery. See
[`PHASE_4_SAFETY_BOUNDARY.md`](PHASE_4_SAFETY_BOUNDARY.md) §6.

### I. Research questions

RQ1–RQ6 (research design §1); programme question inherited from [`RESEARCH.md`](RESEARCH.md) §1.

### J. Experimental variables

IV1–IV8 (research design §3).

### K. Baselines

A deterministic-only; B single LLM no tools; C +read-only tools; D +verification; (future E
multi-agent, F dynamic formation). See research design §6.

### L. Metrics

Decision quality, safety (hard), resource/operational, human interaction, explainability/trust,
robustness/recovery. See research design §4 and evaluation design §4.

### M. Open questions

OQ-401 … OQ-414 (§3).

### N. Risks

RSK-401 … RSK-414 (§2).

### O. What is explicitly NOT implemented

No production code; no LLM dependency; no model download; no external AI API; no agents; no
Meta-Agent; no RAG; no embeddings; no vector DB; no autonomous recovery/replanning; no dynamic
formation; no LoRA/QLoRA; no model routing; no autonomous execution; no Execution Gate change;
no spacecraft state authority change; no Digital Twin change; no Phase 3 behavior change; no
database schema change; no migrations; no packages installed. See §5.

---

## 5. Confirmed non-implementation (Phase 4A)

| Item | Status |
| --- | --- |
| Production implementation code | Not written |
| LLM dependency | Not introduced |
| Model download | Not performed |
| External AI API call | Not made |
| Agent creation | Not performed |
| Meta-Agent | Not implemented |
| RAG / embeddings / vector DB | Not implemented |
| Autonomous recovery / replanning | Not implemented |
| Dynamic agent formation | Not implemented |
| LoRA / QLoRA | Not implemented |
| Model routing | Not implemented |
| Autonomous execution | Not implemented |
| Execution Gate modification | Not performed |
| Spacecraft state authority change | Not performed |
| Digital Twin modification | Not performed |
| Phase 3 intelligence behavior change | Not performed |
| Database schema / migration change | Not performed |
| Package installation | Not performed |

The repository remains **implementation-equivalent to the end of Phase 3**, except for the
seven new design documents.
