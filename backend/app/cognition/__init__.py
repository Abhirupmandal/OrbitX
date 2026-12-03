"""Cognition layer: agents.

Phase 1 ships *deterministic* agents only — no LLM, no model inference, no
embeddings, no RAG. They exist to exercise the full proposal → gate → execution
pipeline and to act as the fixed baseline against which later adaptive
architectures are compared. The interfaces here (AgentCard, task handling,
proposal-only output) are the same ones future LLM-backed agents will implement,
so Phase 5 can replace agent *selection* without touching the gate or simulator.
"""
