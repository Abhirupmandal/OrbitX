# Quantization Experiments (`backend/app/ai/routing/experiments.py`)

Compares `FP16`, `INT8`, and `INT4` (`Q4_K_M`) against the host `6144 MiB` VRAM ceiling:
- `phi3.5:3.8b-fp16` (`7800 MB` VRAM) — **exceeds** 6 GB VRAM ceiling.
- `llama3.2:3b-q8` (`4200 MB` VRAM) — fits 6 GB VRAM.
- `qwen2.5:3b-q4` (`2600 MB` VRAM) & `qwen2.5:1.5b-q4` (`1400 MB` VRAM) — fit comfortably within 6 GB VRAM.
