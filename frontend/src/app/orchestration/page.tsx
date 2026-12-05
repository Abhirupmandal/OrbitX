"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { OrchestrationRunTrace } from "@/lib/event-schema";
import { formatUtcShort } from "@/lib/format";
import { useOrbitStore } from "@/lib/store";

export default function OrchestrationPage() {
  const operator = useOrbitStore((s) => s.operator);
  const [runs, setRuns] = useState<OrchestrationRunTrace[]>([]);
  const [objective, setObjective] = useState(
    "Observe target T1 while maintaining power and thermal safety margins."
  );
  const [strategy, setStrategy] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!operator) return;
    void api
      .orchestrationRuns()
      .then(setRuns)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load runs"));
  }, [operator]);

  async function handleRun(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api.runOrchestration({
        spacecraft_id: "SC-1",
        objective,
        strategy: strategy || null,
      });
      setRuns((prev) => [res.trace, ...prev.filter((r) => r.run_id !== res.trace.run_id)]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Orchestration failed");
    } finally {
      setBusy(false);
    }
  }

  const latest = runs[0];
  const canRun = operator?.role === "OPERATOR" || operator?.role === "ADMIN";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-lg font-semibold tracking-tight">
          Phase 5 — Meta-Agent &amp; Dynamic Team Formation
        </h1>
        <p className="text-xs text-[#8b9bb4]">
          Authoritative backend formation plans, task dependency DAGs, handoffs, and resource usage
        </p>
      </div>

      {!operator ? (
        <div className="rounded border border-[#1f2d3d] bg-[#111822] p-5 text-xs text-[#8b9bb4]">
          Sign in on the Safety &amp; AI page to inspect or run Meta-Agent orchestration.
        </div>
      ) : (
        <>
          {canRun && (
            <section className="rounded border border-[#1f2d3d] bg-[#111822] p-5">
              <form onSubmit={handleRun} className="space-y-3 text-xs">
                <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
                  <input
                    type="text"
                    value={objective}
                    onChange={(e) => setObjective(e.target.value)}
                    className="md:col-span-3 rounded border border-[#1f2d3d] bg-[#0a0e14] px-3 py-2 text-[#e6edf3]"
                  />
                  <select
                    value={strategy}
                    onChange={(e) => setStrategy(e.target.value)}
                    className="rounded border border-[#1f2d3d] bg-[#0a0e14] px-3 py-2 text-[#e6edf3]"
                  >
                    <option value="">Auto Strategy</option>
                    <option value="MINIMAL">MINIMAL</option>
                    <option value="RISK_AWARE">RISK_AWARE</option>
                    <option value="INCIDENT_DRIVEN">INCIDENT_DRIVEN</option>
                    <option value="RESOURCE_CONSTRAINED">RESOURCE_CONSTRAINED</option>
                    <option value="FALLBACK">FALLBACK</option>
                  </select>
                </div>
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded bg-[#3b82f6] hover:bg-[#2563eb] px-4 py-1.5 font-medium text-white disabled:opacity-50"
                >
                  {busy ? "Running..." : "Run Dynamic Formation"}
                </button>
              </form>
            </section>
          )}

          {error && (
            <div className="rounded border border-[#ef4444]/40 bg-[#ef4444]/10 px-4 py-2 text-xs font-mono text-[#ef4444]">
              {error}
            </div>
          )}

          {latest && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 text-xs">
              <section className="rounded border border-[#1f2d3d] bg-[#111822] p-5 space-y-3">
                <div className="flex justify-between items-center border-b border-[#1f2d3d] pb-2">
                  <h2 className="text-sm font-semibold">Formation Plan</h2>
                  <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-[#3b82f6]/15 text-[#3b82f6]">
                    {latest.formation_plan.strategy}
                  </span>
                </div>
                <p className="text-[#e6edf3]">{latest.formation_plan.selection_rationale}</p>
                <div className="font-mono text-[11px] text-[#8b9bb4]">
                  RUN: {latest.run_id} · {formatUtcShort(latest.timestamp)}
                </div>
                <div>
                  <div className="font-mono text-[10px] text-[#10b981] mb-1">
                    SELECTED AGENTS ({latest.formation_plan.selected_agents.length})
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {latest.formation_plan.selected_agents.map((a) => (
                      <span
                        key={a}
                        className="font-mono text-[11px] px-2 py-0.5 rounded bg-[#0a0e14] border border-[#10b981]/40 text-[#10b981]"
                      >
                        {a}
                      </span>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="font-mono text-[10px] text-[#8b9bb4] mb-1">
                    EXCLUDED AGENTS ({latest.formation_plan.excluded_agents.length})
                  </div>
                  <div className="space-y-1 max-h-36 overflow-y-auto">
                    {latest.formation_plan.excluded_agents.map((ex) => (
                      <div key={ex.agent_id} className="font-mono text-[10px] text-[#8b9bb4]">
                        {ex.agent_id}: {ex.reason}
                      </div>
                    ))}
                  </div>
                </div>
              </section>

              <section className="rounded border border-[#1f2d3d] bg-[#111822] p-5 space-y-3">
                <div className="flex justify-between items-center border-b border-[#1f2d3d] pb-2">
                  <h2 className="text-sm font-semibold">Task Graph &amp; Resource Usage</h2>
                  <span className="font-mono text-[11px] text-[#10b981]">
                    {latest.team_result.status}
                  </span>
                </div>
                <div className="grid grid-cols-3 gap-2 font-mono text-[11px] tabular-telemetry">
                  <div>TOKENS: {latest.team_result.resource_usage.tokens_used}</div>
                  <div>TOOLS: {latest.team_result.resource_usage.tool_calls}</div>
                  <div>LATENCY: {latest.team_result.resource_usage.runtime_ms.toFixed(1)} ms</div>
                </div>
                <div className="space-y-1.5">
                  {latest.task_records.map((tr) => (
                    <div
                      key={tr.task_id}
                      className="rounded border border-[#1f2d3d] bg-[#0a0e14] px-3 py-2 font-mono text-[11px] flex justify-between"
                    >
                      <span>
                        {tr.task_id} ({tr.assigned_agent_id})
                      </span>
                      <span className="text-[#3b82f6]">{tr.status}</span>
                    </div>
                  ))}
                </div>
                <div className="font-mono text-[11px] text-[#8b9bb4] pt-2 border-t border-[#1f2d3d]">
                  PROPOSAL ID: {latest.proposal_id ?? "--"} · HANDOFFS: {latest.handoffs.length} ·
                  VERIFIED: {latest.team_result.verification_report?.passed ? "PASS" : "FAIL"}
                </div>
              </section>
            </div>
          )}
        </>
      )}
    </div>
  );
}
