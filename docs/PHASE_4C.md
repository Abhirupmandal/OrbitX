# ORBIT-X Phase 4C — Human-in-the-Loop Authorization & Controlled Execution

**Status:** IMPLEMENTED  
**Priority:** Safety-Critical  
**Precedence:** `SAFETY.md` > `SECURITY.md` > `ARCHITECTURE.md` > Phase 4C contracts

---

## 1. Overview & Authority Model

Phase 4C implements an authenticated, two-stage Human-in-the-Loop (HITL) authorization and controlled execution workflow on top of the frozen Phase 1–3 deterministic core and Phase 4A/4B proposal-only AI layer.

Authority hierarchy (non-negotiable):

1. Physical and deterministic constraints
2. Safety subsystem (`backend/app/safety/`)
3. Deterministic validation
4. `ExecutionGate` (`backend/app/safety/gate.py`)
5. Authenticated human authorization (`backend/app/security/`, `backend/app/approvals/`)
6. AI proposal (`backend/app/ai/`, lowest authority, `can_execute=False`)

Human approval authorizes **consideration** of an exact, immutable proposal; it never overrides deterministic safety policies or the `ExecutionGate`.

---

## 2. Authentication & RBAC (`backend/app/security/auth.py`)

- **Password hashing:** `PBKDF2-HMAC-SHA256` with 120,000 iterations and random 16-byte per-user salts, verified via constant-time `hmac.compare_digest`.
- **Token signing:** `HS256` signed bearer JWTs using `ORBITX_AUTH_SECRET` (ephemeral process-scoped secret in `development`/`test` only; required in production).
- **Server-side RBAC (`OperatorRole`):**
  - `VIEWER`: inspect approvals and audit history (`GET /approvals`, `GET /approvals/{id}`, `GET /approvals/{id}/audit`).
  - `OPERATOR`: create approval requests, approve, reject, revoke, and trigger controlled execution.
  - `ADMIN`: manage operator accounts (`POST /auth/operators`) and perform operator actions; never bypasses safety checks.

---

## 3. Approval Lifecycle & Proposal Immutability (`backend/app/approvals/`)

- **States (`ApprovalStatus`):** `PENDING`, `APPROVED`, `REJECTED`, `EXPIRED`, `REVOKED`, `EXECUTING`, `EXECUTED`, `EXECUTION_FAILED`, `SAFETY_REJECTED`.
- **Explicit transitions (`VALID_APPROVAL_TRANSITIONS`):** Invalid state transitions raise `ConflictError` (HTTP `409`).
- **Canonical proposal fingerprint (`compute_proposal_hash`):** SHA-256 over `proposal_id`, `proposal_version`, `mission_id`, `agent_id`, `objective`, `proposed_actions`, and `gate_evaluations`. Verified at request creation, Stage A approval, and Stage B execution.

---

## 4. Two-Stage Execution & TOCTOU Protection

- **Stage A (Approval):** Authenticates operator, verifies role, checks expiration, verifies `proposal_hash`, evaluates `ApprovalPolicyEngine` against current `SpacecraftState`, records `ApprovalDecision` + `state_version_at_approval` + `battery_soc_at_approval`, and transitions `PENDING -> APPROVED`.
- **Stage B (Execution):**
  1. Checks `execution_idempotency_key` for safe replay.
  2. Performs atomic compare-and-set DB `UPDATE` (`APPROVED -> EXECUTING`) to prevent concurrent double execution.
  3. Re-verifies `proposal_hash` and expiration.
  4. Re-reads current authoritative `SpacecraftState` from `TwinService` and enforces TOCTOU checks (operational battery floor, thermal nominal, comms link up, non-`SAFE` mode).
  5. Submits the exact approved action to `ExecutionGate.submit(..., human_approval=HumanApprovalContext(...))`.
  6. Applies `TwinStateUpdate(kind=UpdateKind.EXECUTED, ...)` to `TwinService` **only** if the gate approves and executes.

---

## 5. API Endpoints & Events

- **Auth:** `POST /auth/login`, `GET /auth/me`, `POST /auth/operators`
- **Approvals:** `POST /approvals`, `GET /approvals`, `GET /approvals/{id}`, `GET /approvals/{id}/audit`, `POST /approvals/{id}/approve`, `POST /approvals/{id}/reject`, `POST /approvals/{id}/revoke`, `POST /approvals/{id}/execute`
- **Events (`EventType`):** `APPROVAL_REQUESTED`, `APPROVAL_GRANTED`, `APPROVAL_REJECTED`, `APPROVAL_EXPIRED`, `APPROVAL_REVOKED`, `EXECUTION_REQUESTED`, `EXECUTION_STARTED`, `EXECUTION_COMPLETED`, `EXECUTION_FAILED`, `EXECUTION_REJECTED`.

---

## 6. Frontend `/safety` & WebSocket Integration

- Operator sign-in bar (`POST /auth/login`) storing the bearer token in `sessionStorage`.
- Two-step confirmation (`Review & Decide` → `Confirm Approve` / `Confirm Reject`) and a separate `Execute via Gate` action.
- `/events/ws` rehydrates `/approvals`, `/twin/SC-1`, and `/twin/SC-1/state` whenever `APPROVAL_*`, `EXECUTION_*`, or `STATE_UPDATED` events arrive.

---

## 7. Known Limitations

- `TwinService` maintains active twin engines in process memory alongside persisted `SpacecraftStateRow` snapshots.
- No multi-operator two-person rule (quorum > 1) is enforced yet.
- Rate limiting relies on upstream reverse proxy / gateway in production deployments.
