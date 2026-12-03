import { create } from "zustand";
import type {
  AgentCard,
  AiRunTrace,
  BackendEvent,
  DecisionProposal,
  SpacecraftStateSnapshot,
  TwinSummary,
} from "./event-schema";

interface OrbitStore {
  connected: boolean;
  wsStatus: "connecting" | "open" | "closed";
  lastError: string | null;
  twinSummary: TwinSummary | null;
  spacecraftState: SpacecraftStateSnapshot | null;
  agentCard: AgentCard | null;
  events: BackendEvent[];
  eventIds: Set<string>;
  proposals: DecisionProposal[];
  traces: AiRunTrace[];
  setWsStatus: (status: "connecting" | "open" | "closed") => void;
  setError: (err: string | null) => void;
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
  twinSummary: null,
  spacecraftState: null,
  agentCard: null,
  events: [],
  eventIds: new Set<string>(),
  proposals: [],
  traces: [],

  setWsStatus: (wsStatus) => set({ wsStatus, connected: wsStatus === "open" }),
  setError: (lastError) => set({ lastError }),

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
