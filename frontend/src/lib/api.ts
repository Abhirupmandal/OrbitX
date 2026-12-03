import type {
  AgentCard,
  AiRunTrace,
  BackendEvent,
  DecisionProposal,
  SpacecraftStateSnapshot,
  TwinSummary,
} from "./event-schema";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "http://127.0.0.1:8000";

export const WS_BASE = API_BASE.replace(/^http/, "ws");

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`API ${path} failed (${res.status}): ${text}`);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => fetchJson<{ status: string; version: string }>("/health"),
  twinSummary: (spacecraftId = "SC-1") => fetchJson<TwinSummary>(`/twin/${spacecraftId}`),
  twinState: (spacecraftId = "SC-1") =>
    fetchJson<SpacecraftStateSnapshot>(`/twin/${spacecraftId}/state`),
  events: (limit = 100) => fetchJson<BackendEvent[]>(`/events?limit=${limit}`),
  agentCard: () => fetchJson<AgentCard>("/ai/agent-card"),
  proposals: () => fetchJson<DecisionProposal[]>("/ai/proposals"),
  traces: () => fetchJson<AiRunTrace[]>("/ai/traces"),
  propose: (payload: { spacecraft_id?: string; objective?: string }) =>
    fetchJson<{ proposal: DecisionProposal; trace: AiRunTrace }>("/ai/propose", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
