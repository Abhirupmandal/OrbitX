"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, Cpu, Layers, Network, Radio, ShieldCheck, Satellite } from "lucide-react";
import { useMissionStream } from "@/lib/ws";
import { useOrbitStore } from "@/lib/store";
import { formatPercent, formatSimTime } from "@/lib/format";

const NAV_ITEMS = [
  { href: "/", label: "Mission Control", icon: Radio },
  { href: "/orchestration", label: "Orchestration", icon: Network },
  { href: "/models", label: "Model Intelligence", icon: Layers },
  { href: "/twin", label: "Digital Twin", icon: Satellite },
  { href: "/safety", label: "Safety & AI", icon: ShieldCheck },
  { href: "/telemetry", label: "Events & Stream", icon: Activity },
];

export function Shell({ children }: { children: React.ReactNode }) {
  useMissionStream();
  const pathname = usePathname();
  const wsStatus = useOrbitStore((s) => s.wsStatus);
  const lastError = useOrbitStore((s) => s.lastError);
  const twin = useOrbitStore((s) => s.twinSummary);
  const state = useOrbitStore((s) => s.spacecraftState);

  return (
    <div className="min-h-screen flex bg-[#0a0e14] text-[#e6edf3]">
      {/* Persistent Left Rail */}
      <aside className="w-60 shrink-0 border-r border-[#1f2d3d] bg-[#0d131c] flex flex-col">
        <div className="px-5 py-4 border-b border-[#1f2d3d]">
          <div className="flex items-center gap-2">
            <Cpu className="w-5 h-5 text-[#3b82f6]" />
            <span className="font-semibold tracking-wider text-sm">ORBIT-X</span>
          </div>
          <p className="text-[11px] text-[#8b9bb4] mt-1 font-mono">
            AUTONOMOUS SPACECRAFT OS
          </p>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                className={`flex items-center gap-3 px-3 py-2 rounded text-sm transition-colors ${
                  active
                    ? "bg-[#16202e] text-[#e6edf3] border border-[#3b82f6]/40"
                    : "text-[#8b9bb4] hover:text-[#e6edf3] hover:bg-[#111822]"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="p-4 border-t border-[#1f2d3d] text-xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[#8b9bb4]">Stream</span>
            <span
              className={`font-mono px-1.5 py-0.5 rounded text-[11px] ${
                wsStatus === "open"
                  ? "bg-[#10b981]/15 text-[#10b981]"
                  : wsStatus === "connecting"
                    ? "bg-[#f59e0b]/15 text-[#f59e0b]"
                    : "bg-[#ef4444]/15 text-[#ef4444]"
              }`}
            >
              {wsStatus.toUpperCase()}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[#8b9bb4]">Provenance</span>
            <span className="font-mono px-1.5 py-0.5 rounded text-[11px] bg-[#f59e0b]/15 text-[#f59e0b]">
              SYNTHETIC
            </span>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-14 border-b border-[#1f2d3d] bg-[#111822] px-6 flex items-center justify-between text-xs">
          <div className="flex items-center gap-6 font-mono tabular-telemetry">
            <span>
              SC: <strong className="text-[#e6edf3]">{twin?.spacecraft_id ?? "--"}</strong>
            </span>
            <span>
              MODE: <strong className="text-[#3b82f6]">{twin?.mode ?? "--"}</strong>
            </span>
            <span>
              HEALTH:{" "}
              <strong
                className={
                  twin?.overall_health === "HEALTHY"
                    ? "text-[#10b981]"
                    : "text-[#f59e0b]"
                }
              >
                {twin?.overall_health ?? "--"}
              </strong>
            </span>
            <span>
              SOC:{" "}
              <strong className="text-[#e6edf3]">
                {state ? formatPercent(state.power.battery_soc) : "--"}
              </strong>
            </span>
            <span>
              CLOCK:{" "}
              <strong className="text-[#8b9bb4]">
                {twin ? formatSimTime(twin.sim_time_s) : "--"}
              </strong>
            </span>
          </div>

          <div className="font-mono text-[#8b9bb4]">
            {twin ? `TWIN v${twin.version}` : "AWAITING BACKEND"}
          </div>
        </header>

        {lastError && (
          <div className="mx-6 mt-4 px-4 py-2.5 rounded border border-[#ef4444]/40 bg-[#ef4444]/10 text-xs text-[#ef4444] font-mono">
            BACKEND CONNECTION ERROR: {lastError}
          </div>
        )}

        <main className="flex-1 p-6 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}
