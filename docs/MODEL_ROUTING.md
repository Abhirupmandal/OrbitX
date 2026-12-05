# Adaptive Model Routing (`backend/app/ai/routing/router.py`)

Implements five deterministic strategies:
- `QUALITY_FIRST`: selects the largest fitting available model within `HardwareBudget`.
- `LATENCY_FIRST`: minimizes latency profile (`ULTRA_LOW < LOW < MEDIUM < HIGH`).
- `RESOURCE_CONSTRAINED` / `ENERGY_AWARE`: minimizes VRAM and RAM footprint.
- `DETERMINISTIC_FALLBACK`: routes directly to `orbitx-deterministic-baseline`.

When resources or availability are insufficient, the router falls back cleanly to CPU/deterministic baseline or refuses if fallback is unavailable.
