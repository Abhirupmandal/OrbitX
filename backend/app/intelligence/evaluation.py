"""Ground-truth evaluation and detection metrics (Phase 3 §20–§22).

The intelligence layer must be able to *evaluate itself against injected faults*
without conflating the two: the fault injection ground truth is an explicit,
separate input, and the metrics are computed by comparing that ground truth with
the anomalies the deterministic pipeline actually produced.

Matching rule (documented, window-based, simulation-time only):

- A *fault window* ``[start_s, end_s]`` for a subsystem is a **positive** label.
  It is a true positive (TP) if at least one ``PHYSICAL_ANOMALY`` for that
  subsystem falls inside the window; detection latency is
  ``first_anomaly_s - start_s``. Otherwise it is a false negative (FN).
- A *nominal window* ``[start_s, end_s]`` is a **negative** label. It is a false
  positive (FP) if any physical anomaly falls inside it; otherwise a true
  negative (TN).
- ``DATA_QUALITY_ANOMALY`` signals are excluded from physical TP/FP counting (they
  describe the data, not the spacecraft — §18), but are counted separately.

Precision/recall/F1 are only defined when a ground truth is supplied; live
operation reports anomaly counts without inventing true negatives.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.enums import AnomalyClass, SubsystemName
from app.intelligence.models import AnomalySignal, DetectionMetrics


@dataclass(frozen=True)
class FaultWindow:
    """Ground truth: a deterministic injected-fault interval for one subsystem."""

    subsystem: SubsystemName
    fault_type: str
    start_s: float
    end_s: float

    def contains(self, at_s: float) -> bool:
        return self.start_s <= at_s <= self.end_s


@dataclass(frozen=True)
class NominalWindow:
    """Ground truth: a deterministic interval expected to be healthy."""

    start_s: float
    end_s: float

    def contains(self, at_s: float) -> bool:
        return self.start_s <= at_s <= self.end_s


@dataclass
class GroundTruth:
    """Explicit, separate ground truth for one evaluation (never inferred)."""

    faults: list[FaultWindow] = field(default_factory=list)
    nominals: list[NominalWindow] = field(default_factory=list)

    def as_dict(self) -> dict[str, list[dict[str, object]]]:
        return {
            "faults": [
                {"subsystem": f.subsystem.value, "fault_type": f.fault_type, "start_s": f.start_s, "end_s": f.end_s}
                for f in self.faults
            ],
            "nominals": [{"start_s": n.start_s, "end_s": n.end_s} for n in self.nominals],
        }


def evaluate(anomalies: list[AnomalySignal], ground_truth: GroundTruth) -> DetectionMetrics:
    """Compute deterministic detection metrics against explicit ground truth."""
    physical = [a for a in anomalies if a.anomaly_class is AnomalyClass.PHYSICAL_ANOMALY]

    true_positives = 0
    false_negatives = 0
    latencies: list[float] = []
    for fault in ground_truth.faults:
        matches = [
            a
            for a in physical
            if a.subsystem is fault.subsystem and fault.contains(a.observed_at_s)
        ]
        if matches:
            true_positives += 1
            first = min(matches, key=lambda a: a.observed_at_s)
            latencies.append(max(0.0, round(first.observed_at_s - fault.start_s, 12)))
        else:
            false_negatives += 1

    false_positives = 0
    true_negatives = 0
    for nominal in ground_truth.nominals:
        hits = [a for a in physical if nominal.contains(a.observed_at_s)]
        if hits:
            false_positives += 1
        else:
            true_negatives += 1

    precision = _ratio(true_positives, true_positives + false_positives)
    recall = _ratio(true_positives, true_positives + false_negatives)
    f1 = _ratio(2 * precision * recall, precision + recall) if (precision + recall) > 0 else 0.0
    false_alarm_rate = _ratio(false_positives, false_positives + true_negatives)
    missed_detection_rate = _ratio(false_negatives, false_negatives + true_positives)
    latency = round(sum(latencies) / len(latencies), 12) if latencies else None

    return DetectionMetrics(
        true_positives=true_positives,
        false_positives=false_positives,
        true_negatives=true_negatives,
        false_negatives=false_negatives,
        precision=precision,
        recall=recall,
        f1=f1,
        false_alarm_rate=false_alarm_rate,
        missed_detection_rate=missed_detection_rate,
        detection_latency_s=latency,
    )


def _ratio(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator, 12)


__all__ = ["FaultWindow", "GroundTruth", "NominalWindow", "evaluate"]
