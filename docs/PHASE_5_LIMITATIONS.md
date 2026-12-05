# ORBIT-X Phase 5–6.1 Limitations & Environmental Notes

1. **Deterministic Specialist Baseline:** All 10 specialist roles remain `DETERMINISTIC_TOOL_BACKED` in runtime execution. Phase 6/6.1 integrates `AdaptiveModelRouter`, `MetaAgent.assign_models(...)`, and `HardwareBudgetEnforcer` with deterministic fallback and mock-provider verification.
2. **No Live Local LLM Verification on Host:** On the verification host (NVIDIA GeForce RTX 3050 6GB Laptop GPU, 15.70 GiB RAM, Python 3.12.5), PyTorch is CPU-only (`torch.cuda.is_available() == False`), Ollama (`127.0.0.1:11434`) is not running, and `llama_cpp` / `transformers` / `peft` / `bitsandbytes` are not installed. Real local LLM inference and GPU VRAM measurement remain unverified until a local runtime is provisioned.
3. **In-Memory Single-Worker TwinService:** `TwinService` state is backed by SQLite/PostgreSQL snapshots, but live single-process locking assumes one backend worker.
4. **Git Hosting Discrepancy:** Original Phase 4C.1/5 prompts referenced GitLab; the configured `origin` remote is GitHub (`https://github.com/Abhirupmandal/OrbitX.git`).
5. **Browser Automation:** Chrome DevTools MCP (`browser` subagent) was used for live UI verification where applicable.
