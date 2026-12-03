# ORBIT-X Security Architecture

Status: **Phase 0 — Security requirements specification. No implementation.**

**Precedence: subordinate only to [`SAFETY.md`](SAFETY.md).** Security supports the
trust-boundary and fail-closed invariants of the architecture.

---

## 1. Security principles

1. **Never place secrets in source code.** Never commit `.env` files. Use `.env.example`.
2. **Least privilege.** Agents, tools, APIs, and operators get the minimum access required.
3. **Deny by default.** Unlisted tools, scopes, and permissions are denied.
4. **Treat untrusted data as data, never as instructions.** This is the core defense against
   prompt injection via RAG/retrieved text, web content, or telemetry payloads.
5. **Every state-changing path goes through the execution gate.** No bypass.
6. **Audit logs are append-only and cannot be written by agents.**
7. **Fail closed.** On authentication/authorization failure, access is denied, not granted.

---

## 2. Threat model (representative, phase-appropriate)

| Threat | Vector | Mitigation |
| --- | --- | --- |
| Prompt injection | RAG/retrieved text, web corpus, model API echoes | Isolate retrieved data from instructions; content sanitization; capability sandboxing |
| Malicious tool call | Agent/model emits dangerous tool call | Schema + permission + policy checks; tool registry deny-by-default |
| Unauthorized operator | Frontend/API abuse | Authentication (OAuth2/JWT or similar), RBAC, per-operator audit |
| Telemetry integrity | Injected/false telemetry | Provenance field (`SIMULATED`/`REAL`), signing/verification, schema validation |
| Secret exfiltration | Logs, prompts, errors | Secret scanning in CI, log redaction, prompt hygiene (no secrets in context) |
| Dependency compromise | Supply chain | Pinned deps, lockfiles, SBOM, license audit |
| Model API compromise (optional) | External provider | Treat as untrusted; never send raw control-plane internals; keep secrets out of prompts |
| Command tampering | Operator→gate path | Signed command payloads, integrity checks, audit |

---

## 3. Requirements by area

### 3.1 Authentication
- Operator identity for frontend and API (OAuth2 with local/self-hosted provider option).
- Machine identity for services/agents (short-lived tokens or mTLS where used).
- No anonymous state-changing access.

### 3.2 Authorization
- RBAC for operators (roles: observer, operator, researcher, admin) — least privilege.
- Agent/tool authorization enforced in the Execution Gate (see [`SAFETY.md`](SAFETY.md)).
- Deny-by-default for every permission surface.

### 3.3 Agent permissions
- Formal `Permissions` object per agent (tools, read/write memory scopes, risk ceiling).
- Enforced at Tool Runtime and the gate. No agent grants itself permissions.

### 3.4 Tool permissions
- Tool registry entries include permissions; runtime checks the caller, not the tool, for rights.
- Read-only vs state-changing vs high-risk separation at the tool level.

### 3.5 Secret handling
- Secrets only in environment / secret manager; `.env` git-ignored; `.env.example` documents keys.
- No secrets in logs, errors, telemetry, or prompts.
- CI secret scanner (`gitleaks`/`trufflehog`) in the Phase-1 pipeline.

### 3.6 Command integrity
- Proposed commands validated, permission-checked, safety-checked; execution records hash the
  full action + gate result to detect tampering.
- Command payloads carry signed operator intent where operator-initiated.

### 3.7 Audit logs
- Append-only, hash-chained; written only by the audit service (agents cannot write).
- Cover: logins, permission changes, gate decisions, human approvals, overrides, mission events.

### 3.8 Prompt injection resistance
- Retrieved corpus text is wrapped as **data**, never concatenated into instruction space
  without delimiters and sanitization.
- Agents have no tool capable of executing retrieved text as code.
- Telemetry-derived text is data.
- Optional: instruction/data tagging and output filtering in later phases.

### 3.9 Malicious tool calls
- All agent tool calls are validated against schemas, permission, and policy before any effect.
- High-risk and state-changing tool calls additionally require simulation + verification.
- Rate limits and budgets bound blast radius.

### 3.10 Telemetry integrity
- `source` field (`SIMULATED`/`REAL`) is mandatory and never inferred from content.
- Telemetry ingestion validates schema and envelope ranges; unexpected values become warnings,
  not commands.

### 3.11 Untrusted external data
- RAG corpus entries are versioned, license-checked, and provenance-tagged.
- Web/paper ingestion is read-only, rate-limited, and never granted execution context.
- Quarantine zone for unverified content before it enters semantic memory.

### 3.12 Sandboxing
- Agent processes run with restricted OS privileges (non-root, no shell access).
- Model providers (local or remote) are treated as untrusted compute boundaries.
- In Phase 1+, backend runs in containers; agents execute only via the Tool Runtime.

### 3.13 Dependency security
- Pinned versions + lockfiles (Python `uv`/`pip-tools`, Node `npm`/`pnpm`).
- `pip-audit` / `npm audit` in CI; SBOM export; license audit (see
  [`TECHNOLOGY_DECISIONS.md`](TECHNOLOGY_DECISIONS.md)).

---

## 4. Security invariants

- [ ] No secrets in source control or logs.
- [ ] Every state-changing path crosses the execution gate.
- [ ] Deny-by-default for agent/tool/operator permissions.
- [ ] Audit log append-only and agent-write-protected.
- [ ] Untrusted data cannot reach instruction space uncontained.
- [ ] Dependency/version scanning in CI from Phase 1.
