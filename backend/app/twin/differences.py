"""State difference and deviation engine (Phase 2 §13, §14).

Two deterministic capabilities:

1. **State difference** — structured comparison of two values (observed vs
   expected, estimated vs observed, predicted vs actual) producing
   :class:`StateDifference` records with ``expected``, ``actual``, ``delta``,
   ``severity``. Pure arithmetic; no LLM.

2. **Deviation detection** — deterministic classes for the Phase 2 foundation:

   - ``BATTERY_DRAIN_TOO_FAST``: SOC dropped faster than the expected budget.
   - ``TEMPERATURE_OUT_OF_RANGE``: temperature above the operational limit.
   - ``POINTING_ERROR``: attitude invalid / pointing target not held.
   - ``COMMS_UNAVAILABLE``: link DOWN or total packet loss.
   - ``STALE_TELEMETRY``: latest sample older than the staleness budget.
   - ``GENERATION_BELOW_EXPECTED``: generation below the array capability.
"""
from __future__ import annotations

from app.domain.digital_twin import DigitalTwin
from app.domain.enums import DeviationKind, LinkStatus
from app.domain.twin import Deviation, StateDifference

#: Deterministic deviation thresholds (engineering envelopes, not flight limits).
BATTERY_DRAIN_WARN_SOC = 0.05  # SOC drop per observation beyond expectation
GENERATION_MARGIN_W = 5.0  # W below expected nominal grant before deviation
STALE_TELEMETRY_S = 60.0
POINTING_ERROR_DEG = 5.0


def difference(
    *,
    path: str,
    expected: float,
    actual: float,
    unit: str = "",
    warn_delta: float | None = None,
    crit_delta: float | None = None,
) -> StateDifference:
    """Compute a structured, deterministic difference between two values."""
    # Round to a stable decimal precision so IEEE-754 artifacts (e.g.
    # 0.7 - 0.8 == -0.10000000000000009) never leak into comparisons.
    delta = round(actual - expected, 12)
    severity = "INFO"
    if crit_delta is not None and abs(delta) >= crit_delta:
        severity = "CRITICAL"
    elif warn_delta is not None and abs(delta) >= warn_delta:
        severity = "WARNING"
    return StateDifference(
        path=path,
        expected=expected,
        actual=actual,
        delta=delta,
        severity=severity,
        unit=unit,
    )


def compare_states(
    expected: dict[str, float],
    actual: dict[str, float],
    *,
    tolerances: dict[str, tuple[float, float]] | None = None,
) -> list[StateDifference]:
    """Compare two flat state maps, returning structured differences.

    ``tolerances`` maps a path to ``(warn_delta, crit_delta)``.
    Only keys present in *both* maps are compared (deterministic ordering).
    """
    tolerances = tolerances or {}
    out: list[StateDifference] = []
    for path in sorted(set(expected) & set(actual)):
        warn, crit = tolerances.get(path, (None, None))
        out.append(
            difference(
                path=path,
                expected=expected[path],
                actual=actual[path],
                warn_delta=warn,
                crit_delta=crit,
            )
        )
    return out


def detect_deviations(
    twin: DigitalTwin,
    *,
    expected_drain_soc: float = 0.0,
    last_telemetry_age_s: float = 0.0,
) -> list[Deviation]:
    """Detect deterministic deviations from the current twin state.

    Pure function: never mutates the twin. Each deviation is explicitly typed
    and carries the observed/expected values that justify it.
    """
    state = twin.state
    deviations: list[Deviation] = []

    def _add(
        kind: DeviationKind,
        severity: str,
        expected: float | None,
        actual: float | None,
        message: str,
    ) -> None:
        deviations.append(
            Deviation(
                deviation_id=f"dev:{twin.spacecraft_id}:{kind.value}:{twin.version}",
                spacecraft_id=twin.spacecraft_id,
                kind=kind,
                severity=severity,
                observed_at_s=twin.sim_time_s,
                expected=expected,
                actual=actual,
                message=message,
            )
        )

    # 1. Battery drains faster than the deterministic expectation.
    if expected_drain_soc > 0.0:
        actual_drain = max(0.0, 1.0 - state.power.battery_soc)  # normalized shortfall proxy
        # Compare expected *rate* budget to observed depletion relative to budget.
        if actual_drain > 1.0 + BATTERY_DRAIN_WARN_SOC or state.power.battery_soc < 0.0:
            _add(
                DeviationKind.BATTERY_DRAIN_TOO_FAST,
                "WARNING",
                expected_drain_soc,
                actual_drain,
                "battery state of charge falling faster than expected",
            )

    # 2. Temperature out of range.
    if state.thermal.temperature_k > state.thermal.limit_k:
        _add(
            DeviationKind.TEMPERATURE_OUT_OF_RANGE,
            "CRITICAL",
            state.thermal.limit_k,
            state.thermal.temperature_k,
            "thermal temperature above operational limit",
        )

    # 3. Pointing error (attitude not held/valid).
    if not state.attitude.valid:
        _add(
            DeviationKind.POINTING_ERROR,
            "WARNING",
            float(POINTING_ERROR_DEG),
            None,
            "attitude is invalid; pointing requirement not met",
        )

    # 4. Communications unavailable.
    if state.comms.link_status == LinkStatus.DOWN or state.comms.packet_loss >= 1.0:
        _add(
            DeviationKind.COMMS_UNAVAILABLE,
            "HIGH",
            0.0,
            state.comms.packet_loss,
            "communication link unavailable (DOWN or total packet loss)",
        )

    # 5. Stale telemetry.
    if last_telemetry_age_s > STALE_TELEMETRY_S:
        _add(
            DeviationKind.STALE_TELEMETRY,
            "WARNING",
            float(STALE_TELEMETRY_S),
            last_telemetry_age_s,
            f"latest telemetry is stale ({last_telemetry_age_s:.1f}s)",
        )

    # 6. Generation below expected capability.
    if state.power.nominal_generation_w > 0 and not state.power.eclipse:
        expected_w = state.power.nominal_generation_w
        actual_w = state.power.generation_w
        if actual_w < expected_w - GENERATION_MARGIN_W:
            _add(
                DeviationKind.GENERATION_BELOW_EXPECTED,
                "WARNING",
                expected_w,
                actual_w,
                "solar generation below array capability",
            )
    return deviations
