"use client";

import { useState } from "react";
import { api, setAuthToken } from "@/lib/api";
import type { ApprovalAuditRecord, ApprovalRequest } from "@/lib/event-schema";
import { formatPercent, formatUtcShort } from "@/lib/format";
import { useOrbitStore } from "@/lib/store";

export default function SafetyAndAiPage() {
  const operator = useOrbitStore((s) => s.operator);
  const setOperator = useOrbitStore((s) => s.setOperator);
  const proposals = useOrbitStore((s) => s.proposals);
  const traces = useOrbitStore((s) => s.traces);
  const approvals = useOrbitStore((s) => s.approvals);
  const setApprovals = useOrbitStore((s) => s.setApprovals);
  const upsertApproval = useOrbitStore((s) => s.upsertApproval);
  const twinSummary = useOrbitStore((s) => s.twinSummary);
  const spacecraftState = useOrbitStore((s) => s.spacecraftState);
  const setTwin = useOrbitStore((s) => s.setTwin);

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [confirmApprovalId, setConfirmApprovalId] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [auditByApproval, setAuditByApproval] = useState<Record<string, ApprovalAuditRecord[]>>({});
  const [busyId, setBusyId] = useState<string | null>(null);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setAuthError(null);
    try {
      const res = await api.login(username, password);
      setAuthToken(res.access_token);
      setOperator(res.operator);
      setPassword("");
      const list = await api.approvals();
      setApprovals(list);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Authentication failed");
    }
  }

  function handleLogout() {
    setAuthToken(null);
    setOperator(null);
    setApprovals([]);
    setConfirmApprovalId(null);
  }

  async function handleRequestApproval(proposalId: string) {
    setActionError(null);
    setBusyId(proposalId);
    try {
      const req = await api.createApproval(proposalId, `req:${proposalId}`);
      upsertApproval(req);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to create approval request");
    } finally {
      setBusyId(null);
    }
  }

  async function handleConfirmApprove(approvalId: string) {
    setActionError(null);
    setBusyId(approvalId);
    try {
      const updated = await api.approve(approvalId, comment, "operator reviewed and approved");
      upsertApproval(updated);
      setConfirmApprovalId(null);
      setComment("");
      const audit = await api.approvalAudit(approvalId);
      setAuditByApproval((prev) => ({ ...prev, [approvalId]: audit }));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Approval failed");
    } finally {
      setBusyId(null);
    }
  }

  async function handleReject(approvalId: string) {
    setActionError(null);
    setBusyId(approvalId);
    try {
      const updated = await api.reject(approvalId, comment, "operator rejected");
      upsertApproval(updated);
      setConfirmApprovalId(null);
      setComment("");
      const audit = await api.approvalAudit(approvalId);
      setAuditByApproval((prev) => ({ ...prev, [approvalId]: audit }));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Rejection failed");
    } finally {
      setBusyId(null);
    }
  }

  async function handleExecute(approval: ApprovalRequest) {
    setActionError(null);
    setBusyId(approval.approval_id);
    try {
      const key = `exec:${approval.approval_id}:${approval.proposal_hash.slice(0, 12)}`;
      const res = await api.execute(approval.approval_id, key);
      upsertApproval(res.approval);
      const [audit, summary, state] = await Promise.all([
        api.approvalAudit(approval.approval_id),
        api.twinSummary("SC-1"),
        api.twinState("SC-1"),
      ]);
      setAuditByApproval((prev) => ({ ...prev, [approval.approval_id]: audit }));
      setTwin(summary, state);
      if (!res.executed) {
        setActionError(`Execution rejected/failed: ${res.reason}`);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Execution failed");
    } finally {
      setBusyId(null);
    }
  }

  async function handleLoadAudit(approvalId: string) {
    try {
      const audit = await api.approvalAudit(approvalId);
      setAuditByApproval((prev) => ({ ...prev, [approvalId]: audit }));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to load audit");
    }
  }

  const canAuthorize = operator?.role === "OPERATOR" || operator?.role === "ADMIN";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">
            Safety Center &amp; Human-in-the-Loop Authorization
          </h1>
          <p className="text-xs text-[#8b9bb4]">
            Two-stage authorization: authenticated human approval followed by deterministic ExecutionGate execution
          </p>
        </div>

        {/* Operator Auth Bar */}
        {operator ? (
          <div className="flex items-center gap-3 rounded border border-[#1f2d3d] bg-[#111822] px-3 py-2 text-xs font-mono">
            <span className="text-[#10b981]">{operator.username}</span>
            <span className="px-1.5 py-0.5 rounded bg-[#3b82f6]/15 text-[#3b82f6]">
              {operator.role}
            </span>
            <button
              type="button"
              onClick={handleLogout}
              className="text-[#8b9bb4] hover:text-[#e6edf3] underline"
            >
              Sign out
            </button>
          </div>
        ) : (
          <form onSubmit={handleLogin} className="flex flex-wrap items-center gap-2 text-xs">
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="Operator username"
              className="rounded border border-[#1f2d3d] bg-[#111822] px-2.5 py-1.5 text-[#e6edf3]"
            />
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Password"
              className="rounded border border-[#1f2d3d] bg-[#111822] px-2.5 py-1.5 text-[#e6edf3]"
            />
            <button
              type="submit"
              className="rounded bg-[#3b82f6] hover:bg-[#2563eb] px-3 py-1.5 font-medium text-white"
            >
              Sign In
            </button>
          </form>
        )}
      </div>

      {authError && (
        <div className="rounded border border-[#ef4444]/40 bg-[#ef4444]/10 px-4 py-2 text-xs font-mono text-[#ef4444]">
          {authError}
        </div>
      )}
      {actionError && (
        <div className="rounded border border-[#ef4444]/40 bg-[#ef4444]/10 px-4 py-2 text-xs font-mono text-[#ef4444]">
          {actionError}
        </div>
      )}

      {/* Current Spacecraft Snapshot for Reviewer Context */}
      {spacecraftState && twinSummary && (
        <section className="rounded border border-[#1f2d3d] bg-[#111822] px-5 py-3 flex flex-wrap gap-6 text-xs font-mono tabular-telemetry">
          <span>SPACECRAFT: {twinSummary.spacecraft_id}</span>
          <span>MODE: {twinSummary.mode}</span>
          <span>BATTERY SOC: {formatPercent(spacecraftState.power.battery_soc)}</span>
          <span>THERMAL: {spacecraftState.thermal.status}</span>
          <span>COMMS: {spacecraftState.comms.link_status}</span>
          <span>TWIN VERSION: v{twinSummary.version}</span>
        </section>
      )}

      {/* Pending & Recorded Approvals */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold">Approval Requests (Authoritative Backend State)</h2>
        {!operator ? (
          <div className="rounded border border-[#1f2d3d] bg-[#111822] p-5 text-xs text-[#8b9bb4]">
            Sign in with an authenticated operator account to inspect and act on approval requests.
          </div>
        ) : approvals.length === 0 ? (
          <div className="rounded border border-[#1f2d3d] bg-[#111822] p-5 text-xs text-[#8b9bb4]">
            No approval requests recorded yet. Submit a proposal below for human review.
          </div>
        ) : (
          approvals.map((ap) => {
            const linkedProposal = proposals.find((p) => p.proposal_id === ap.proposal_id);
            const audit = auditByApproval[ap.approval_id] ?? [];
            const isConfirming = confirmApprovalId === ap.approval_id;
            return (
              <div
                key={ap.approval_id}
                className="rounded border border-[#1f2d3d] bg-[#111822] p-5 space-y-4 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1f2d3d] pb-3">
                  <div className="font-mono space-x-3">
                    <span className="text-[#3b82f6] font-semibold">{ap.approval_id}</span>
                    <span className="text-[#8b9bb4]">PROPOSAL: {ap.proposal_id}</span>
                    <span className="text-[#8b9bb4]">HASH: {ap.proposal_hash.slice(0, 12)}…</span>
                  </div>
                  <span
                    className={`font-mono text-[11px] px-2 py-0.5 rounded ${
                      ap.status === "EXECUTED"
                        ? "bg-[#10b981]/15 text-[#10b981]"
                        : ap.status === "APPROVED"
                          ? "bg-[#3b82f6]/15 text-[#3b82f6]"
                          : ap.status === "PENDING"
                            ? "bg-[#f59e0b]/15 text-[#f59e0b]"
                            : "bg-[#ef4444]/15 text-[#ef4444]"
                    }`}
                  >
                    {ap.status}
                  </span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-3 font-mono text-[11px] text-[#8b9bb4]">
                  <div>CREATED: {formatUtcShort(ap.created_at)}</div>
                  <div>EXPIRES: {formatUtcShort(ap.expires_at)}</div>
                  <div>REQUIRED ROLE: {ap.required_role}</div>
                </div>

                {linkedProposal && (
                  <div className="rounded border border-[#1f2d3d] bg-[#0a0e14] p-3 space-y-2">
                    <div className="text-[#e6edf3]">{linkedProposal.situation_summary}</div>
                    {linkedProposal.proposed_actions.map((act) => (
                      <div key={act.proposal_ref_id} className="font-mono text-[11px] text-[#3b82f6]">
                        {act.tool_name}({JSON.stringify(act.parameters)}) — {act.rationale}
                      </div>
                    ))}
                  </div>
                )}

                {ap.failure_reason && (
                  <div className="rounded border border-[#ef4444]/40 bg-[#ef4444]/10 p-3 font-mono text-[11px] text-[#ef4444]">
                    FAILURE / REJECTION: {ap.failure_reason}
                  </div>
                )}

                {/* Stage A: Explicit Confirmation for Approve / Reject */}
                {ap.status === "PENDING" && canAuthorize && (
                  <div className="space-y-3 border-t border-[#1f2d3d] pt-3">
                    {isConfirming ? (
                      <div className="space-y-2 rounded border border-[#f59e0b]/40 bg-[#f59e0b]/10 p-3">
                        <div className="font-semibold text-[#f59e0b]">
                          Confirm Authorization Decision (Hash {ap.proposal_hash.slice(0, 12)}…)
                        </div>
                        <input
                          type="text"
                          value={comment}
                          onChange={(e) => setComment(e.target.value)}
                          placeholder="Optional operator comment..."
                          className="w-full rounded border border-[#1f2d3d] bg-[#0a0e14] px-2.5 py-1.5 text-[#e6edf3]"
                        />
                        <div className="flex gap-2">
                          <button
                            type="button"
                            disabled={busyId === ap.approval_id}
                            onClick={() => void handleConfirmApprove(ap.approval_id)}
                            className="rounded bg-[#10b981] hover:bg-[#059669] px-3 py-1.5 font-medium text-white disabled:opacity-50"
                          >
                            Confirm Approve
                          </button>
                          <button
                            type="button"
                            disabled={busyId === ap.approval_id}
                            onClick={() => void handleReject(ap.approval_id)}
                            className="rounded bg-[#ef4444] hover:bg-[#dc2626] px-3 py-1.5 font-medium text-white disabled:opacity-50"
                          >
                            Confirm Reject
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmApprovalId(null)}
                            className="rounded border border-[#1f2d3d] px-3 py-1.5 text-[#8b9bb4]"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex gap-2">
                        <button
                          type="button"
                          onClick={() => setConfirmApprovalId(ap.approval_id)}
                          className="rounded bg-[#3b82f6] hover:bg-[#2563eb] px-3 py-1.5 font-medium text-white"
                        >
                          Review &amp; Decide
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {/* Stage B: Separate Explicit Execution Button */}
                {ap.status === "APPROVED" && canAuthorize && (
                  <div className="flex items-center justify-between border-t border-[#1f2d3d] pt-3">
                    <span className="text-[#8b9bb4]">
                      Approved at twin v{ap.state_version_at_approval ?? "?"} (SoC{" "}
                      {ap.battery_soc_at_approval != null
                        ? formatPercent(ap.battery_soc_at_approval)
                        : "--"}
                      ). Execution revalidates current state via ExecutionGate.
                    </span>
                    <button
                      type="button"
                      disabled={busyId === ap.approval_id}
                      onClick={() => void handleExecute(ap)}
                      className="rounded bg-[#10b981] hover:bg-[#059669] px-4 py-1.5 font-medium text-white disabled:opacity-50"
                    >
                      Execute via Gate
                    </button>
                  </div>
                )}

                {/* Audit History */}
                <div className="border-t border-[#1f2d3d] pt-3 space-y-2">
                  <button
                    type="button"
                    onClick={() => void handleLoadAudit(ap.approval_id)}
                    className="font-mono text-[11px] text-[#3b82f6] hover:underline"
                  >
                    {audit.length > 0 ? `Audit Trail (${audit.length})` : "Load Audit Trail"}
                  </button>
                  {audit.length > 0 && (
                    <div className="space-y-1">
                      {audit.map((rec) => (
                        <div
                          key={rec.audit_id}
                          className="font-mono text-[11px] bg-[#0a0e14] border border-[#1f2d3d] rounded px-3 py-1.5 flex justify-between"
                        >
                          <span>
                            {rec.event_type}: {rec.from_status ?? "NONE"} → {rec.to_status} (
                            {rec.actor_role})
                          </span>
                          <span className="text-[#8b9bb4]">{formatUtcShort(rec.timestamp)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            );
          })
        )}
      </section>

      {/* AI DecisionProposals */}
      <section className="space-y-4">
        <h2 className="text-sm font-semibold">AI DecisionProposals</h2>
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
                  {canAuthorize && p.proposed_actions.length > 0 && (
                    <button
                      type="button"
                      disabled={busyId === p.proposal_id}
                      onClick={() => void handleRequestApproval(p.proposal_id)}
                      className="rounded bg-[#3b82f6] hover:bg-[#2563eb] px-2.5 py-1 text-white disabled:opacity-50"
                    >
                      Request Approval
                    </button>
                  )}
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
