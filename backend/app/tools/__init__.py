"""Controlled tool runtime (docs/AGENT_CONTRACT.md §4).

Tools are the only sanctioned way for an agent's intent to affect spacecraft
state. Every tool declares its parameters as a typed Pydantic model and a risk
class. Tools are pure with respect to the authoritative state: they receive a
working copy and return the resulting copy.
"""
