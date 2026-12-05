"""Versioned dataset preparation pipeline with deduplication & leakage checks (Phase 6 §13)."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

_FORBIDDEN_SECRET_MARKERS = ("sk-", "ghp_", "password_hash", "bearer ", "orbitx_auth_secret")


class TrainingExample(BaseModel):
    """Schema-validated, provenance-tagged training example (§13)."""

    model_config = ConfigDict(extra="forbid")

    example_id: str
    task_type: str
    agent_role: str
    input_context: dict[str, Any]
    evidence_refs: list[str] = Field(min_length=1)
    expected_structured_output: dict[str, Any]
    labels: list[str] = Field(default_factory=list)
    synthetic_or_real: str  # "SYNTHETIC" | "REAL"
    source: str
    dataset_version: str = "6.0.0"

    @field_validator("synthetic_or_real")
    @classmethod
    def _check_synthetic_flag(cls, v: str) -> str:
        if v not in {"SYNTHETIC", "REAL"}:
            raise ValueError("synthetic_or_real must be 'SYNTHETIC' or 'REAL'")
        return v

    @field_validator("input_context", "expected_structured_output")
    @classmethod
    def _no_secrets(cls, v: dict[str, Any]) -> dict[str, Any]:
        serialized = json.dumps(v).lower()
        for marker in _FORBIDDEN_SECRET_MARKERS:
            if marker in serialized:
                raise ValueError(f"forbidden secret-like marker '{marker}' in dataset example")
        return v


class DatasetSplit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_version: str
    total_input: int
    deduplicated_count: int
    train: list[TrainingExample]
    validation: list[TrainingExample]
    test: list[TrainingExample]
    leakage_detected: bool = False
    synthetic_count: int = 0
    real_count: int = 0


def _content_fingerprint(ex: TrainingExample) -> str:
    payload = json.dumps(
        {
            "task_type": ex.task_type,
            "agent_role": ex.agent_role,
            "input_context": ex.input_context,
            "expected_structured_output": ex.expected_structured_output,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class DatasetPipeline:
    """Deduplicates, validates, and deterministically splits TrainingExamples."""

    def prepare(
        self,
        examples: list[TrainingExample],
        *,
        dataset_version: str = "6.0.0",
    ) -> DatasetSplit:
        seen_hashes: set[str] = set()
        unique: list[TrainingExample] = []
        for ex in examples:
            fp = _content_fingerprint(ex)
            if fp not in seen_hashes:
                seen_hashes.add(fp)
                unique.append(ex)

        # Deterministic sort by content hash for reproducible split
        unique.sort(key=_content_fingerprint)
        n = len(unique)
        n_train = max(1, int(n * 0.7)) if n >= 3 else n
        n_val = max(1, int(n * 0.15)) if n >= 3 else 0
        train = unique[:n_train]
        val = unique[n_train : n_train + n_val]
        test = unique[n_train + n_val :]

        train_fps = {_content_fingerprint(e) for e in train}
        val_fps = {_content_fingerprint(e) for e in val}
        test_fps = {_content_fingerprint(e) for e in test}
        leakage = bool((train_fps & val_fps) or (train_fps & test_fps) or (val_fps & test_fps))

        return DatasetSplit(
            dataset_version=dataset_version,
            total_input=len(examples),
            deduplicated_count=n,
            train=train,
            validation=val,
            test=test,
            leakage_detected=leakage,
            synthetic_count=sum(1 for e in unique if e.synthetic_or_real == "SYNTHETIC"),
            real_count=sum(1 for e in unique if e.synthetic_or_real == "REAL"),
        )
