"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { formatUtcShort } from "@/lib/format";
import { useOrbitStore } from "@/lib/store";

export default function MissionControlPage() {
  const agentCard = useOrbitStore((s) => s.agentCard);
  const proposals = useOrbitStore((s) => s.proposals);
  const events = useOrbitStore((s) => s.events);
  const prependProposal = useOrbitStore((s) => s.prependProposal);

  const [objective, setObjective] = useState(
    "Observe target T1 while maintaining power and thermal safety margins."
  );
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  async function handlePropose(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setSubmitError(null);
    try {
      const res = await api.propose({ spacecraft_id: "SC-1", objective });
      prependProposal(res.proposal, res.trace);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Request failed");
    } finally {
      setSubmitting(false);
    }
  }

  const latestProposal = proposals[0];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Mission Control</h1>
          <p className="text-xs text-[#8b9bb4]">
            Authoritative backend state &amp; Phase 4 proposal-only reasoning
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Phase 4 Reasoning Trigger + Agent Card */}
        <div className="lg:col-span-2 space-y-5">
          <section className="rounded border border-[#1f2d3d] bg-[#111822] p-5">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-sm font-semibold">Request AI Decision Proposal</h2>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[#3b82f6]/15 text-[#3b82f6]">
                PROPOSAL-ONLY · GATE-VALIDATED
              </span>
            </div>
            <form onSubmit={handlePropose} className="space-y-3">
              <input
                type="text"
                value={objective}
                onChange={(e) => setObjective(e.target.value)}
                className="w-full rounded border border-[#1f2d3d] bg-[#0a0e14] px-3 py-2 text-sm text-[#e6edf3] focus:outline-none focus:border-[#3b82f6]"
                placeholder="Mission objective..."
              />
              <div className="flex items-center justify-between">
                <span className="text-xs text-[#8b9bb4]">
                  Output is inert until evaluated by ExecutionGate &amp; approved by operator.
                </span>
                <button
                  type="submit"
                  disabled={submitting}
                  className="px-4 py-1.5 rounded bg-[#3b82f6] hover:bg-[#2563eb] disabled:opacity-50 text-xs font-medium text-white transition-colors"
                >
                  {submitting ? "Submitting..." : "Run Reasoning Cycle"}
                </button>
              </div>
              {submitError && (
                <p className="text-xs text-[#ef4444] font-mono">{submitError}</p>
              )}
            </form>
          </section>

          {/* Latest Decision Proposal */}
          <section className="rounded border border-[#1f2d3d] bg-[#111822] p-5">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-sm font-semibold">Latest DecisionProposal</h2>
              {latestProposal && (
                <div className="flex items-center gap-2 font-mono text-[11px]">
                  <span className="px-2 py-0.5 rounded bg-[#16202e] text-[#e6edf3]">
                    VAL: {latestProposal.validation_status}
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded ${
                      latestProposal.safety_status === "REJECTED"
                        ? "bg-[#ef4444]/15 text-[#ef4444]"
                        : latestProposal.safety_status === "PENDING_HUMAN"
                          ? "bg-[#f59e0b]/15 text-[#f59e0b]"
                          : "bg-[#10b981]/15 text-[#10b981]"
                    }`}
                  >
                    GATE: {latestProposal.safety_status}
                  </span>
                </div>
              )}
            </div>

            {!latestProposal ? (
              <p className="text-xs text-[#8b9bb4]">
                No DecisionProposal recorded in this session yet.
              </p>
            ) : (
              <div className="space-y-3 text-xs">
                <p className="text-[#e6edf3]">{latestProposal.situation_summary}</p>
                <div className="grid grid-cols-2 gap-3 font-mono text-[11px] text-[#8b9bb4]">
                  <div>PROPOSAL ID: {latestProposal.proposal_id}</div>
                  <div>CONFIDENCE: {(latestProposal.confidence * 100).toFixed(0)}%</div>
                </div>
                {latestProposal.proposed_actions.length > 0 && (
                  <div className="border-t border-[#1f2d3d] pt-3 space-y-2">
                    <div className="text-[11px] font-mono text-[#8b9bb4]">
                      PROPOSED ACTIONS (INERT)
                    </div>
                    {latestProposal.proposed_actions.map((act) => (
                      <div
                        key={act.proposal_ref_id}
                        className="rounded border border-[#1f2d3d] bg-[#0a0e14] p-3 font-mono"
                      >
                        <div className="text-[#3b82f6] font-semibold">
                          {act.tool_name}({JSON.stringify(act.parameters)})
                        </div>
                        <div className="text-[#8b9bb4] mt-1 font-sans">{act.rationale}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>
        </div>

        {/* Right Rail: Agent Card + Recent Authoritative Events */}
        <div className="space-y-5">
          <section className="rounded border border-[#1f2d3d] bg-[#111822] p-5">
            <h2 className="text-sm font-semibold mb-3">Mission Reasoning Agent</h2>
            {!agentCard ? (
              <p className="text-xs text-[#8b9bb4]">Loading agent card...</p>
            ) : (
              <div className="space-y-2 text-xs">
                <div className="flex justify-between font-mono">
                  <span className="text-[#8b9bb4]">ID</span>
                  <span>{agentCard.agent_id}</span>
                </div>
                <div className="flex justify-between font-mono">
                  <span className="text-[#8b9bb4]">RISK CEILING</span>
                  <span className="text-[#10b981]">{agentCard.risk_ceiling}</span>
                </div>
                <div className="flex justify-between font-mono">
                  <span className="text-[#8b9bb4]">STATUS</span>
                  <span>{agentCard.status}</span>
                </div>
                <div className="pt-2 border-t border-[#1f2d3d]">
                  <div className="text-[11px] font-mono text-[#8b9bb4] mb-1.5">
                    ALLOWED TOOLS ({agentCard.allowed_tools.length})
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {agentCard.allowed_tools.map((t) => (
                      <span
                        key={t}
                        className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-[#0a0e14] border border-[#1f2d3d] text-[#8b9bb4]"
                      >
                        {t}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </section>

          <section className="rounded border border-[#1f2d3d] bg-[#111822] p-5">
            <h2 className="text-sm font-semibold mb-3">Recent Events</h2>
            <div className="space-y-2 max-h-72 overflow-y-auto">
              {events.slice(0, 12).map((ev) => (
                <div
                  key={ev.event_id}
                  className="rounded border border-[#1f2d3d] bg-[#0a0e14] px-3 py-2 text-xs"
                >
                  <div className="flex items-center justify-between font-mono text-[11px]">
                    <span className="text-[#3b82f6]">{ev.type}</span>
                    <span className="text-[#8b9bb4]">{ev.source_subsystem}</span>
                  </div>
                  <div className="text-[10px] font-mono text-[#8b9bb4] mt-1">
                    {formatUtcShort(ev.timestamp)}
                  </div>
                </div>
              ))}
              {events.length === 0 && (
                <p className="text-xs text-[#8b9bb4]">No backend events recorded yet.</p>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
