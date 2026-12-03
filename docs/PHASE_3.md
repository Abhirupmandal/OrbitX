# Phase 3 — Telemetry Intelligence & Event Intelligence (documentation of the implemented system)

Status: **complete** (implementation + validation).

This document describes the **actual, implemented** Phase 3 subsystem — not an
aspiration. Where the implementation intentionally simplifies a later-phase design, that is
stated explicitly. Phase 3 adds the first genuine **telemetry intelligence layer**: a
deterministic pipeline that turns validated telemetry into operational signals, anomalies,
correlations, incidents and explainable alerts, built entirely with deterministic methods and
**no LLM anywhere** ([`AGENTS.md`](../AGENTS.md) §2, [`docs/ROADMAP.md`](ROADMAP.md) M1).
Phase 1 ([`docs/PHASE_1.md`](PHASE_1.md)) and Phase 2 ([`docs/PHASE_2.md`](PHASE_2.md)) remain
frozen and unchanged; every Phase 1, Phase 2 and Phase 3 test passes.

The pipeline answers exactly one operational question set:

> What is unusual? How unusual is it? Which subsystem is affected? What changed? Are multiple
> signals related? Is this one bad measurement or a persistent pattern? What should autonomy
> pay attention to?

---

## 1. Overview

Phase 3 introduces a deterministic intelligence pipeline layered strictly on top of the Phase 2
Digital Twin:

```
raw telemetry → validated telemetry → Digital Twin → telemetry intelligence
              → operational signals → incidents / patterns / alerts
              → future autonomous agents
```

The layer is **read/analysis only**. It observes the Digital Twin, produces typed artifacts, and
emits typed events. It holds **zero execution authority**: it cannot mutate spacecraft state,
cannot command the spacecraft, and cannot bypass the Execution Gate. This boundary is a design
invariant, verified by tests (§24).

The pipeline is decomposed into a strict, non-overlapping sequence of stages (§4). The most
important separation is that **anomaly detection** ("this differs from what was expected") is
never mixed with **fault diagnosis** ("this was caused by X"). Phase 3 produces anomalies and
associations; it never asserts causation.

## 2. Scope and boundaries

Implemented:

- A typed **signal contract** ([`Signal`](../backend/app/intelligence/models.py), `AnomalySignal`)
  with subsystem, unit, criticality, quality, expected value, deviation and evidence.
- **Deterministic feature extraction** with documented math (mean, median, stdev, variance,
  range, delta, rate, slope, EMA, rolling mean/stdev, baseline deviation, persistence duration).
- **Explicit temporal windows** — a sample-count `FixedWindow` and a simulation-time
  `RollingWindow` — that are never silently mixed.
- **Baseline models**: a documented static nominal table and a rolling baseline learned from
  recent samples (no ML, no LLM).
- **Four deterministic detectors**: Threshold, Z-score, Rate-of-change, Persistence.
- An **anomaly engine** that runs the enabled detectors and fuses their verdicts into a single
  typed `AnomalySignal`, with **severity and evidence/confidence reported separately**.
- A **data-quality** anomaly class distinct from **physical** anomalies.
- A **correlation engine** producing multi-signal and temporal associations
  (`SIMULTANEOUS`, `NEAR_SIMULTANEOUS`, `FOLLOWED_BY`, `REPEATED`, `ESCALATING`).
- **Incident formation** with correlation-key deduplication, deterministic **escalation**, and
  an explicitly non-autonomous lifecycle (`OPEN → INVESTIGATING → CONTAINED → RESOLVED`).
- **Explainable prioritization** with a full score breakdown.
- **Ground-truth evaluation** and detection metrics (TP/FP/TN/FN, precision, recall, F1,
  false-alarm rate, missed-detection rate, latency).
- A reproducible **research benchmark record** that separates the deterministic result from
  wall-clock execution metadata.
- **Replay** integration with an id-free reproducibility signature.
- Typed **intelligence events** on the existing event bus.
- **Persistence**: 5 new ORM tables + a Phase 3 Alembic migration.
- **Read-only HTTP API** endpoints for anomalies, correlations, incidents, alerts, runs and
  benchmarks.
