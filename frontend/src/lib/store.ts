import { create } from "zustand";
import type {
  AgentCard,
  AiRunTrace,
  ApprovalRequest,
  BackendEvent,
  DecisionProposal,
  OperatorIdentity,
  SpacecraftStateSnapshot,
  TwinSummary,
} from "./event-schema";

interface OrbitStore {
  connected: boolean;
  wsStatus: "connecting" | "open" | "closed";
  lastError: string | null;
  operator: OperatorIdentity | null;
  twinSummary: TwinSummary | null;
  spacecraftState: SpacecraftStateSnapshot | null;
  agentCard: AgentCard | null;
  events: BackendEvent[];
  eventIds: Set<string>;
  proposals: DecisionProposal[];
  traces: AiRunTrace[];
  approvals: ApprovalRequest[];
  setWsStatus: (status: "connecting" | "open" | "closed") => void;
  setError: (err: string | null) => void;
  setOperator: (op: OperatorIdentity | null) => void;
  setApprovals: (approvals: ApprovalRequest[]) => void;
  upsertApproval: (approval: ApprovalRequest) => void;
  setTwin: (twinSummary: TwinSummary, spacecraftState: SpacecraftStateSnapshot) => void;
  hydrateSnapshot: (data: {
    twinSummary: TwinSummary;
    spacecraftState: SpacecraftStateSnapshot;
    agentCard: AgentCard;
    events: BackendEvent[];
    proposals: DecisionProposal[];
    traces: AiRunTrace[];
  }) => void;
  ingestEvent: (event: BackendEvent) => void;
  prependProposal: (proposal: DecisionProposal, trace: AiRunTrace) => void;
}

export const useOrbitStore = create<OrbitStore>((set) => ({
  connected: false,
  wsStatus: "closed",
  lastError: null,
  operator: null,
  twinSummary: null,
  spacecraftState: null,
  agentCard: null,
  events: [],
  eventIds: new Set<string>(),
  proposals: [],
  traces: [],
  approvals: [],

  setWsStatus: (wsStatus) => set({ wsStatus, connected: wsStatus === "open" }),
  setError: (lastError) => set({ lastError }),
  setOperator: (operator) => set({ operator }),
  setApprovals: (approvals) => set({ approvals }),
  upsertApproval: (approval) =>
    set((state) => ({
      approvals: [
        approval,
        ...state.approvals.filter((a) => a.approval_id !== approval.approval_id),
      ],
    })),
  setTwin: (twinSummary, spacecraftState) => set({ twinSummary, spacecraftState }),

  hydrateSnapshot: (data) =>
    set(() => {
      const seen = new Set<string>();
      const deduped: BackendEvent[] = [];
      for (const ev of data.events) {
        if (!seen.has(ev.event_id)) {
          seen.add(ev.event_id);
          deduped.push(ev);
        }
      }
      return {
        twinSummary: data.twinSummary,
        spacecraftState: data.spacecraftState,
        agentCard: data.agentCard,
        events: deduped,
        eventIds: seen,
        proposals: data.proposals,
        traces: data.traces,
        lastError: null,
      };
    }),

  ingestEvent: (event) =>
    set((state) => {
      if (state.eventIds.has(event.event_id)) {
        return state;
      }
      const nextIds = new Set(state.eventIds);
      nextIds.add(event.event_id);
      return {
        eventIds: nextIds,
        events: [event, ...state.events].slice(0, 500),
      };
    }),

  prependProposal: (proposal, trace) =>
    set((state) => ({
      proposals: [proposal, ...state.proposals.filter((p) => p.proposal_id !== proposal.proposal_id)],
      traces: [trace, ...state.traces.filter((t) => t.run_id !== trace.run_id)],
    })),
}));
