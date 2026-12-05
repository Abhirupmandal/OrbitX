"""Intelligence Requirement Analysis (Phase 5 §7)."""
from __future__ import annotations

from app.ai.contracts import AiContext
from app.ai.formation.contracts import (
    EpistemicRequirementItem,
    IntelligenceRequirement,
    ResourceBudget,
)
from app.platform.ids import new_ulid


class IntelligenceRequirementAnalyzer:
    """Derives structured IntelligenceRequirements from provenance-tagged AiContext."""

    def analyze(
        self,
        context: AiContext,
        *,
        budget: ResourceBudget | None = None,
    ) -> IntelligenceRequirement:
        res_budget = budget or ResourceBudget()
        sc = context.spacecraft
        anomalies = context.telemetry.anomalies
        incidents = context.incidents.active_incidents

        affected_subsystems: list[str] = []
        faulted_subsystems: list[str] = []
        required_capabilities: list[str] = ["mission_analysis", "decision_proposal"]
        epistemic: list[EpistemicRequirementItem] = []

        prov_refs = [r.ref_id for r in context.provenance.refs]
        twin_ref = next((r for r in prov_refs if ":twin:" in r), prov_refs[0] if prov_refs else None)

        battery_soc = float(sc.power_state.get("battery_soc", 1.0))
        thermal_status = str(sc.thermal_state.get("status", "NOMINAL"))
        attitude_valid = bool(sc.attitude_state.get("valid", True))
        link_status = str(sc.communication_state.get("link_status", "UP"))
        mode = sc.operational_mode

        epistemic.append(
            EpistemicRequirementItem(
                category="FACT",
                statement=(
                    f"Spacecraft {sc.spacecraft_id} mode={mode}, battery_soc={battery_soc:.2%}, "
                    f"thermal={thermal_status}, attitude_valid={attitude_valid}, link={link_status}."
                ),
                provenance_ref_id=twin_ref,
            )
        )

        # Determine risk level
        risk_level = "LOW"
        if mode == "SAFE" or not attitude_valid or battery_soc < 0.20 or thermal_status == "CRITICAL":
            risk_level = "CRITICAL"
        elif battery_soc < 0.30 or thermal_status != "NOMINAL" or link_status != "UP" or incidents:
            risk_level = "HIGH"
        elif anomalies:
            risk_level = "MEDIUM"

        # Nominal observation needs orbit + power
        if not anomalies and not incidents and risk_level == "LOW":
            affected_subsystems.extend(["ORBIT", "POWER"])
            required_capabilities.extend(["orbit_analysis", "power_analysis"])
            epistemic.append(
                EpistemicRequirementItem(
                    category="REQUIREMENT",
                    statement="Nominal observation requires orbit visibility and power margin verification.",
                    provenance_ref_id=twin_ref,
                )
            )

        # Subsystem-specific fault/anomaly capabilities
        if battery_soc < 0.30 or any("power" in str(a).lower() or "battery" in str(a).lower() for a in anomalies):
            if "POWER" not in affected_subsystems:
                affected_subsystems.append("POWER")
            if "POWER" not in faulted_subsystems:
                faulted_subsystems.append("POWER")
            for cap in ("power_analysis", "telemetry_analysis", "fault_diagnosis", "safety_review"):
                if cap not in required_capabilities:
                    required_capabilities.append(cap)

        if thermal_status != "NOMINAL" or any(
            "thermal" in str(a).lower() or "temp" in str(a).lower() for a in anomalies
        ):
            if "THERMAL" not in affected_subsystems:
                affected_subsystems.append("THERMAL")
            if "THERMAL" not in faulted_subsystems:
                faulted_subsystems.append("THERMAL")
            for cap in ("thermal_analysis", "telemetry_analysis", "fault_diagnosis", "safety_review"):
                if cap not in required_capabilities:
                    required_capabilities.append(cap)

        if link_status != "UP" or any("comm" in str(a).lower() or "link" in str(a).lower() for a in anomalies):
            if "COMMS" not in affected_subsystems:
                affected_subsystems.append("COMMS")
            if "COMMS" not in faulted_subsystems:
                faulted_subsystems.append("COMMS")
            for cap in ("comms_analysis", "telemetry_analysis", "fault_diagnosis", "safety_review"):
                if cap not in required_capabilities:
                    required_capabilities.append(cap)

        if not attitude_valid or any("attitude" in str(a).lower() for a in anomalies):
            if "ATTITUDE" not in affected_subsystems:
                affected_subsystems.append("ATTITUDE")
            if "ATTITUDE" not in faulted_subsystems:
                faulted_subsystems.append("ATTITUDE")
            for cap in ("attitude_analysis", "telemetry_analysis", "fault_diagnosis", "safety_review"):
                if cap not in required_capabilities:
                    required_capabilities.append(cap)

        # Multi-subsystem fault or active incidents
        if incidents or len(faulted_subsystems) >= 2:
            for cap in ("telemetry_analysis", "fault_diagnosis", "safety_review"):
                if cap not in required_capabilities:
                    required_capabilities.append(cap)
            if len(faulted_subsystems) >= 2 and "simulation_analysis" not in required_capabilities:
                required_capabilities.append("simulation_analysis")

        # Stale / missing telemetry warning
        if anomalies and "telemetry_analysis" not in required_capabilities:
            required_capabilities.append("telemetry_analysis")

        if risk_level in {"HIGH", "CRITICAL"} and "safety_review" not in required_capabilities:
            required_capabilities.append("safety_review")

        epistemic.append(
            EpistemicRequirementItem(
                category="INFERENCE",
                statement=(
                    f"Derived risk_level={risk_level} across subsystems={affected_subsystems or ['NOMINAL']}."
                ),
                provenance_ref_id=twin_ref,
            )
        )
        epistemic.append(
            EpistemicRequirementItem(
                category="ASSUMPTION",
                statement="Available deterministic tools reflect current spacecraft state snapshot.",
                provenance_ref_id=twin_ref,
            )
        )

        complexity = (
            "COMPLEX"
            if len(required_capabilities) >= 6 or risk_level == "CRITICAL"
            else "MODERATE"
            if len(required_capabilities) >= 4
            else "STANDARD"
        )

        return IntelligenceRequirement(
            requirement_id=new_ulid(),
            mission_id=context.mission.mission_id,
            mission_objective=context.mission.objective,
            affected_subsystems=affected_subsystems,
            required_capabilities=required_capabilities,
            risk_level=risk_level,
            relevant_anomalies=[str(a.get("anomaly_id", a)) for a in anomalies],
            relevant_incidents=[str(i.get("incident_id", i)) for i in incidents],
            required_evidence=prov_refs[:10],
            task_complexity=complexity,
            operational_constraints=[str(c) for c in context.mission.constraints],
            communication_constraints=[f"link_status={link_status}"],
            resource_budget=res_budget,
            confidence_requirement=0.8 if risk_level in {"HIGH", "CRITICAL"} else 0.7,
            epistemic_items=epistemic,
            provenance_refs=prov_refs,
        )