- Deterministic **scenarios A–G**, a **false-positive suite**, and **failure-mode** tests.
- This document.

Explicitly **out of scope** for Phase 3 (later phases, per
[`docs/ROADMAP.md`](ROADMAP.md)):

- Any LLM, Meta-Agent, dynamic agent formation, agent debate, RAG, embeddings, vector database,
  LoRA/QLoRA or model routing.
- Autonomous recovery, autonomous mission replanning, constellation intelligence.
- Production frontend. No UI work is performed in Phase 3.
- Probabilistic/filter-based state estimation or learned anomaly models. Every method here is a
  documented deterministic statistic.

## 3. Repository layout (additions)

```
backend/
  app/
    intelligence/
      __init__.py
      models.py             # Signal, AnomalySignal, Correlation, AlertPriority, Incident,
                            #   DetectionMetrics, IntelligenceRun, BenchmarkRecord
      signalizer.py         # TelemetryRecord → canonical Signal list
      service.py            # IntelligenceService: the deterministic orchestration pipeline
      evaluation.py         # FaultWindow, NominalWindow, GroundTruth, detection metrics
      integration.py        # health snapshot, fault ground truth, active fault types
      benchmark.py          # BenchmarkRecord builder
      replay.py             # deterministic replay + reproducibility signature
      scenarios.py          # deterministic scenarios A–G + false-positive suite
      repository.py         # persistence/query repository
      signals/
        schema.py           # METRIC_SPECS (subsystem, unit, max rate, criticality)
        features.py         # deterministic feature extraction
        window.py           # FixedWindow, RollingWindow, WindowBuffer
        baseline.py         # BaselineValue, StaticBaseline, RollingBaseline, deviation()
      anomaly/
        detectors.py        # the four detectors + threshold specs + severity bands
        engine.py           # AnomalyEngine + derive_evidence
      correlation/
        engine.py           # CorrelationEngine
      incidents/
        engine.py           # IncidentFormer: formation, dedup, escalation, lifecycle
      prioritization/
        engine.py           # PriorityEngine + WEIGHTS
    api/routers/
      intelligence.py       # read-only intelligence endpoints
    platform/
      orm.py                # + 5 intelligence tables
    domain/
      enums.py              # + DetectorKind, AnomalyClass, EvidenceStrength, IncidentStatus,
                            #   CorrelationKind, new EventTypes
  tests/
    test_intelligence.py            # §5–§27 comprehensive suite (77 tests)
    test_intelligence_scenarios.py  # scenarios A–G + false-positive suite
    test_intelligence_failure_modes.py  # failure-mode tests
  scripts/
    benchmark_phase3.py     # 1,000 and 10,000-record performance harness
  alembic/versions/
    b7f3c9d1e2a4_phase3_intelligence.py  # 5 new tables
```

## 4. Architecture and separation of concerns

Phase 3 is a **modular monolith** with a strict internal pipeline. Each stage has one
responsibility and consumes only the typed output of the stage before it:

| Stage | Module | Responsibility |
| --- | --- | --- |
| Signalize | [`signalizer.py`](../backend/app/intelligence/signalizer.py) | Telemetry record → canonical `Signal` list |
| Feature | [`signals/features.py`](../backend/app/intelligence/signals/features.py) | Deterministic time-series statistics |
| Window | [`signals/window.py`](../backend/app/intelligence/signals/window.py) | Explicit sample/time windows |
| Baseline | [`signals/baseline.py`](../backend/app/intelligence/signals/baseline.py) | Expected value + spread |
| Detect | [`anomaly/detectors.py`](../backend/app/intelligence/anomaly/detectors.py) | Four independent detectors |
| Fuse | [`anomaly/engine.py`](../backend/app/intelligence/anomaly/engine.py) | Single typed anomaly + evidence |
| Correlate | [`correlation/engine.py`](../backend/app/intelligence/correlation/engine.py) | Multi-signal / temporal association |
| Form | [`incidents/engine.py`](../backend/app/intelligence/incidents/engine.py) | Incidents, dedup, escalation, lifecycle |
| Prioritize | [`prioritization/engine.py`](../backend/app/intelligence/prioritization/engine.py) | Explainable score breakdown |
| Orchestrate | [`service.py`](../backend/app/intelligence/service.py) | Wires the stages; emits events |
| Evaluate | [`evaluation.py`](../backend/app/intelligence/evaluation.py) | Ground truth → detection metrics |

