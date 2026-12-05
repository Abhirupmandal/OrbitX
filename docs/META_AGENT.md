# ORBIT-X Meta-Agent (`backend/app/ai/formation/meta_agent.py`)

## Responsibilities
- Analyzes `AiContext` into `IntelligenceRequirement` (`FACT` / `INFERENCE` / `ASSUMPTION` / `REQUIREMENT`).
- Invokes `DynamicTeamFormationEngine` to select a bounded team.
- Decomposes the `FormationPlan` into a `TaskDefinition` DAG.
- Performs bounded adaptive team revision (`max_revisions = 2`) when new evidence requires additional specialist capabilities.

## Authority Limits
- Cannot execute spacecraft actions, mutate `SpacecraftState`, approve proposals, or alter agent permissions.
