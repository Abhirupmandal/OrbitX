# QLoRA Experiments (`backend/app/ai/routing/experiments.py`)

- **Configuration:** `QLoRAExperimentConfig` (`bnb_4bit_quant_type="nf4"`, `bnb_4bit_compute_dtype="float16"`, `vram_required_mb=4800`).
- **Host Feasibility:** `qlora_feasible=False` on this host (`torch.cuda.is_available() == False`, `transformers`/`peft`/`bitsandbytes` not installed). QLoRA remains optional and non-mandatory.
