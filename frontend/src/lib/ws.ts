"use client";

import { useEffect } from "react";
import { api, getAuthToken, setAuthToken, WS_BASE } from "./api";
import type { BackendEvent } from "./event-schema";
import { useOrbitStore } from "./store";

/**
 * Hydrates initial REST snapshots and maintains a deduplicated WebSocket
 * subscription to the authoritative backend event stream (/events/ws).
 * Rehydrates twin & approvals from REST when approval/execution/state events arrive.
 */
export function useMissionStream() {
  const hydrateSnapshot = useOrbitStore((s) => s.hydrateSnapshot);
  const ingestEvent = useOrbitStore((s) => s.ingestEvent);
  const setWsStatus = useOrbitStore((s) => s.setWsStatus);
  const setError = useOrbitStore((s) => s.setError);
  const setOperator = useOrbitStore((s) => s.setOperator);
  const setApprovals = useOrbitStore((s) => s.setApprovals);
  const setTwin = useOrbitStore((s) => s.setTwin);

  useEffect(() => {
    let active = true;
    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    async function loadInitial() {
      try {
        const [twinSummary, spacecraftState, agentCard, events, proposals, traces] =
          await Promise.all([
            api.twinSummary("SC-1"),
            api.twinState("SC-1"),
            api.agentCard(),
            api.events(100),
            api.proposals(),
            api.traces(),
          ]);
        if (!active) return;
        hydrateSnapshot({
          twinSummary,
          spacecraftState,
          agentCard,
          events,
          proposals,
          traces,
        });

        if (getAuthToken()) {
          try {
            const [op, approvals] = await Promise.all([api.me(), api.approvals()]);
            if (active) {
              setOperator(op);
              setApprovals(approvals);
            }
          } catch {
            setAuthToken(null);
            if (active) setOperator(null);
          }
        }
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to connect to ORBIT-X backend");
        }
      }
    }

    async function rehydrateAfterEvent(ev: BackendEvent) {
      if (
        ev.type.startsWith("APPROVAL_") ||
        ev.type.startsWith("EXECUTION_") ||
        ev.type === "STATE_UPDATED" ||
        ev.type === "ACTION_EXECUTED"
      ) {
        try {
          const [twinSummary, spacecraftState] = await Promise.all([
            api.twinSummary("SC-1"),
            api.twinState("SC-1"),
          ]);
          if (active) setTwin(twinSummary, spacecraftState);
          if (getAuthToken()) {
            const approvals = await api.approvals();
            if (active) setApprovals(approvals);
          }
        } catch {
          // Ignore transient rehydration error
        }
      }
    }

    function connectWs() {
      if (!active) return;
      setWsStatus("connecting");
      ws = new WebSocket(`${WS_BASE}/events/ws`);
      ws.onopen = () => {
        if (active) setWsStatus("open");
      };
      ws.onmessage = (msg) => {
        if (!active) return;
        try {
          const ev = JSON.parse(msg.data) as BackendEvent;
          ingestEvent(ev);
          void rehydrateAfterEvent(ev);
        } catch {
          // Ignore malformed frame
        }
      };
      ws.onclose = () => {
        if (!active) return;
        setWsStatus("closed");
        reconnectTimer = setTimeout(connectWs, 3000);
      };
      ws.onerror = () => {
        ws?.close();
      };
    }

    void loadInitial();
    connectWs();

    return () => {
      active = false;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [hydrateSnapshot, ingestEvent, setApprovals, setError, setOperator, setTwin, setWsStatus]);
}