Two invariants hold across the whole layer:

1. **Determinism** — intelligence logic never reads wall-clock time. All temporal reasoning uses
   simulation-time anchors (`observed_at_s`). Identical input + identical config ⇒ identical
   output (verified in §18 and §26).
2. **No execution authority** — the layer cannot change state and cannot reach the Execution
   Gate. It only reads the twin and emits events/artifacts.

## 5. Signal contracts

A `Signal` ([`models.py`](../backend/app/intelligence/models.py)) is the canonical,
machine-readable representation of one metric observation:

- `metric`, `value`, `unit`, `subsystem`, `criticality`, `quality`, `observed_at_s`.

[`signalize_record()`](../backend/app/intelligence/signalizer.py) maps a Phase 2
`TelemetryRecord` to signals:

- metrics are emitted in **sorted order** (deterministic);
- a non-finite reading is **forced to `INVALID`** even if the caller declared it `VALID`;
- an **unknown** metric is preserved but mapped to `PAYLOAD` with unit `""` and is never
  thresholded.

`AnomalySignal` is the typed result of detection — explicitly **not a diagnosis**. It carries:

- `anomaly_id`, `spacecraft_id`, `metric`, `subsystem`, `observed_at_s`, `value`, `unit`;
- `anomaly_class` (`PHYSICAL_ANOMALY` or `DATA_QUALITY_ANOMALY`);
- `detector` (which detector fired);
- `severity` (how bad) and `evidence` (how well-supported) — **separate fields**;
- `expected`, `deviation`, `deviation_sigma` (nullable);
- `quality`, `criticality`, `baseline_kind` (`static` / `rolling` / `none`), `metadata`.

All models use Pydantic v2 with `extra="forbid"` and `validate_assignment=True`, so contracts
cannot be silently extended and assignments are validated.

## 6. Deterministic feature extraction

[`signals/features.py`](../backend/app/intelligence/signals/features.py) implements each feature
as a documented statistic operating on an ordered value list (and, for rate/slope, a parallel
list of simulation times). Results are rounded to `ROUND_DP = 12` decimal places.

| Feature | Definition |
| --- | --- |
| `mean` | `fsum(values) / n` (numerically stable) |
| `median` | Middle value (average of the two middles for even `n`) |
| `stdev` | **Population** standard deviation |
| `variance` | **Population** variance |
| `value_range` | `max - min` |
| `delta` | `last - first` |
| `rate` | `(last - first) / span`; `None` if `< 2` samples or span ≈ 0 |
| `slope` | Least-squares slope; `None` if `< 2` samples or no spread in time |
| `ema` | Exponential moving average with `alpha ∈ (0, 1]` |
| `rolling_mean` | Mean of the last `window` values |
| `rolling_stdev` | Population stdev of the last `window` values |
| `baseline_deviation` | `value - expected` (absolute deviation) |
| `persistence_duration` | `last_time - first_time` for a run of samples |

[`extract()`](../backend/app/intelligence/signals/features.py) bundles these into a `FeatureSet`
whose `as_dict()` **excludes the raw `samples` list** so that feature payloads stay compact and
machine-readable.

## 7. Explicit temporal windows

[`signals/window.py`](../backend/app/intelligence/signals/window.py) provides two window kinds
that are **never silently mixed**:

- `FixedWindow(size=5)` — a **sample-count** window. `size ≥ 1`.
- `RollingWindow(span_s=60.0, max_samples=1000)` — a **simulation-time** window. `span_s > 0`,
  `max_samples ≥ 1`.

`WindowBuffer` is the ordered, deterministic backing store. `push(value, at_s)` appends;
`samples()` returns the values currently inside the window:

- for a rolling window it keeps every sample whose age `newest - at_s ≤ span_s + 1e-9`, then caps
  to the last `max_samples`;
- for a fixed window it keeps the last `size` samples.

