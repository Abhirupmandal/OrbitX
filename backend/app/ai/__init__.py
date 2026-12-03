"""ORBIT-X Phase 4: Agentic Intelligence (proposal-only, zero execution authority).

Import-direction invariant (docs/PHASE_4_ARCHITECTURE.md §12):
- ``app.ai.*`` may import from ``app.domain``, ``app.tools``, ``app.intelligence``,
  ``app.twin``, ``app.safety``, ``app.platform``.
- Frozen Phase 1–3 packages MUST NOT import from ``app.ai``.
"""
