"""Implemented Phase 5 specialist agents (bounded, read/sim-only, evidence-backed)."""
from __future__ import annotations

import time
from typing import Any

from app.ai.contracts import AiContext
from app.ai.formation.contracts import AgentDefinition, SpecialistOutput, TaskDefinition
from app.ai.tools import AiToolBroker
from app.domain.spacecraft import SpacecraftState
from app.tools.contracts import ToolContext


class SpecialistRunner:
    """Executes a registered specialist agent within its declared tool & budget envelope."""

    def __init__(self, broker: AiToolBroker) -> None:
        self._broker = broker

    def run_task(
        self,
        *,
        agent_def: AgentDefinition,
        task: TaskDefinition,
        context: AiContext,
        state: SpacecraftState,
        tool_ctx: ToolContext,
        prior_outputs: dict[str, SpecialistOutput] | None = None,
    ) -> SpecialistOutput:
        t0 = time.perf_counter()
        if not agent_def.enabled:
            return SpecialistOutput(
                agent_id=agent_def.agent_id,
                task_id=task.task_id,
                succeeded=False,
                summary=f"Agent {agent_def.agent_id} is disabled.",
                error="AGENT_DISABLED",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )

        tools_called: list[str] = []
        evidence_refs: list[str] = []
        facts: list[dict[str, Any]] = []

        def _call_permitted(tool_name: str, args: dict[str, Any]) -> dict[str, Any] | None:
            if tool_name not in agent_def.tools:
                return None
            obs = self._broker.call(
                tool_name,
                args,
                context=context,
                state=state,
                tool_ctx=tool_ctx,
            )
            tools_called.append(tool_name)
            if obs.provenance is not None:
                evidence_refs.append(obs.provenance.ref_id)
            if obs.ok:
                facts.append({"tool": tool_name, "output": obs.output})
                return obs.output
            return None

        aid = agent_def.agent_id
        inferences: list[str] = []
        assumptions: list[str] = []
        recommendations: list[dict[str, Any]] = []
        confidence = 0.85
        sc_id = context.spacecraft.spacecraft_id

        if aid == "agent.orbit_analysis":
            orb = _call_permitted("propagate_orbit", {"step_s": 60.0})
            vis = _call_permitted("check_target_visibility", {"target_id": "T1"})
            visible = bool(vis.get("visible", False)) if vis else False
            inferences.append(
                f"Orbit propagation completed; target T1 visible={visible}."
            )
            assumptions.append("Two-body kinematic propagation remains valid over 60s horizon.")
            if orb and visible:
                recommendations.append({"action": "point_spacecraft", "target_id": "T1", "feasible": True})

        elif aid == "agent.power_analysis":
            pwr = _call_permitted("calculate_power", {"duration_s": 120.0})
            soc = float(context.spacecraft.power_state.get("battery_soc", 0.0))
            adequate = bool(pwr.get("meets_operational_floor", soc >= 0.30)) if pwr else soc >= 0.30
            inferences.append(
                f"Battery SoC={soc:.2%}; meets_operational_floor={adequate}."
            )
            if not adequate:
                recommendations.append({"action": "hold_power_conservation", "feasible": False})
            else:
                recommendations.append({"action": "power_margin_nominal", "feasible": True})

        elif aid == "agent.telemetry_analysis":
            summary = _call_permitted("get_telemetry_summary", {})
            anoms = _call_permitted("get_active_anomalies", {})
            anom_list = anoms.get("anomalies", []) if anoms else context.telemetry.anomalies
            sig_cnt = summary.get("signal_count", 0) if summary else len(context.telemetry.recent_signals)
            inferences.append(
                f"Inspected {sig_cnt} recent telemetry signals and {len(anom_list)} anomalies."
            )
            if any(a.get("quality") in {"STALE", "INVALID"} for a in anom_list):
                confidence = 0.6
                inferences.append("Telemetry quality degradation detected; confidence reduced.")

        elif aid == "agent.fault_diagnosis":
            incs = _call_permitted("get_active_incidents", {})
            anoms = _call_permitted("get_active_anomalies", {})
            health = _call_permitted("get_health_summary", {})
            inc_list = incs.get("incidents", []) if incs else context.incidents.active_incidents
            anom_list = anoms.get("anomalies", []) if anoms else context.telemetry.anomalies
            h_status = health.get("health_status") if health else context.spacecraft.health_status
            inferences.append(
                f"Correlated {len(inc_list)} active incidents and {len(anom_list)} anomalies (health={h_status})."
            )
            recommendations.append({"action": "defer_state_changing_ops_if_faulted", "incidents": len(inc_list)})

        elif aid == "agent.thermal_analysis":
            _call_permitted("get_spacecraft_state", {})
            temp_k = float(context.spacecraft.thermal_state.get("temperature_k", 293.0))
            limit_k = float(context.spacecraft.thermal_state.get("limit_k", 330.0))
            status = str(context.spacecraft.thermal_state.get("status", "NOMINAL"))
            inferences.append(f"Thermal temperature={temp_k:.1f}K / limit={limit_k:.1f}K (status={status}).")
            if status != "NOMINAL" or temp_k >= limit_k:
                recommendations.append({"action": "thermal_safing_recommended", "feasible": False})

        elif aid == "agent.attitude_analysis":
            _call_permitted("get_spacecraft_state", {})
            valid = bool(context.spacecraft.attitude_state.get("valid", True))
            target = str(context.spacecraft.attitude_state.get("pointing_target", "nadir"))
            inferences.append(f"Attitude valid={valid}, current pointing_target={target}.")
            if not valid:
                recommendations.append({"action": "attitude_hold_invalid", "feasible": False})

        elif aid == "agent.comms_analysis":
            _call_permitted("get_spacecraft_state", {})
            link = str(context.spacecraft.communication_state.get("link_status", "UP"))
            bw = float(context.spacecraft.communication_state.get("bandwidth_bps", 0.0))
            inferences.append(f"Comms link_status={link}, bandwidth={bw:.0f} bps.")
            if link != "UP":
                recommendations.append({"action": "comms_link_degraded_defer", "feasible": False})

        elif aid == "agent.simulation_analysis":
            sim = _call_permitted(
                "simulate_action",
                {"tool_name": "point_spacecraft", "parameters": {"target_id": "T1"}},
            )
            ok = bool(sim.get("passed", True)) if sim else False
            inferences.append(f"What-if simulation for point_spacecraft(T1) passed={ok}.")
            recommendations.append({"action": "point_spacecraft", "target_id": "T1", "simulated_ok": ok})

        elif aid == "agent.safety_review":
            _call_permitted("get_spacecraft_state", {})
            _call_permitted("get_health_summary", {})
            soc = float(context.spacecraft.power_state.get("battery_soc", 0.0))
            mode = context.spacecraft.operational_mode
            safe_to_propose = mode != "SAFE" and soc >= 0.30
            inferences.append(
                f"Advisory safety review: mode={mode}, soc={soc:.2%}, safe_to_propose={safe_to_propose}."
            )
            recommendations.append({"action": "advisory_safety_review", "safe_to_propose": safe_to_propose})

        elif aid == "agent.mission_reasoning":
            _call_permitted("get_spacecraft_state", {})
            soc = float(context.spacecraft.power_state.get("battery_soc", 0.0))
            att_valid = bool(context.spacecraft.attitude_state.get("valid", True))
            mode = context.spacecraft.operational_mode
            link = str(context.spacecraft.communication_state.get("link_status", "UP"))
            therm = str(context.spacecraft.thermal_state.get("status", "NOMINAL"))
            upstream_blockers = [
                rec
                for out in (prior_outputs or {}).values()
                for rec in out.recommendations
                if rec.get("feasible") is False or rec.get("safe_to_propose") is False
            ]
            if mode == "SAFE" or not att_valid or soc < 0.30 or link != "UP" or therm != "NOMINAL" or upstream_blockers:
                inferences.append(
                    f"Mission synthesis for {sc_id}: holding in safe state due to operational/safety constraints."
                )
            else:
                prop = _call_permitted(
                    "create_action_proposal",
                    {
                        "spacecraft_id": sc_id,
                        "tool_name": "point_spacecraft",
                        "parameters": {"target_id": "T1"},
                        "rationale": f"Point {sc_id} toward T1 based on specialist evidence.",
                        "expected_effects": ["attitude.pointing_target=target:T1"],
                        "evidence_refs": evidence_refs[:3],
                    },
                )
                if prop and "proposed_action" in prop:
                    recommendations.append(prop["proposed_action"])
                inferences.append(
                    f"Mission synthesis for {sc_id}: nominal conditions; proposing point_spacecraft(T1)."
                )
        else:
            return SpecialistOutput(
                agent_id=aid,
                task_id=task.task_id,
                succeeded=False,
                summary=f"Unknown specialist '{aid}'",
                error="UNKNOWN_SPECIALIST",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )

        # Include context provenance refs so every specialist output is grounded
        for ref in context.provenance.refs[:3]:
            if ref.ref_id not in evidence_refs:
                evidence_refs.append(ref.ref_id)

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        tokens_used = min(task.token_budget, agent_def.estimated_token_budget)
        return SpecialistOutput(
            agent_id=aid,
            task_id=task.task_id,
            succeeded=True,
            summary=" ".join(inferences) if inferences else f"{aid} completed",
            facts=facts,
            inferences=inferences,
            assumptions=assumptions,
            recommendations=recommendations,
            evidence_refs=evidence_refs,
            tools_called=tools_called,
            confidence=confidence,
            tokens_used=tokens_used,
            latency_ms=latency_ms,
        )