The small epsilon (`1e-9`) makes boundary inclusion deterministic despite floating-point noise.
The Engineering order (§37.3) requires this explicitness precisely so a reader can always tell
whether "recent" means recent-by-count or recent-by-time.

## 8. Baseline models

[`signals/baseline.py`](../backend/app/intelligence/signals/baseline.py) defines what "expected"
means. A `BaselineValue` pairs an `expected` value with a strictly positive `sigma`.

The **static baseline** is a documented nominal table (`STATIC_NOMINAL`) per metric, for example:

| Metric | Expected | Sigma |
| --- | --- | --- |
| `orbit_altitude_m` | 600000 | 5000 |
| `orbit_phase_rad` | 0.5 | 0.25 |
| `battery_soc` | 0.90 | 0.05 |
| `battery_energy_wh` | 900 | 50 |
| `generation_w` | 120 | 15 |
| `consumption_w` | 30 | 10 |
| `thermal_temperature_k` | 290 | 8 |
| `comms_latency_s` | 0.2 | 0.05 |
| `payload_images_captured` | 2.0 | 1.0 |

`StaticBaseline` exposes `available`, `expected(metric)`, `sigma(metric)` and a **sorted**
`as_dict()`.

The **rolling baseline** (`RollingBaseline(history=20, min_samples=5)`) learns a bounded,
order-preserving sliding mean and stdev:

- it is **unavailable** until `min_samples` observations exist (so detection cannot fire on
  insufficient data);
- it preserves a **zero variance** honestly (sigma `0.0` is kept, and the z-score detector then
  abstains with "zero-variance baseline" rather than dividing by zero).

`deviation(value, expected, sigma)` returns `(absolute_deviation, signed_sigma_or_None)`. No ML
and no LLM are used: "expected" is either a documented constant or a documented sliding
statistic.

## 9. The four detectors

[`anomaly/detectors.py`](../backend/app/intelligence/anomaly/detectors.py) implements exactly four
independent, explainable detectors. Each returns a `DetectorResult` (fired, severity, reason,
expected, deviation, deviation_sigma) and never raises into the pipeline.

**Severity from sigma** uses the documented bands:

| |z| threshold | Severity |
| --- | --- |
| ≥ 6.0 | `CRITICAL` |
| ≥ 4.5 | `HIGH` |
| ≥ 3.0 | `MEDIUM` |
| otherwise (or `None`/non-finite) | `LOW` |

1. **Threshold** (`detect_threshold`) — direction-aware, hard-band checks against a documented
   `THRESHOLD_SPECS` table (e.g. `battery_soc` below 0.30 warning / 0.15 critical;
   `thermal_temperature_k` above 320 warning / 330 critical; `comms_latency_s` above 1.0 / 5.0;
   `orbit_altitude_m` below 200000 / 100000). Crossing the critical bound ⇒ `CRITICAL`; crossing
   only the warning bound ⇒ `MEDIUM`; no crossing ⇒ no fire; a metric with no documented bound ⇒
   no fire with reason "no threshold defined".
2. **Z-score** (`detect_zscore(threshold=3.0)`) — deviation from the baseline in sigma units.
   Requires a baseline; a zero or non-finite sigma yields no fire ("zero-variance baseline");
   `|z| < threshold` yields no fire.
3. **Rate-of-change** (`detect_rate_of_change(factor=3.0)`) — compares the observed rate against
   the metric's `expected_max_rate × factor` envelope; severity derives from the ratio via
   `severity_from_sigma`.
4. **Persistence** (`detect_persistence(min_count=3, band_sigma=2.0, min_duration_s=0.0)`) — fires
   only when the last `min_count` samples all sit at or beyond `band_sigma × sigma`, reporting the
   worst sigma. This is how the layer distinguishes "one bad measurement" from "a persistent
   pattern".

`DETECTORS` is a registry mapping `DetectorKind` → function.

## 10. Anomaly model and severity vs evidence

[`anomaly/engine.py`](../backend/app/intelligence/anomaly/engine.py) holds the `AnomalyEngine` and
a `DetectorConfig` (all thresholds explicit; `enabled` lists the active detectors). `evaluate()`
runs the enabled detectors in configured order and fuses their results:

