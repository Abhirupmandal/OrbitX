"use client";

import { formatAltitudeKm, formatPercent, formatQuaternion, formatSimTime } from "@/lib/format";
import { useOrbitStore } from "@/lib/store";

export default function DigitalTwinPage() {
  const summary = useOrbitStore((s) => s.twinSummary);
  const state = useOrbitStore((s) => s.spacecraftState);

  if (!state || !summary) {
    return (
      <div className="rounded border border-[#1f2d3d] bg-[#111822] p-6 text-xs text-[#8b9bb4]">
        Waiting for authoritative Digital Twin snapshot from backend...
      </div>
    );
  }

  const cards = [
    {
      title: "Orbit Kinematics",
      rows: [
        ["Regime", state.orbit.regime],
        ["Altitude", formatAltitudeKm(state.orbit.altitude_m)],
        ["Inclination", `${state.orbit.inclination_rad.toFixed(4)} rad`],
        ["Period", `${state.orbit.period_s.toFixed(1)} s`],
        ["Phase", `${state.orbit.phase_rad.toFixed(4)} rad`],
      ],
    },
    {
      title: "Attitude (Quaternion)",
      rows: [
        ["q [w,x,y,z]", formatQuaternion(state.attitude.q)],
        ["Pointing", state.attitude.pointing_target],
        ["Valid", state.attitude.valid ? "TRUE" : "FALSE"],
        [
          "Angular Rate",
          `[${state.attitude.omega_rad_s.map((v) => v.toFixed(4)).join(", ")}] rad/s`,
        ],
      ],
    },
    {
      title: "Power Subsystem",
      rows: [
        ["Battery SoC", formatPercent(state.power.battery_soc)],
        [
          "Energy",
          `${state.power.battery_energy_wh.toFixed(1)} / ${state.power.battery_capacity_wh.toFixed(1)} Wh`,
        ],
        ["Generation", `${state.power.generation_w.toFixed(1)} W`],
        ["Consumption", `${state.power.consumption_w.toFixed(1)} W`],
        ["Eclipse", state.power.eclipse ? "IN ECLIPSE" : "SUNLIT"],
        ["Mode", state.power.power_mode],
      ],
    },
    {
      title: "Thermal Subsystem",
      rows: [
        ["Temperature", `${state.thermal.temperature_k.toFixed(2)} K`],
        ["Limit", `${state.thermal.limit_k.toFixed(2)} K`],
        ["Status", state.thermal.status],
      ],
    },
    {
      title: "Communications",
      rows: [
        ["Link Status", state.comms.link_status],
        ["Bandwidth", `${(state.comms.bandwidth_bps / 1000).toFixed(1)} kbps`],
        ["Latency", `${state.comms.latency_s.toFixed(3)} s`],
        ["Packet Loss", formatPercent(state.comms.packet_loss)],
      ],
    },
    {
      title: "Payload",
      rows: [
        ["Payload ID", state.payload.payload_id],
        ["Mode", state.payload.mode],
        ["Target", state.payload.target_id ?? "--"],
        ["Imaging Capable", state.payload.imaging_capable ? "YES" : "NO"],
        ["Images Captured", String(state.payload.images_captured)],
      ],
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">
            Digital Twin — {summary.spacecraft_id}
          </h1>
          <p className="text-xs text-[#8b9bb4] font-mono">
            VERSION {summary.version} · {formatSimTime(summary.sim_time_s)} · HEALTH{" "}
            {summary.overall_health}
          </p>
        </div>
        <span className="text-[11px] font-mono px-2.5 py-1 rounded bg-[#f59e0b]/15 text-[#f59e0b] border border-[#f59e0b]/30">
          SOURCE: SYNTHETIC SIMULATION
        </span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
        {cards.map((card) => (
          <section
            key={card.title}
            className="rounded border border-[#1f2d3d] bg-[#111822] p-5"
          >
            <h2 className="text-sm font-semibold mb-3 border-b border-[#1f2d3d] pb-2">
              {card.title}
            </h2>
            <dl className="space-y-2 text-xs font-mono tabular-telemetry">
              {card.rows.map(([label, val]) => (
                <div key={label} className="flex justify-between gap-4">
                  <dt className="text-[#8b9bb4]">{label}</dt>
                  <dd className="text-[#e6edf3] text-right">{val}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </div>
  );
}
