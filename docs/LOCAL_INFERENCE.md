# Local Inference & Providers (`backend/app/ai/routing/adapters.py`)

- `DeterministicFallbackModelAdapter`: offline-first, zero-API baseline (always `READY`).
- `MockModelProvider`: mandatory CI/test provider.
- `OllamaModelAdapter`: local HTTP (`127.0.0.1:11434`), probed dynamically via `ModelRegistry.probe_ollama()`.
- `LlamaCppModelAdapter`: optional local GGUF inference; fails closed when `llama_cpp` is not installed.