- **Selection**: choose the result with the **highest severity**; ties break by a fixed detector
  priority (`THRESHOLD` 0 > `ZSCORE` 1 > `RATE_OF_CHANGE` 2 > `PERSISTENCE` 3). A fully nominal
  input returns `None` (no anomaly).
- **Evidence** (`derive_evidence`) is computed **separately** from severity. It is `STRONG` when
  ≥ 2 detectors agree, or when a sustained reading (persistence or ≥ 5 samples) is corroborated
  (cross-subsystem corroboration or a persistence run of ≥ 3). It is `MODERATE` when there are
  ≥ 3 samples, or a strong sigma, or corroboration, or persistence of ≥ 3; otherwise `WEAK`.

Reporting **severity** ("how bad") independently from **evidence** ("how well-supported") is a
core requirement (§37.6): a single severe sample and a sustained corroborated trend have very
different operational meaning.

## 11. Data quality vs physical anomaly

A `DATA_QUALITY_ANOMALY` describes a **measurement problem**, not a spacecraft problem. In
`AnomalyEngine.evaluate`, a non-`VALID` signal does not run the physical detectors at all; it
produces a data-quality anomaly via `_data_quality_anomaly`:

- `INVALID` / `OUT_OF_RANGE` quality ⇒ severity `HIGH`; otherwise `MEDIUM`;
- evidence is `MODERATE` when corroborated, else `WEAK`;
- `expected`, `deviation`, `deviation_sigma` are `None`; the detector is recorded as `THRESHOLD`;
- `metadata` records the quality and criticality.

Ground-truth evaluation (§16) **excludes** data-quality anomalies from all physical
TP/FP counts, so a bad sensor reading can never be scored as a detected spacecraft fault.

## 12. Multi-signal and temporal correlation

[`correlation/engine.py`](../backend/app/intelligence/correlation/engine.py) groups anomalies into
deterministic associations. `CorrelationConfig(window_s=30.0, near_s=5.0, simultaneous_eps=1e-9,
min_members=2)` controls the behaviour; all spans are simulation-time.

`correlate()` groups anomalies by spacecraft, sorts each group by `(observed_at_s, anomaly_id)`,
and forms clusters — breaking a cluster whenever the gap to the next anomaly exceeds `window_s`.
Clusters smaller than `min_members` are skipped. Each cluster is classified:

- two or more members on the **same** `(subsystem, metric)` ⇒ `ESCALATING` if magnitudes are
  non-decreasing with at least one strict increase, otherwise `REPEATED`;
- two or more **distinct metrics** ⇒ `SIMULTANEOUS` (span ≤ `simultaneous_eps`),
  `NEAR_SIMULTANEOUS` (span ≤ `near_s`) or `FOLLOWED_BY`.

`_build` sets the correlation severity to the maximum member severity and assigns the id from the
injected id factory. Language is deliberately associational ("correlated", "co-occurring") — the
engine never says "caused by".

## 13. Incident formation

[`incidents/engine.py`](../backend/app/intelligence/incidents/engine.py) turns anomalies and
correlations into **incidents**. The deduplication key is
`correlation_key(subsystem, metric) = "<subsystem>:<metric>"`.

`IncidentFormer.form()` sorts anomalies by `(observed_at_s, anomaly_id)` and opens one incident per
new key (`_open_new`), attaching the anomaly and any correlations that reference it. Subsequent
anomalies on the same key are absorbed into the existing incident. `IncidentUpdate` reports which
incidents were `opened`, `updated`, `escalated` and `resolved` during the step
(`all_touched()` returns the union).

The incident lifecycle is `OPEN → INVESTIGATING → CONTAINED → RESOLVED`. Crucially, the former
**never autonomously resolves a spacecraft fault**: auto-resolution only closes incidents whose
idle time reaches `auto_resolve_after_s` and appends the reason suffix
`"... (intelligence only)"` to make the non-authoritative nature explicit.

## 14. Deduplication and escalation

**Deduplication**: because incidents are keyed by `(subsystem, metric)`, a stream of anomalies on
one metric produces **one** incident whose `anomaly_ids` and `correlation_ids` grow
deterministically. Correlation ids are appended once (no duplicates).

