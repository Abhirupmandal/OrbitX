# ORBIT-X Phase 6.2 — Hardware & Environment Preflight

**Baseline Commit:** `811c124`  
**Branch:** `feature/phase-6-2-real-local-inference`  
**Preflight Status:** **COMPLETE (No Local Model Runtime or Weights Installed)**

---

## 1. Inspected Hardware & Software Capabilities

| Component | Observed Value | Classification | Notes |
| --- | --- | --- | --- |
| **CPU** | `13th Gen Intel(R) Core(TM) i7-13700HX` (`24` logical cores) | **AVAILABLE** | Supports AVX2/CPU fallback |
| **Physical RAM** | `15.70 GB` total, `1.81 GB` currently free | **AVAILABLE** (constrained free RAM) | Closing background apps or using `<=1.5B` Q4 model recommended |
| **GPU & Driver** | `NVIDIA GeForce RTX 3050 6GB Laptop GPU`, Driver `610.91`, `6144 MiB` total / `5365 MiB` free VRAM | **AVAILABLE** | Hardware/driver present; does not imply PyTorch CUDA |
| **PyTorch CUDA** | `torch 2.10.0+cpu`, `torch.cuda.is_available() == False`, `cuda_version=None` | **UNAVAILABLE** | CPU-only PyTorch wheel installed |
| **Python** | `3.12.5` | **AVAILABLE** | Active project runtime |
| **Disk Space (`C:/`)** | `4.96 GB` free / `214.36 GB` total | **CONSTRAINED** | Too tight for default `%USERPROFILE%\.ollama` downloads |
| **Disk Space (`F:/`)** | `113.95 GB` free / `147.85 GB` total | **AVAILABLE** | Should store model weights (`OLLAMA_MODELS=F:\...` or local dir) |
| **Ollama** | Not on `PATH`, `%LOCALAPPDATA%\Programs\Ollama\ollama.exe` absent, `127.0.0.1:11434` timed out | **UNAVAILABLE** | Not installed / not running |
| **llama.cpp (`llama_cpp`)** | `NOT_INSTALLED` | **UNAVAILABLE** | Not installed in Python 3.12 |
| **Transformers / PEFT / bitsandbytes** | `NOT_INSTALLED` | **UNAVAILABLE** | Heavyweight frameworks not installed |
| **Existing Local Models** | `%USERPROFILE%\.ollama` absent, `%USERPROFILE%\.cache\huggingface` absent, no `.gguf`/`.safetensors` in `F:\ORBIT_X` | **UNAVAILABLE** | Zero local weights present |

## 2. Current ORBIT-X Dependency Versions

- `torch`: `2.10.0+cpu`
- `httpx`: `0.28.1`
- `fastapi`: `0.115.6`
- `pydantic`: `2.12.5`
- `sqlalchemy`: `2.0.41`
- `alembic`: `1.19.2`
- `pytest`: `9.1.1`
- `ruff`: installed

## 3. Preflight Conclusion & Download Boundary

- **Real local LLM inference is currently UNAVAILABLE** without installing a local runtime (e.g., Ollama or `llama-cpp-python`) and downloading a small quantized open-weight model onto `F:/` (avoiding `C:/` due to `4.96 GB` free space).
- Per Phase 6.2 Download Approval Boundary, no model weights or heavyweight frameworks have been downloaded or installed pending explicit user approval.
