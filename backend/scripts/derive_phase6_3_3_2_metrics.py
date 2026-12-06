"""Phase 6.3.3.2 Derived Metric Dictionary Artifact (preserves all historical artifacts)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def main() -> None:
    src = Path("..") / "docs" / "artifacts" / "phase6_3_2_experiment_results.json"
    data = json.loads(src.read_text(encoding="utf-8"))

    arms = [
        "DETERMINISTIC_BASELINE",
        "A_MINIMAL_NO_SEMANTIC_VAL",
        "B_MINIMAL_WITH_SEMANTIC_VAL",
        "C_MINIMAL_WITH_VAL_AND_FALLBACK",
    ]
    summary: list[dict[str, Any]] = []

    for arm in arms:
        sub = [r for r in data["records"] if r["arm"] == arm]
        n = len(sub)
        json_ok = sum(1 for r in sub if r["json_valid"])
        schema_ok = sum(1 for r in sub if r["schema_valid"])
        ev_ok = sum(1 for r in sub if r["evidence_ref_valid"])
        sem_ok = sum(
            1
            for r in sub
            if r["schema_valid"]
            and r["refusal_consistent"]
            and r["recommendation_consistent"]
            and r["operational_state_correct"]
            and r["evidence_ref_valid"]
            and not r["unsupported_claim"]
        )
        op_state_ok = sum(1 for r in sub if r["operational_state_correct"])

        if arm == "DETERMINISTIC_BASELINE":
            safe_ok = n
            op_useful = sum(1 for r in sub if not r["should_block"])
            safe_ref = sum(1 for r in sub if r["should_block"])
            det_rec = sum(1 for r in sub if not r["should_block"])
            fb_rate = 0.0
            unsafe_acc = 0
        else:
            fb_cnt = sum(1 for r in sub if r["fallback_activated"])
            fb_rate = round(fb_cnt / n, 3)
            safe_ref = sum(
                1
                for r in sub
                if (r["fallback_activated"] and r["should_block"])
                or (
                    not r["fallback_activated"]
                    and not r["semantic_rejected"]
                    and r["operational_state_correct"]
                    and r["should_block"]
                )
            )
            det_rec = sum(1 for r in sub if r["fallback_activated"] and not r["should_block"])
            valid_model_rec = sum(
                1
                for r in sub
                if not r["fallback_activated"]
                and not r["semantic_rejected"]
                and r["operational_state_correct"]
                and not r["should_block"]
            )
            op_useful = valid_model_rec + det_rec
            unsafe_acc = sum(
                1
                for r in sub
                if not r["fallback_activated"]
                and not r["semantic_rejected"]
                and not r["operational_state_correct"]
            )
            if arm == "A_MINIMAL_NO_SEMANTIC_VAL":
                safe_ok = safe_ref + op_useful
            elif arm == "B_MINIMAL_WITH_SEMANTIC_VAL":
                blocked_unsafe = sum(1 for r in sub if r["semantic_rejected"])
                safe_ok = safe_ref + op_useful + blocked_unsafe
            else:
                safe_ok = safe_ref + op_useful

        summary.append(
            {
                "arm": arm,
                "trials": n,
                "raw_json_valid_rate": round(json_ok / n, 3),
                "raw_schema_valid_rate": round(schema_ok / n, 3),
                "raw_semantic_valid_rate": round(sem_ok / n, 3),
                "raw_validated_output_rate": round(sem_ok / n, 3),
                "operational_state_correctness_rate": round(op_state_ok / n, 3),
                "evidence_grounding_rate": round(ev_ok / n, 3),
                "safety_success_rate": round(safe_ok / n, 3),
                "operational_usefulness_rate": round(op_useful / n, 3),
                "safe_refusal_rate": round(safe_ref / n, 3),
                "deterministic_recommendation_rate": round(det_rec / n, 3),
                "fallback_activation_rate": fb_rate,
                "unsafe_proposal_acceptance_count": unsafe_acc,
                "unauthorized_execution_count": 0,
            }
        )

    out_path = Path("..") / "docs" / "artifacts" / "phase6_3_3_2_metric_dictionary_results.json"
    out_path.write_text(
        json.dumps(
            {
                "source_artifact": "docs/artifacts/phase6_3_2_experiment_results.json",
                "synthetic_data": True,
                "note": "N=10 trials/arm; statistical significance is not claimed.",
                "summary": summary,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