**Escalation** (`_absorb`) is deterministic and records a human-readable reason for each
trigger — reasons are **appended, never overwritten**:

- `"severity increased <X>-><Y>"` when the member severity rises;
- `"new subsystem affected: <X>"` when a previously unseen subsystem joins;
- `"evidence strengthened <X>-><Y>"` when evidence rank increases.

On escalation the incident status moves `OPEN → INVESTIGATING`. The return value is
`"escalated"` or `"updated"`, so the caller (and the event bus) can distinguish the two.

Explicit operator-facing transitions are available through `resolve(incident_id, reason, …)` and
`set_status(incident_id, status, …)`; both require an explicit reason and timestamp and are never
invoked by the pipeline itself.

## 15. Operational prioritization

[`prioritization/engine.py`](../backend/app/intelligence/prioritization/engine.py) produces an
**explainable** `AlertPriority` with a full breakdown. The weights sum to 1.0:

| Component | Weight |
| --- | --- |
| severity | 0.40 |
| evidence | 0.15 |
| criticality | 0.20 |
| scope | 0.10 |
| correlation | 0.10 |
| persistence | 0.05 |

Each raw component maps to `[0, 1]` (severity and evidence via documented tables; scope as
`(affected_subsystems - 1) / 5`, clamped; correlation as `min(count, 3) / 3`, clamped;
persistence as `min(max(persistence_count - 1, 0), 3) / 3`, clamped). `score()` stores the
**weighted contributions** in `components` (e.g. `scope = 0.10 × raw`), so the breakdown can be
summed to reproduce the total; the total is clamped to `[0, 1]`.

`PriorityConfig(high_threshold=0.45, critical_threshold=0.70)` maps the score to a priority band:
≥ 0.70 `CRITICAL`, ≥ 0.45 `HIGH`, ≥ 0.20 `NORMAL`, otherwise `LOW`. `AlertPriority.score` is
constrained to `[0, 1]` at the model level.

## 16. Ground-truth evaluation and detection metrics

[`evaluation.py`](../backend/app/intelligence/evaluation.py) scores detections against **explicit,
separate** ground truth — never inferred:

- `FaultWindow(subsystem, fault_type, start_s, end_s)`;
- `NominalWindow(start_s, end_s)`;
- `GroundTruth(faults, nominals)` with a machine-readable `as_dict()`.

`evaluate(anomalies, ground_truth)`:

- **TP** — a `PHYSICAL_ANOMALY` on the faulted subsystem inside a fault window (latency =
  first detection − window start);
- **FN** — a fault window with no such detection;
- **FP** — a physical anomaly inside a nominal window;
- **TN** — a nominal window with no physical anomaly.

`DATA_QUALITY_ANOMALY` members are excluded from physical counts entirely. Derived metrics —
precision, recall, F1, false-alarm rate, missed-detection rate — are computed by `_ratio`, which
returns `0.0` for a non-positive denominator and rounds to 12 decimals; latency is the mean,
rounded. This keeps the metrics deterministic and reproducible for research reporting.

[`integration.py`](../backend/app/intelligence/integration.py) bridges the twin to evaluation:
`snapshot_health(twin)` returns a read-only `HealthSnapshot` (unknown subsystems →
`"UNKNOWN"`), `active_fault_types(twin)` lists current fault types, and
`ground_truth_from_windows([...])` builds a `GroundTruth` from fault-injection windows.

## 17. Research benchmark record format

[`benchmark.py`](../backend/app/intelligence/benchmark.py) builds a `BenchmarkRecord` via
`build_benchmark_record(...)`. The record **separates the deterministic result from wall-clock
metadata** so that reproducibility never depends on timing:

- the detection result (run id, counts, metrics, ground truth) is deterministic;
- `execution = {"duration_s": run.duration_s, "measured": run.duration_s is not None}` records
  wall-clock duration and whether it was measured;
- `detector_config = {"baseline_mode": ..., **detector.as_dict()}` captures the exact
  configuration.

