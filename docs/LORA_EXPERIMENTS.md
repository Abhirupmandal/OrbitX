# LoRA Experiments (`backend/app/ai/routing/experiments.py`)

- **Configuration:** `LoRAExperimentConfig` (`rank_r=8`, `lora_alpha=16`, `target_modules=["q_proj", "v_proj"]`, `seed=42`).
- **Dataset Pipeline (`backend/app/ai/routing/dataset.py`):** enforces `SYNTHETIC`/`REAL` provenance, secret rejection, SHA-256 deduplication, and zero-leakage `train`/`validation`/`test` splits.
- **Host Status:** `check_lora_qlora_feasibility()` reports `lora_feasible=False` on this host because `torch.cuda.is_available()` is `False` and `transformers`/`peft` are not installed. No training was fabricated.
