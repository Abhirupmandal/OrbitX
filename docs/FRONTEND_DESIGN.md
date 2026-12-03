# ORBIT-X Frontend Design

Status: **Phase 0 — Design vision and architecture. No frontend code exists.**

The frontend is a **first-class component** of ORBIT-X. It is not a generic CRUD dashboard;
it is a mission-control interface: "NASA mission control × spacecraft digital twin × futuristic
AI command center."

---

## 1. Design principles

1. **Dark aerospace interface** — deep, calm backgrounds; restrained neon/glow used only to
   communicate state (alerts, active commands).
2. **Elegant and highly polished** — typography-led, generous spacing, fine borders,
   consistent grid.
3. **Information-dense but readable** — dense data with strong visual hierarchy; nothing
   decorative that does not communicate information.
4. **Real state only.** Every animation, value, and glow corresponds to a real event from the
   backend event stream. **No fake AI animations** pretending to represent backend activity.
5. **Meaningful animation** — transitions for real state changes (telemetry deltas, agent
   activation, safety decisions); motion communicates, never decorates.
6. **Real-time** — WebSocket-driven updates from the typed event stream
   ([`EVENT_MODEL.md`](EVENT_MODEL.md)).
7. **Excellent typography** — tabular numerals for telemetry (monospaced for data), strong
   hierarchy between system status, values, and narrative.
8. **Trustworthy provenance display** — simulated vs real data is visually distinguishable and
   always labeled (synthetic markers).

---

## 2. Screens (delivered across Milestones 1–5)

| Screen | Purpose | Key data |
| --- | --- | --- |
| 1. Mission Control | Mission lifecycle, goals, status, roster | MissionState, events, plan |
| 2. Digital Twin | 3D spacecraft + subsystem state (Three.js probe) | SpacecraftState, Telemetry |
| 3. Intelligence Formation | Team formation timeline, capabilities, agent cards | Roster, AGENT_ACTIVATED/DEACTIVATED |
| 4. Telemetry | Dense time-series charts | Telemetry, thresholds, anomalies |
| 5. Decision Trace | Per-decision trace tree (spans), tool calls, safety gate steps | Traces, Events |
| 6. Fault Lab | Fault injection control + anomaly inspection | Faults, ANOMALY_DETECTED |
| 7. Experiment Lab | Baseline A–H runs, metric comparison | Experiment, Metric |
| 8. Safety Center | Gate pipeline, human approvals queue, safe-mode state | SafetyCheck, gate events |
| 9. Knowledge / Memory | RAG corpus, memory tiers, retrieved context | Memory, RAG |
| 10. Constellation View | Multi-spacecraft map/orbits (Milestone 5) | Constellation state |

Screens 1–5 and 8 are the Phase-2 vertical slice; the rest follow capability.

---

## 3. Architecture

```
Next.js (App Router) + React + TypeScript
├── app/                    # routes per screen
├── components/ui/          # shadcn/ui primitives (dark theme tokens)
├── components/domain/      # mission-control components (TelemetryPanel, AgentCard, ...)
├── components/visual/      # Three.js scenes, ECharts/Plotly charts (probed)
├── lib/
│   ├── ws.ts               # WebSocket client: typed Event dispatch, reconnect, backfill
│   ├── event-schema.ts     # TS types derived from canonical JSON Schema (DATA_MODEL/EVENT_MODEL)
│   ├── format.ts           # SI formatting, quaternion/unit helpers
│   └── store.ts            # client state (Zustand) — derived from events only
├── hooks/                  # useTelemetry, useMission, useTrace, ...
└── styles/                 # Tailwind design tokens (theme)
```

Client state rule: **the frontend holds no authoritative state.** It is a projection of the
event stream plus REST snapshots (initial hydration + backfill). Deriving UI from the typed
event stream keeps the digital twin honest and the animation truthful.

---

## 4. Data flow

```
Backend Event System ──► WebSocket hub ──► lib/ws.ts ──► event dispatch
                                                          ├─► store update (typed)
                                                          ├─► component rerender
                                                          └─► animation trigger (only for real deltas)
REST (FastAPI) ──► snapshot hydration (initial state, history, backfill on reconnect)
```

- **WebSocket** for live events; **REST** for snapshots/history and write actions
  (operator approvals, fault injection) which themselves emit events.
- Reconnect logic re-subscribes and backfills missed events (at-least-once with dedup by
  `event_id`).

---

## 5. Visual language

- **Palette:** near-black base (#0a0e14 range), cool grey panels, one accent (signal blue),
  one warning (amber), one critical (red), success green; neon used at low saturation for
  active commands and alerts only.
- **Typography:** sans for UI (e.g., Inter), monospace tabular for numeric telemetry
  (e.g., JetBrains Mono / IBM Plex Mono). Numeric alignment never varies.
- **Layout:** grid-based, panelized; persistent left rail (system + mission), main telemetry
  canvas, right rail (active team, alerts).
- **Motion:** subtle fades/slides on state transitions; pulsing only for live alerts; all
  animation tied to real events (event IDs in the data).

---

## 6. Frontend technology decisions (recap, see TECHNOLOGY_DECISIONS.md)

- ADOPT: Next.js + React + TypeScript, Tailwind + shadcn/ui, Zustand (or similar) state, Framer
  Motion (subtle).
- PROBE in Milestone 1 (Phase 2 — Digital Twin): Three.js/R3F (digital twin); ECharts vs Plotly
  (telemetry charts) around Milestone 1/2.
- Rejected: generic dashboard kits; server-rendered animation gimmicks.

---

## 7. Frontend state integrity rule (binding)

Every major visual state must correspond to an authoritative, machine-readable backend state
or event. The frontend must never invent autonomous decisions, safety results, telemetry,
agent activity, or mission outcomes.

Authoritative events that visual state may render (non-exhaustive):

- `SAFETY_APPROVED`
- `AGENT_ACTIVATED`
- `PLAN_CREATED`
- `SIMULATION_COMPLETED`
- `MISSION_COMPLETED`

Rule: **the frontend holds no authoritative state.** It is a projection of the typed event
stream plus REST snapshots (see §4). Any animation, value, or glow in the UI must trace to a
backend state or event — the event ID is carried in the rendered data. Animations may
visualize real events but must never fabricate them. This rule is binding on all future
frontend work (see [`AGENTS.md`](../AGENTS.md) §8).

## 8. Anti-patterns (binding)

- ❌ Fake "AI thinking" spinner animations that do not correspond to real events.
- ❌ Showing predicted/simulated state as if it were real (provenance must be visible).
- ❌ Rebuilding authoritative state client-side from scattered sources.
- ❌ Decorative particles/gradients that carry no information.
- ❌ Polling loops where the event stream already exists.
- ❌ Rendering any safety result, agent activation, or mission outcome that was not received
  as a backend event (violates the state integrity rule).