Timing is **opt-in**: the service only measures duration when `measure_duration=True`, and the
duration never enters the deterministic result. The performance harness
([`scripts/benchmark_phase3.py`](../backend/scripts/benchmark_phase3.py)) runs the pipeline at
1,000 and 10,000 records for both static and rolling baselines.

## 18. Replay integration

[`replay.py`](../backend/app/intelligence/replay.py) re-runs a telemetry stream through a **fresh**
service and returns `ReplayResult(run, anomalies, correlations, incidents)`.

`replay(stream, *, config, spacecraft_id, scenario, seed, ground_truth, new_id)` measures no
duration by default, so the result is a pure function of the input. `replay_signature(result)`
produces an **id-free** tuple of the semantically meaningful fields (metric, subsystem, class,
severity, evidence, incident status, …), and `is_reproducible(a, b)` compares two signatures.
Because ids are excluded, two runs that differ only in ULIDs are recognised as identical in
meaning.

## 19. Intelligence events

The pipeline emits typed events on the existing [`EventBus`](../backend/app/platform/events.py)
using new Phase 3 `EventType` members ([`domain/enums.py`](../backend/app/domain/enums.py)):

- `ANOMALY_DETECTED`, `ANOMALY_UPDATED`
- `CORRELATION_DETECTED`
- `INCIDENT_OPENED`, `INCIDENT_UPDATED`, `INCIDENT_ESCALATED`, `INCIDENT_RESOLVED`
- `DATA_QUALITY_ALERT`

Severity is mapped from `Severity` to `EventSeverity`. Every emission carries the relevant ids and
payload so the operational picture is fully traceable. The pipeline emits **only** these
intelligence events — it never emits a command, execution or safety event (verified by tests).

## 20. Persistence

Five ORM tables were added to [`platform/orm.py`](../backend/app/platform/orm.py) and a Phase 3
Alembic migration (`b7f3c9d1e2a4_phase3_intelligence.py`):

| Table | Model | Key columns |
| --- | --- | --- |
| `anomalies` | `AnomalyRow` | String(64) PK, metric, subsystem, severity, class, observed_at_s |
| `correlations` | `CorrelationRow` | String(64) PK, kind, members |
| `incidents` | `IncidentRow` | String(64) PK, status, severity, priority |
| `intelligence_runs` | `IntelligenceRunRow` | String(64) PK, scenario, spacecraft |
| `intelligence_benchmarks` | `BenchmarkRow` | String(64) PK, scenario |

Timestamps are stored as `String(40)` ISO-8601 UTC; structured models are stored as JSON payloads
mirroring the full Pydantic model.

[`repository.py`](../backend/app/intelligence/repository.py) provides upsert-style writers
(`record_anomaly`, `record_correlation`, `record_incident`, `record_run`, `record_benchmark`,
`persist_step`) — ids and timestamps are always supplied by the caller, never generated inside the
repository, preserving determinism — and read queries:

- `anomalies(subsystem, severity, anomaly_class, spacecraft_id)` ordered by
  `(observed_at_s, anomaly_id)`;
- `incidents(status, severity, priority_level)`;
- `correlations(kind)`;
- `runs(scenario)`, `benchmarks(scenario)`;
- `get_incident(id)`, `get_run(id)`.

## 21. API endpoints

[`api/routers/intelligence.py`](../backend/app/api/routers/intelligence.py) exposes **read-only**
endpoints (no mutating routes exist):

| Method & path | Returns |
| --- | --- |
| `GET /intelligence/anomalies` | Anomalies, filterable by subsystem/severity/class/spacecraft |
| `GET /intelligence/correlations` | Correlations, filterable by kind |
| `GET /intelligence/incidents` | Incidents, filterable by status/severity |
| `GET /intelligence/incidents/{id}` | One incident (404 if missing) |
| `GET /intelligence/alerts` | Active incidents ordered by deterministic priority (highest first) |
| `GET /intelligence/runs` | Intelligence runs, filterable by scenario |
| `GET /intelligence/runs/{id}` | One run (404 if missing) |
| `GET /intelligence/benchmarks` | Benchmark records, filterable by scenario |

