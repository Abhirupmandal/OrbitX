# Phase 5 Known Limitations

1. **Deterministic specialist baseline:** All 10 specialists in `SpecialistRunner` are `DETERMINISTIC_TOOL_BACKED` in the offline default; stochastic LLM variance is not yet exercised in the 30-trial benchmark.
2. **Single-worker TwinService:** `TwinService` maintains active twin engines in process memory; multi-worker deployment (`WEB_CONCURRENCY > 1`) is unsupported in Phase 5.1.
3. **Git hosting discrepancy:** The repository remote is GitHub (`https://github.com/Abhirupmandal/OrbitX.git`), not GitLab, so GitLab-specific Issue/MR workflows were not created.
4. **Interactive browser walkthrough:** Automated Chrome DevTools verification could not connect because Chrome remote debugging (`DevToolsActivePort`) was not enabled on the host.
