"""State transition model for the Digital Twin (Phase 2 §8).

Operational modes and their deterministic transition rules::

    NOMINAL  --fault-->           DEGRADED
    NOMINAL  --severe fault-->    SAFE
    DEGRADED --severe fault-->    SAFE
    DEGRADED --recovered-->       NOMINAL
    SAFE     --operator disposition--> RECOVERY
    RECOVERY --verified healthy-->    NOMINAL
    any      --unresolvable fault-->  FAULT

Recovery is **never autonomous** in Phase 2: leaving ``SAFE`` requires an
explicit ``disposition_recovery`` request, and leaving ``RECOVERY`` requires the
health model to verify the spacecraft is healthy again. Transitions are pure
functions of (current mode, health verdict, explicit request) — no randomness.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import SubsystemHealth, TwinMode

#: Deterministic allowed-transition graph (from -> set of allowed targets).
ALLOWED_TRANSITIONS: dict[TwinMode, frozenset[TwinMode]] = {
    TwinMode.NOMINAL: frozenset({TwinMode.DEGRADED, TwinMode.SAFE, TwinMode.FAULT}),
    TwinMode.DEGRADED: frozenset({TwinMode.NOMINAL, TwinMode.SAFE, TwinMode.FAULT}),
    TwinMode.SAFE: frozenset({TwinMode.RECOVERY, TwinMode.FAULT}),
    TwinMode.RECOVERY: frozenset({TwinMode.NOMINAL, TwinMode.SAFE, TwinMode.FAULT}),
    TwinMode.FAULT: frozenset({TwinMode.SAFE, TwinMode.RECOVERY}),
}

#: Health verdicts that force a transition to SAFE.
_SAFE_TRIGGERS = frozenset({SubsystemHealth.FAULT})


@dataclass(frozen=True)
class TransitionDecision:
    """The outcome of evaluating a (potential) transition."""

    from_mode: TwinMode
    to_mode: TwinMode
    reason: str
    allowed: bool


def is_allowed(current: TwinMode, target: TwinMode) -> bool:
    """Return whether ``current -> target`` is a legal transition."""
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())


def evaluate_transition(
    *,
    current: TwinMode,
    health: SubsystemHealth,
    explicit_recovery: bool = False,
    fault_states: frozenset[str] = frozenset(),
) -> TransitionDecision:
    """Deterministically decide the next operational mode.

    Rules (first match wins):

    1. A ``FAULT`` health verdict with an unresolvable condition keeps FAULT/SAFE.
    2. A ``FAULT`` health verdict forces ``SAFE`` (severe fault).
    3. A ``DEGRADED``/``WARNING`` verdict moves ``NOMINAL -> DEGRADED``.
    4. An explicit recovery disposition moves ``SAFE/FAULT -> RECOVERY``.
    5. From ``RECOVERY``, a healthy verdict returns to ``NOMINAL``.
    6. Otherwise the mode is unchanged.

    No autonomous recovery: without ``explicit_recovery`` the twin never leaves
    ``SAFE``/``FAULT``, and without a healthy verdict it never leaves ``RECOVERY``.
    """
    if current in (TwinMode.SAFE, TwinMode.FAULT):
        # Explicit operator disposition takes precedence (Phase 2 §8): leaving
        # SAFE/FAULT requires an explicit request. A persisting fault verdict
        # must not block the disposition — verified health is checked only when
        # the twin is actually in RECOVERY.
        if explicit_recovery:
            target = TwinMode.RECOVERY
            return TransitionDecision(current, target, "explicit recovery disposition", is_allowed(current, target))
        if health == SubsystemHealth.FAULT:
            target = TwinMode.SAFE if current != TwinMode.FAULT else TwinMode.FAULT
            reason = "fault verdict forces safe-mode posture"
            if "COMMUNICATION_LOSS" in fault_states or "LOW_BATTERY" in fault_states:
                reason = "severe subsystem fault"
            return TransitionDecision(current, target, reason, is_allowed(current, target))
        return TransitionDecision(current, current, "safe/fault hold until explicit recovery", True)

    if current == TwinMode.RECOVERY:
        # RECOVERY holds until the health model verifies a healthy state again;
        # a persisting fault keeps the twin in RECOVERY (never force-downgrades).
        if health == SubsystemHealth.NOMINAL:
            target = TwinMode.NOMINAL
            return TransitionDecision(current, target, "recovery verified healthy", is_allowed(current, target))
        return TransitionDecision(current, current, "recovery awaiting verified health", True)

    if health == SubsystemHealth.FAULT:
        target = TwinMode.SAFE if current != TwinMode.FAULT else TwinMode.FAULT
        reason = "fault verdict forces safe-mode posture"
        if "COMMUNICATION_LOSS" in fault_states or "LOW_BATTERY" in fault_states:
            reason = "severe subsystem fault"
        return TransitionDecision(current, target, reason, is_allowed(current, target))

    if health in (SubsystemHealth.DEGRADED, SubsystemHealth.WARNING):
        target = TwinMode.DEGRADED
        return TransitionDecision(current, target, "degraded/warning health", is_allowed(current, target))

    if health == SubsystemHealth.NOMINAL and current == TwinMode.DEGRADED:
        return TransitionDecision(current, TwinMode.NOMINAL, "health restored", is_allowed(current, TwinMode.NOMINAL))

    return TransitionDecision(current, current, "no transition", True)


def apply_transition(
    *,
    current: TwinMode,
    health: SubsystemHealth,
    explicit_recovery: bool = False,
    fault_states: frozenset[str] = frozenset(),
) -> tuple[TwinMode, TransitionDecision]:
    """Return ``(new_mode, decision)`` after applying a transition decision."""
    decision = evaluate_transition(
        current=current,
        health=health,
        explicit_recovery=explicit_recovery,
        fault_states=fault_states,
    )
    return decision.to_mode, decision