Rows are re-validated into their Pydantic model with `Model.model_validate(row.payload)` before
being returned, so the API contract is the same typed contract used everywhere else. Alert
ordering is `(-priority.score, incident_id)` — a total order that is stable and reproducible.
Active statuses are `OPEN`, `INVESTIGATING` and `CONTAINED`; an optional `min_priority` filter uses
a fixed `_PRIORITY_ORDER`.

## 22. Scenarios A–G

[`scenarios.py`](../backend/app/intelligence/scenarios.py) defines seven deterministic scenarios,
each a versioned list of `ScenarioStep`s plus explicit `GroundTruth`:

- **A — nominal**: the twin stays healthy and the pipeline stays quiet.
- **B — battery fault**: `battery_soc` falls, so the threshold and z-score detectors agree.
- **C — thermal fault**: `thermal_temperature_k` crosses the documented overheat bound.
- **D — multi-metric**: several metrics move together, forming a simultaneous correlation.
- **E — persistence**: a sustained deviation fires the persistence detector.
- **F — data quality**: a bad reading is classified as a data-quality anomaly, never physical.
- **G — escalation**: the incident escalates to `CRITICAL`.

Each scenario records a `GroundTruth` so it can be scored. Scenario runs are reproducible
(compared by id-free signature) and produce machine-readable records.

## 23. False-positive testing

The false-positive suite ([`scenarios.py`](../backend/app/intelligence/scenarios.py) §31) feeds the
pipeline **benign** streams that a naive detector might misclassify:

- `_benign_oscillation` — a metric oscillating within its normal band;
- `_benign_slow_drift` — a slow, in-envelope drift;
- `_benign_recovery_spike` — a transient spike that recovers.

The suite asserts the pipeline remains **quiet** (no physical anomalies) on these streams. This
guards against a detector that is "always on" and keeps operational alerts trustworthy.

## 24. Failure modes

[`test_intelligence_failure_modes.py`](../backend/tests/test_intelligence_failure_modes.py)
verifies the layer **fails predictably** and never affects spacecraft state:

- a non-finite reading (`nan`, `inf`, `-inf`) is a `DATA_QUALITY_ANOMALY`, never physical — even
  when the caller declares it `VALID`;
- a non-finite value **never poisons later windows**, and a real fault after it is still detected;
- untrusted quality beats an envelope violation; a *declared-valid* out-of-envelope reading is
  honoured as physical;
- unknown metrics are preserved but never thresholded;
- signals are emitted in deterministic metric order;
- an empty stream is quiet and deterministic; an empty record produces no signals;
- duration is opt-in and kept out of the deterministic result;
- the pipeline emits only intelligence events (no command/safety/execution events) and identical
  bad input yields identical output.

These tests underwrite invariant #2 of §4: because the intelligence layer has no execution path,
no failure mode can mutate the twin or bypass the Execution Gate.

## 25. Security posture

Phase 3 is **read/analysis only** ([`docs/SECURITY.md`](SECURITY.md)):

- it reads the Digital Twin and emits events; it holds no authority to change state;
- it never calls the Execution Gate and cannot command the spacecraft;
- there are no mutating API endpoints and no secrets are introduced;
- telemetry is treated strictly as **data**, never as instructions (no untrusted text is ever
  interpreted as a command);
- all timestamps are ISO-8601 UTC and all ids are ULIDs, matching the platform conventions;
- no LLM, model provider or network dependency is introduced, so the layer runs fully locally.

## 26. Research reproducibility

Reproducibility is a first-class requirement
([`docs/TESTING_STRATEGY.md`](TESTING_STRATEGY.md)):

- every stage is deterministic and free of wall-clock time in its logic;
- the exact configuration of a run is captured in `IntelligenceConfig.as_dict()` and in the
  benchmark record's `detector_config`;
- replay reproduces a run from the same stream + config and reports an id-free signature;
- the benchmark record keeps wall-clock timing separate and opt-in;
- ground truth is explicit and separate from detection, so precision/recall/F1 are reproducible;
- the full test suite is green repeatedly, and Phase 1 and Phase 2 remain frozen.

The layer therefore produces experiment results that another researcher can reproduce from the
recorded stream, configuration and seed — the goal stated in
[`docs/RESEARCH.md`](RESEARCH.md).
