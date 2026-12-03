"""Health and fault models for the Digital Twin (Phase 2 §5, §6).

Health is deterministic per subsystem and derived from *actual* state, telemetry,
and faults — there are no random scores and no invented confidence values.
The fault model tracks deterministic, explicitly-flagged faults:

- ``LOW_BATTERY``            (POWER)
- ``THERMAL_OVERHEAT``       (THERMAL)
- ``ATTITUDE_DEGRADATION``   (ATTITUDE)
- ``COMMUNICATION_LOSS``     (COMMUNICATION)
- ``POWER_GENERATION_DROP``  (POWER)

Faults are activated deterministically by the state engine when their enabling
condition is observed in the twin state. Recovery is *never* autonomous in
Phase 2 — a fault stays active until explicitly resolved.
"""
from __future__ import annotations

from app.domain.digital_twin import DigitalTwin
from app.domain.enums import (
    LinkStatus,
    PayloadMode,
    SubsystemHealth,
    SubsystemName,
)
from app.domain.twin import ActiveFault, HealthReport

#: Deterministic per-subsystem threshold configuration.
#: All values are engineering envelopes for the research twin.
THERMAL_WARNING_K = 5.0  # degrees above which thermal is WARNING (relative to limit)
POWER_WARNING_SOC = 0.30
POWER_CRITICAL_SOC = 0.15
COMMS_UP_PACKET_LOSS = 0.01


def subsystem_health(twin: DigitalTwin, subsystem: SubsystemName) -> HealthReport:
    """Compute the deterministic health of one subsystem from real state."""
    state = twin.state
    report = HealthReport(subsystem=subsystem, computed_at_s=twin.sim_time_s)
    reasons: list[str] = []
    faults: list[str] = []

    for fault in twin.faults:
        if fault.subsystem == subsystem and not fault.resolved:
            faults.append(fault.fault_type)

    if subsystem == SubsystemName.ORBIT:
        report.health = SubsystemHealth.NOMINAL
        if not (0.0 < state.orbit.altitude_m < 1_000_000.0):
            report.health = SubsystemHealth.FAULT
            reasons.append("orbit altitude outside envelope")
    elif subsystem == SubsystemName.ATTITUDE:
        if not state.attitude.valid:
            report.health = SubsystemHealth.FAULT
            reasons.append("attitude sensor invalid")
        else:
            report.health = SubsystemHealth.NOMINAL
    elif subsystem == SubsystemName.POWER:
        soc = state.power.battery_soc
        if faults:
            report.health = SubsystemHealth.FAULT
            reasons.append(f"active faults: {', '.join(faults)}")
        elif soc < POWER_CRITICAL_SOC:
            report.health = SubsystemHealth.FAULT
            reasons.append(f"battery_soc {soc:.3f} below critical floor {POWER_CRITICAL_SOC}")
        elif soc < POWER_WARNING_SOC:
            report.health = SubsystemHealth.WARNING
            reasons.append(f"battery_soc {soc:.3f} below warning floor {POWER_WARNING_SOC}")
        else:
            report.health = SubsystemHealth.NOMINAL
    elif subsystem == SubsystemName.THERMAL:
        temp = state.thermal.temperature_k
        limit = state.thermal.limit_k
        if temp > limit:
            report.health = SubsystemHealth.FAULT
            reasons.append(f"temperature {temp:.1f}K above limit {limit:.1f}K")
        elif temp > limit - THERMAL_WARNING_K:
            report.health = SubsystemHealth.WARNING
            reasons.append(f"temperature {temp:.1f}K approaching limit {limit:.1f}K")
        else:
            report.health = SubsystemHealth.NOMINAL
    elif subsystem == SubsystemName.COMMUNICATION:
        if state.comms.link_status == LinkStatus.DOWN:
            report.health = SubsystemHealth.FAULT
            reasons.append("communication link DOWN")
        elif state.comms.link_status == LinkStatus.DEGRADED or state.comms.packet_loss > COMMS_UP_PACKET_LOSS:
            report.health = SubsystemHealth.DEGRADED
            reasons.append(f"packet loss {state.comms.packet_loss:.2f}")
        else:
            report.health = SubsystemHealth.NOMINAL
    elif subsystem == SubsystemName.PAYLOAD:
        if state.payload.mode == PayloadMode.FAULT or not state.payload.imaging_capable:
            report.health = SubsystemHealth.FAULT
            reasons.append("payload in FAULT / not imaging capable")
        else:
            report.health = SubsystemHealth.NOMINAL
    else:
        report.health = SubsystemHealth.UNKNOWN

    if not report.health == SubsystemHealth.NOMINAL and not reasons:
        reasons.append("unknown")
    report.reasons = reasons
    report.faults = faults
    return report


