"""Deterministic operational prioritization engine (Phase 3 §17).

Score model (documented, additive, bounded to [0, 1]):

    score = w_sev   * severity_component        # dominant term
          + w_ev    * evidence_component
          + w_crit  * criticality_component
          + w_scope * scope_component
          + w_corr  * correlation_component
          + w_pers  * persistence_component

Each component is in [0, 1] and each weight is fixed and recorded, so the score is
fully explainable. ``score`` maps deterministically to a :class:`Priority` band.

This is operational triage, not diagnosis: a high priority means "attend to this
first", not "this is the root cause".
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.enums import EvidenceStrength, Priority, Severity
from app.intelligence.models import AlertPriority
from app.intelligence.signals import schema

#: Fixed, documented weights (sum to 1.0 for interpretability).
WEIGHTS: dict[str, float] = {
    "severity": 0.40,
    "evidence": 0.15,
    "criticality": 0.20,
    "scope": 0.10,
    "correlation": 0.10,
    "persistence": 0.05,
}

_SEVERITY_COMPONENT: dict[Severity, float] = {
    Severity.LOW: 0.25,
    Severity.MEDIUM: 0.50,
    Severity.HIGH: 0.75,
    Severity.CRITICAL: 1.00,
}
_EVIDENCE_COMPONENT: dict[EvidenceStrength, float] = {
    EvidenceStrength.WEAK: 0.25,
    EvidenceStrength.MODERATE: 0.60,
    EvidenceStrength.STRONG: 1.00,
}


@dataclass(frozen=True)
class PriorityConfig:
    """Deterministic priority band thresholds (score >= threshold -> band)."""

    high_threshold: float = 0.45
    critical_threshold: float = 0.70

    def as_dict(self) -> dict[str, float]:
        return {"high_threshold": self.high_threshold, "critical_threshold": self.critical_threshold}


@dataclass
class PriorityEngine:
    """Computes explainable operational priorities."""

    config: PriorityConfig = field(default_factory=PriorityConfig)

    def score(
        self,
        *,
        severity: Severity,
        evidence: EvidenceStrength,
        metric: str,
        affected_subsystem_count: int = 1,
        correlation_count: int = 0,
        persistence_count: int = 1,
    ) -> AlertPriority:
        """Return a deterministic :class:`AlertPriority` with a full breakdown."""
        components: dict[str, float] = {
            "severity": _SEVERITY_COMPONENT[severity],
            "evidence": _EVIDENCE_COMPONENT[evidence],
            "criticality": _clamp(schema.criticality_for(metric)),
            "scope": _clamp((affected_subsystem_count - 1) / 5.0),
            "correlation": _clamp(min(correlation_count, 3) / 3.0),
            "persistence": _clamp(min(max(persistence_count - 1, 0), 3) / 3.0),
        }
        weighted = {name: round(WEIGHTS[name] * value, 12) for name, value in components.items()}
        total = round(sum(weighted.values()), 12)
        total = _clamp(total)
        level = self._level(total)
        rationale = (
            f"severity={severity.value} evidence={evidence.value} criticality={components['criticality']:.2f} "
            f"scope={affected_subsystem_count} correlations={correlation_count} -> score={total:.3f} ({level.value})"
        )
        return AlertPriority(level=level, score=total, components=weighted, rationale=rationale)

    def _level(self, score: float) -> Priority:
        if score >= self.config.critical_threshold:
            return Priority.CRITICAL
        if score >= self.config.high_threshold:
            return Priority.HIGH
        if score >= 0.20:
            return Priority.NORMAL
        return Priority.LOW


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


__all__ = ["WEIGHTS", "PriorityConfig", "PriorityEngine"]
