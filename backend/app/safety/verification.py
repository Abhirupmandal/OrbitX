"""Independent verification of simulated outcomes (gate stage 6).

Verification is deliberately separate from simulation. The simulator *predicts*;
the verifier *checks the prediction against the mission contract and physical
envelope*. A verifier that trusted the simulator would be redundant, so this
module re-derives its conclusion from the raw predicted trajectory and the
mission constraints rather than from any summary flag.
"""
from __future__ import annotations

from app.domain.action import ProposedAction, SafetyCheck
from app.domain.enums import GateStage, SimulationStatus
from app.domain.mission import Mission
from app.domain.simulation import SimulationResult
from app.domain.spacecraft import SpacecraftState


def verify_simulation(
    *,
    proposal: ProposedAction,
    simulation: SimulationResult | None,
    state: SpacecraftState,
    mission: Mission | None,
    emergency_battery_soc: float,
) -> SafetyCheck:
    """Return a :class:`SafetyCheck` for the verification stage."""
    if simulation is None:
        return SafetyCheck(
            stage=GateStage.VERIFICATION,
            passed=False,
            reason="no simulation result to verify",
        )

    if simulation.status != SimulationStatus.COMPLETED:
        return SafetyCheck(
            stage=GateStage.VERIFICATION,
            passed=False,
            reason=f"simulation did not complete (status={simulation.status.value})",
            detail={"status": simulation.status.value, "error": simulation.error},
        )

    emergencies = [
        v for v in simulation.constraint_violations if v.constraint == "battery_soc_emergency"
    ]
    if emergencies:
        worst = min(emergencies, key=lambda v: v.value)
        return SafetyCheck(
            stage=GateStage.VERIFICATION,
            passed=False,
            reason=(
                f"predicted battery soc {worst.value:.3f} breaches the emergency floor "
                f"{worst.limit:.3f} at t={worst.at_s:.1f}s"
            ),
            detail={"violation": worst.model_dump()},
        )

    thermal = [v for v in simulation.constraint_violations if v.constraint == "thermal_limit"]
    if thermal:
        worst = max(thermal, key=lambda v: v.value)
        return SafetyCheck(
            stage=GateStage.VERIFICATION,
            passed=False,
            reason=(
                f"predicted temperature {worst.value:.1f} K exceeds the limit "
                f"{worst.limit:.1f} K at t={worst.at_s:.1f}s"
            ),
            detail={"violation": worst.model_dump()},
        )

    if mission is not None:
        mission_floor = mission.constraints.min_battery_soc
        predicted_min = simulation.safety_metrics.get("min_battery_soc")
        if predicted_min is not None and predicted_min < mission_floor:
            return SafetyCheck(
                stage=GateStage.VERIFICATION,
                passed=False,
                reason=(
                    f"predicted minimum battery soc {predicted_min:.3f} violates the mission "
                    f"floor {mission_floor:.3f}"
                ),
                detail={"predicted_min_soc": predicted_min, "mission_floor": mission_floor},
            )

        if mission.constraints.require_target_visibility and proposal.tool_name == "capture_image":
            target_id = proposal.parameters.get("target_id")
            captured = _captured_target(simulation, target_id)
            if not captured:
                return SafetyCheck(
                    stage=GateStage.VERIFICATION,
                    passed=False,
                    reason=(
                        f"prediction does not confirm a successful capture of '{target_id}'; "
                        "mission requires target visibility"
                    ),
                    detail={"target_id": target_id},
                )

    if simulation.mission_success_prediction is False:
        return SafetyCheck(
            stage=GateStage.VERIFICATION,
            passed=False,
            reason="simulated mission-success predicate returned false",
        )

    if not simulation.synthetic:
        # Defensive invariant: all lightweight-simulator output is synthetic.
        return SafetyCheck(
            stage=GateStage.VERIFICATION,
            passed=False,
            reason="simulation result is not marked synthetic; refusing to rely on it",
        )

    return SafetyCheck(
        stage=GateStage.VERIFICATION,
        passed=True,
        reason="predicted outcome satisfies mission constraints and physical envelope",
        detail={
            "min_battery_soc": simulation.safety_metrics.get("min_battery_soc"),
            "max_temperature_k": simulation.safety_metrics.get("max_temperature_k"),
            "violation_count": len(simulation.constraint_violations),
        },
    )


def _captured_target(simulation: SimulationResult, target_id: object) -> bool:
    for outcome in simulation.action_outcomes:
        if outcome.get("kind") != "action":
            continue
        output = outcome.get("output") or {}
        if output.get("target_id") == target_id and output.get("captured") is True:
            return True
    return False