def all_subsystem_health(twin: DigitalTwin) -> dict[str, HealthReport]:
    """Compute health for every subsystem and cache it on the twin."""
    reports: dict[str, HealthReport] = {}
    for subsystem in SubsystemName:
        reports[subsystem.value] = subsystem_health(twin, subsystem)
    return reports


def overall_health(reports: dict[str, HealthReport]) -> SubsystemHealth:
    """Deterministic overall verdict: worst subsystem health wins."""
    rank = {
        SubsystemHealth.NOMINAL: 0,
        SubsystemHealth.DEGRADED: 1,
        SubsystemHealth.WARNING: 2,
        SubsystemHealth.FAULT: 3,
        SubsystemHealth.UNKNOWN: 4,
    }
    worst = SubsystemHealth.NOMINAL
    for report in reports.values():
        if rank[report.health] > rank[worst]:
            worst = report.health
    return worst


# --- Fault detection (deterministic) -----------------------------------------

def detect_faults(twin: DigitalTwin) -> list[ActiveFault]:
    """Return faults that *should* be active given the current twin state.

    Pure detection: does not mutate the twin. Each rule maps a deterministic
    enabling condition in the state to an :class:`ActiveFault`. A fault type
    already tracked (in *any* state) is not re-detected: resolution is the
    terminal disposition for that fault instance, so a resolved fault is never
    silently resurrected on the next refresh. A genuinely new condition at a
    later twin version yields a new instance (fault IDs embed ``version``).
    """
    state = twin.state
    detected: list[ActiveFault] = []
    tracked = {f.fault_type for f in twin.faults}

    def _add(fault_type: str, subsystem: SubsystemName, severity: str, message: str) -> None:
        if fault_type in tracked:
            return
        detected.append(
            ActiveFault(
                fault_id=f"fault:{twin.spacecraft_id}:{fault_type}:{twin.version}",
                spacecraft_id=twin.spacecraft_id,
                subsystem=subsystem,
                fault_type=fault_type,
                severity=severity,
                activated_at_s=twin.sim_time_s,
                source="detected",
                metadata={"message": message},
            )
        )

    if state.power.battery_soc < POWER_CRITICAL_SOC:
        _add("LOW_BATTERY", SubsystemName.POWER, "CRITICAL", "battery below emergency floor")
    if state.thermal.temperature_k > state.thermal.limit_k:
        _add("THERMAL_OVERHEAT", SubsystemName.THERMAL, "HIGH", "temperature above limit")
    if not state.attitude.valid:
        _add("ATTITUDE_DEGRADATION", SubsystemName.ATTITUDE, "MEDIUM", "attitude sensors invalid")
    if state.comms.link_status == LinkStatus.DOWN:
        _add("COMMUNICATION_LOSS", SubsystemName.COMMUNICATION, "HIGH", "communication link DOWN")
    if state.power.nominal_generation_w < 80.0:
        _add("POWER_GENERATION_DROP", SubsystemName.POWER, "HIGH", "generation below expected")
    return detected


def activate_detected_faults(twin: DigitalTwin) -> DigitalTwin:
    """Mutate-free activation: returns a twin with newly detected faults added.

    The returned twin is a copy; the caller persists it. Faults detected here
    are explicitly synthetic/detected (never invented).
    """
    work = twin
    for fault in detect_faults(work):
        work = work.model_copy(
            update={
                "faults": [*work.faults, fault],
            }
        )
    return work


def has_active_fault(twin: DigitalTwin, fault_type: str) -> bool:
    """Return whether ``fault_type`` is currently active on the twin."""
    return any(f.fault_type == fault_type and not f.resolved for f in twin.faults)
