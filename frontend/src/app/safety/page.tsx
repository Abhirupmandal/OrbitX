"use client";

import { formatUtcShort } from "@/lib/format";
import { useOrbitStore } from "@/lib/store";

export default function SafetyAndAiPage() {
  const proposals = useOrbitStore((s) => s.proposals);
  const traces = useOrbitStore((s) => s.traces);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-lg font-semibold tracking-tight">
          Safety Gate &amp; AI DecisionProposals
        </h1>
        <p className="text-xs text-[#8b9bb4]">
          Epistemic separation (FACT / INFERENCE / ASSUMPTION / PROPOSAL) &amp; ExecutionGate checks
        </p>
      </div>

      {/* Proposals */}
      <section className="space-y-4">
        {proposals.length === 0 ? (
          <div className="rounded border border-[#1f2d3d] bg-[#111822] p-5 text-xs text-[#8b9bb4]">
            No DecisionProposals recorded yet. Trigger a reasoning cycle from Mission Control.
          </div>
        ) : (
          proposals.map((p) => (
            <div
              key={p.proposal_id}
              className="rounded border border-[#1f2d3d] bg-[#111822] p-5 space-y-4 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1f2d3d] pb-3">
                <div className="font-mono">
                  <span className="text-[#3b82f6] font-semibold">{p.proposal_id}</span>
                  <span className="text-[#8b9bb4] ml-3">{formatUtcShort(p.timestamp)}</span>
                </div>
                <div className="flex items-center gap-2 font-mono text-[11px]">
                  <span className="px-2 py-0.5 rounded bg-[#0a0e14] border border-[#1f2d3d]">
                    VALIDATION: {p.validation_status}
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded ${
                      p.safety_status === "REJECTED"
                        ? "bg-[#ef4444]/15 text-[#ef4444]"
                        : p.safety_status === "PENDING_HUMAN"
                          ? "bg-[#f59e0b]/15 text-[#f59e0b]"
                          : "bg-[#10b981]/15 text-[#10b981]"
                    }`}
                  >
                    SAFETY: {p.safety_status}
                  </span>
                </div>
              </div>

              <div>
                <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-[#3b82f6]/15 text-[#3b82f6] mr-2">
                  INFERENCE
                </span>
                <span className="text-[#e6edf3]">{p.situation_summary}</span>
              </div>

              {p.evidence.length > 0 && (
                <div className="space-y-1">
                  <div className="font-mono text-[10px] text-[#10b981]">FACT (PROVENANCE)</div>
                  {p.evidence.map((ev, idx) => (
                    <div
                      key={`${ev.provenance_ref_id}-${idx}`}
                      className="font-mono text-[11px] bg-[#0a0e14] border border-[#1f2d3d] rounded px-3 py-1.5"
                    >
                      <span className="text-[#8b9bb4]">[{ev.provenance_ref_id}]</span> {ev.claim}
                    </div>
                  ))}
                </div>
              )}

              {p.gate_evaluations.length > 0 && (
                <div className="space-y-2 border-t border-[#1f2d3d] pt-3">
                  <div className="font-mono text-[10px] text-[#8b9bb4]">
                    EXECUTION GATE EVALUATIONS (DRY-RUN)
                  </div>
                  {p.gate_evaluations.map((ge) => (
                    <div
                      key={ge.proposal_ref_id}
                      className="rounded border border-[#1f2d3d] bg-[#0a0e14] p-3 space-y-2"
                    >
                      <div className="flex justify-between font-mono">
                        <span>
                          {ge.tool_name} ({ge.proposal_ref_id})
                        </span>
                        <span className="text-[#f59e0b]">{ge.decision}</span>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {ge.checks.map((c, idx) => (
                          <span
                            key={`${c.stage}-${idx}`}
                            className={`font-mono text-[10px] px-2 py-0.5 rounded ${
                              c.passed
                                ? "bg-[#10b981]/15 text-[#10b981]"
                                : "bg-[#ef4444]/15 text-[#ef4444]"
                            }`}
                          >
                            {c.stage}: {c.passed ? "PASS" : "FAIL"}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </section>

      {/* AI Run Traces */}
      <section className="rounded border border-[#1f2d3d] bg-[#111822] p-5">
        <h2 className="text-sm font-semibold mb-3">AI Run Traces (Append-Only)</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs font-mono tabular-telemetry">
            <thead className="text-[#8b9bb4] border-b border-[#1f2d3d]">
              <tr>
                <th className="py-2 pr-4">Run ID</th>
                <th className="py-2 pr-4">Model</th>
                <th className="py-2 pr-4">Iter</th>
                <th className="py-2 pr-4">Latency</th>
                <th className="py-2 pr-4">Fallback</th>
                <th className="py-2">Failure</th>
              </tr>
            </thead>
            <tbody>
              {traces.map((t) => (
                <tr key={t.run_id} className="border-b border-[#1f2d3d]/50">
                  <td className="py-2 pr-4 text-[#3b82f6]">{t.run_id}</td>
                  <td className="py-2 pr-4">{t.model_name}</td>
                  <td className="py-2 pr-4">{t.iterations}</td>
                  <td className="py-2 pr-4">{t.latency_ms.toFixed(1)} ms</td>
                  <td className="py-2 pr-4">{t.fallback_used ? "YES" : "NO"}</td>
                  <td className="py-2 text-[#f59e0b]">{t.failure_code ?? "--"}</td>
                </tr>
              ))}
              {traces.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-4 text-[#8b9bb4] font-sans">
                    No AI traces recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
