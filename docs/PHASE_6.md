# ORBIT-X Phase 6 — Adaptive Model Intelligence & Compute-Aware Inference

**Status:** IMPLEMENTED (Local-first routing, registry, dataset pipeline, observability, and experiment configs)

## Hardware Audit (Verified on Host)
- **GPU:** NVIDIA GeForce RTX 3050 6GB Laptop GPU (`6144 MiB` VRAM, driver `610.91`)
- **CUDA in PyTorch:** `torch.cuda.is_available() == False` (CPU-only PyTorch installed)
- **System RAM:** `15.70 GiB` (`16,858,472,448` bytes)
- **Python:** `3.12.5`
- **Local Backends:** `httpx` installed; Ollama not running; `transformers`, `peft`, `bitsandbytes`, `llama_cpp` not installed.

## Architecture
- `ModelRegistry`: tracks `AVAILABLE`, `UNAVAILABLE`, `UNLOADED`, `LOADING`, `READY`, `FAILED`.
- `AdaptiveModelRouter`: enforces `HardwareBudget` across `QUALITY_FIRST`, `LATENCY_FIRST`, `RESOURCE_CONSTRAINED`, `ENERGY_AWARE`, and `DETERMINISTIC_FALLBACK`.
- `ModelInferenceTraceRow`: durable SQLAlchemy persistence (Alembic `e6f7a8b9c0d1`).
- Read-only `/models/*` API + `/models` frontend view.
