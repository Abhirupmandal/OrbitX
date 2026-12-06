# ORBIT-X Phase 6.2 — Local Model Selection

**Status:** **APPROVED & VERIFIED (`qwen2.5:1.5b`)**  
**Preflight Reference:** [PHASE_6_2_HARDWARE_PREFLIGHT.md](PHASE_6_2_HARDWARE_PREFLIGHT.md)

---

## 1. Selected Model Specification (Verified on Host)

| Field | Value |
| --- | --- |
| **Exact Model Identifier** | `qwen2.5:1.5b` (`qwen2.5:1.5b-q4` in ORBIT-X `ModelRegistry`) |
| **Immutable Ollama ID / Digest** | `65ec06548149` (blob `183715c43589`) |
| **Architecture & Parameters** | `qwen2`, `1.5B` |
| **Quantization** | `Q4_K_M` |
| **Disk Size** | `986 MB` stored in `F:\orbitx_models` (`OLLAMA_MODELS=F:\orbitx_models`) |
| **Context Length** | `32768` native (`4096` ORBIT-X `HardwareBudget` cap) |
| **License** | `Apache License 2.0` |
| **Inference Backend** | Ollama `v0.40.21` (`F:\ollama\ollama.exe` on `127.0.0.1:11434`) |
| **Measured VRAM Footprint** | `1753.7`–`1760.7 MiB` total GPU used (`+1283`–`+1290 MiB` over `470 MiB` baseline on RTX 3050 6GB) |
| **Measured Host RAM (Ollama)** | `~54.2 MB` |

## 2. Why Selected

- Apache-2.0 open-weight model, zero proprietary/cloud API dependency.
- Fits comfortably within RTX 3050 6GB (`5532 MiB` free VRAM) and `F:/` (`113.95 GB` free disk), avoiding `C:/` (`4.96 GB` free).
- Already modeled in ORBIT-X `ModelRegistry` (`qwen2.5:1.5b-q4`) and supports Ollama JSON mode (`format: "json"`).
