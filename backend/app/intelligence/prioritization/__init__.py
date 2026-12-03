"""Deterministic operational prioritization (Phase 3 §17).

Priority answers *"what should autonomy pay attention to first?"* using an
explicit, additive, explainable score. Every contribution is recorded in the
:class:`~app.intelligence.models.AlertPriority` ``components`` map so a priority
can always be justified — there is no opaque scoring and no AI judgement.
"""

from app.intelligence.prioritization import engine

__all__ = ["engine"]
