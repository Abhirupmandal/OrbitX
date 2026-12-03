"use client";

import { useEffect } from "react";
import { api, WS_BASE } from "./api";
import type { BackendEvent } from "./event-schema";
import { useOrbitStore } from "./store";

/**
 * Hydrates initial REST snapshots and maintains a deduplicated WebSocket
 * subscription to the authoritative backend event stream (/events/ws).
 */
export function useMissionStream() {
  const hydrateSnapshot = useOrbitStore((s) => s.hydrateSnapshot);
  const ingestEvent = useOrbitStore((s) => s.ingestEvent);
  const setWsStatus = useOrbitStore((s) => s.setWsStatus);
  const setError = useOrbitStore((s) => s.setError);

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
        if (active) {
          hydrateSnapshot({
            twinSummary,
            spacecraftState,
            agentCard,
            events,
            proposals,
            traces,
          });
        }
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to connect to ORBIT-X backend");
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

    loadInitial();
    connectWs();

    return () => {
      active = false;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [hydrateSnapshot, ingestEvent, setError, setWsStatus]);
}
