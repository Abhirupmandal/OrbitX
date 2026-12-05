import type {
  AgentCard,
  AiRunTrace,
  ApprovalAuditRecord,
  ApprovalRequest,
  BackendEvent,
  DecisionProposal,
  ExecuteApprovalResponse,
  OperatorIdentity,
  OrchestrationRunTrace,
  SpacecraftStateSnapshot,
  TokenResponse,
  TwinSummary,
} from "./event-schema";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "http://127.0.0.1:8000";

export const WS_BASE = API_BASE.replace(/^http/, "ws");

const TOKEN_STORAGE_KEY = "orbitx_auth_token";

export function getAuthToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.sessionStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setAuthToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getAuthToken();
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });
  if (res.status === 401) {
    setAuthToken(null);
  }
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`API ${path} failed (${res.status}): ${text}`);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => fetchJson<{ status: string; version: string }>("/health"),
  login: (username: string, password: string) =>
    fetchJson<TokenResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => fetchJson<OperatorIdentity>("/auth/me"),
  twinSummary: (spacecraftId = "SC-1") => fetchJson<TwinSummary>(`/twin/${spacecraftId}`),
  twinState: async (spacecraftId = "SC-1"): Promise<SpacecraftStateSnapshot> => {
    const raw = await fetchJson<SpacecraftStateSnapshot | { state: SpacecraftStateSnapshot }>(
      `/twin/${spacecraftId}/state`
    );
    return "state" in raw && raw.state ? raw.state : (raw as SpacecraftStateSnapshot);
  },
  events: (limit = 100) => fetchJson<BackendEvent[]>(`/events?limit=${limit}`),
  agentCard: () => fetchJson<AgentCard>("/ai/agent-card"),
  proposals: () => fetchJson<DecisionProposal[]>("/ai/proposals"),
  traces: () => fetchJson<AiRunTrace[]>("/ai/traces"),
  propose: (payload: { spacecraft_id?: string; objective?: string }) =>
    fetchJson<{ proposal: DecisionProposal; trace: AiRunTrace }>("/ai/propose", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  approvals: () => fetchJson<ApprovalRequest[]>("/approvals"),
  createApproval: (proposalId: string, idempotencyKey?: string) =>
    fetchJson<ApprovalRequest>("/approvals", {
      method: "POST",
      body: JSON.stringify({ proposal_id: proposalId, idempotency_key: idempotencyKey }),
    }),
  approve: (approvalId: string, comment?: string, reason?: string) =>
    fetchJson<ApprovalRequest>(`/approvals/${approvalId}/approve`, {
      method: "POST",
      body: JSON.stringify({ comment: comment || null, reason: reason || "operator approved" }),
    }),
  reject: (approvalId: string, comment?: string, reason?: string) =>
    fetchJson<ApprovalRequest>(`/approvals/${approvalId}/reject`, {
      method: "POST",
      body: JSON.stringify({ comment: comment || null, reason: reason || "operator rejected" }),
    }),
  execute: (approvalId: string, idempotencyKey: string) =>
    fetchJson<ExecuteApprovalResponse>(`/approvals/${approvalId}/execute`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ idempotency_key: idempotencyKey }),
    }),
  approvalAudit: (approvalId: string) =>
    fetchJson<ApprovalAuditRecord[]>(`/approvals/${approvalId}/audit`),
  orchestrationRuns: () => fetchJson<OrchestrationRunTrace[]>("/orchestration/runs"),
  runOrchestration: (payload: {
    spacecraft_id?: string;
    objective?: string;
    strategy?: string | null;
  }) =>
    fetchJson<{ trace: OrchestrationRunTrace; proposal: DecisionProposal }>("/orchestration/run", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  agentRegistry: () => fetchJson<Array<Record<string, unknown>>>("/agents/registry"),
  modelStatus: () => fetchJson<Record<string, unknown>>("/models/status"),
  modelTraces: () => fetchJson<Array<Record<string, unknown>>>("/models/traces"),
};
