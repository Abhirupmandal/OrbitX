"use client";

import { useState } from "react";
import { formatUtcShort } from "@/lib/format";
import { useOrbitStore } from "@/lib/store";

export default function TelemetryEventsPage() {
  const events = useOrbitStore((s) => s.events);
  const wsStatus = useOrbitStore((s) => s.wsStatus);
  const [filter, setFilter] = useState("");

  const filtered = events.filter((ev) => {
    if (!filter.trim()) return true;
    const q = filter.toLowerCase();
    return (
      ev.type.toLowerCase().includes(q) ||
      ev.source_subsystem.toLowerCase().includes(q) ||
      ev.trace_id.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">
            Authoritative Event Stream
          </h1>
          <p className="text-xs text-[#8b9bb4]">
            Live WebSocket (/events/ws) deduplicated by event_id · status:{" "}
            <span className="font-mono text-[#e6edf3]">{wsStatus.toUpperCase()}</span>
          </p>
        </div>
        <input
          type="text"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter by type, subsystem, or trace_id..."
          className="w-72 rounded border border-[#1f2d3d] bg-[#111822] px-3 py-1.5 text-xs text-[#e6edf3] focus:outline-none focus:border-[#3b82f6]"
        />
      </div>

      <div className="rounded border border-[#1f2d3d] bg-[#111822] overflow-hidden">
        <table className="w-full text-left text-xs font-mono tabular-telemetry">
          <thead className="bg-[#0d131c] text-[#8b9bb4] border-b border-[#1f2d3d]">
            <tr>
              <th className="py-2.5 px-4">Timestamp</th>
              <th className="py-2.5 px-4">Seq</th>
              <th className="py-2.5 px-4">Type</th>
              <th className="py-2.5 px-4">Subsystem</th>
              <th className="py-2.5 px-4">Severity</th>
              <th className="py-2.5 px-4">Payload</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((ev) => (
              <tr key={ev.event_id} className="border-b border-[#1f2d3d]/50 align-top">
                <td className="py-2 px-4 text-[#8b9bb4] whitespace-nowrap">
                  {formatUtcShort(ev.timestamp)}
                </td>
                <td className="py-2 px-4">{ev.sequence}</td>
                <td className="py-2 px-4 text-[#3b82f6]">{ev.type}</td>
                <td className="py-2 px-4">{ev.source_subsystem}</td>
                <td className="py-2 px-4">
                  <span
                    className={
                      ev.severity === "CRITICAL" || ev.severity === "ERROR"
                        ? "text-[#ef4444]"
                        : ev.severity === "WARNING"
                          ? "text-[#f59e0b]"
                          : "text-[#10b981]"
                    }
                  >
                    {ev.severity}
                  </span>
                </td>
                <td className="py-2 px-4 text-[#8b9bb4] break-all">
                  {JSON.stringify(ev.payload)}
                </td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={6} className="py-6 px-4 text-[#8b9bb4] font-sans">
                  No matching events.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
