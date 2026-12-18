"""Read paired holdout reports and measure one candidate's attributable changes."""
from __future__ import annotations

import json
from pathlib import Path


def candidate_evidence(exp_id: str, dev_case_ids: list[str], reports: list[Path]) -> dict:
    seen: dict[str, int] = {}
    efficiency: dict[str, tuple[int, int, int, int]] = {}
    for report in reports:
        rows = json.loads(report.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError(f"invalid paired report: {report}")
        for row in rows:
            case_id = str(row.get("case_id") or "")
            if not case_id or case_id in dev_case_ids:
                continue
            baseline, treatment = row.get("baseline") or {}, row.get("experience") or {}
            if treatment.get("experience_ids") != [exp_id]:
                continue  # Multiple injected lessons cannot be credited to one.
            before, after = baseline.get("pass"), treatment.get("pass")
            if not isinstance(before, bool) or not isinstance(after, bool):
                continue
            delta = int(after) - int(before)
            if case_id in seen and seen[case_id] != delta:
                raise ValueError(f"conflicting repeated result for {case_id}")
            seen[case_id] = delta
            efficiency[case_id] = (
                int(baseline.get("total_tokens", 0) or 0),
                int(treatment.get("total_tokens", 0) or 0),
                int(baseline.get("total_ms", 0) or 0),
                int(treatment.get("total_ms", 0) or 0),
            )
    wins = sum(v == 1 for v in seen.values())
    losses = sum(v == -1 for v in seen.values())
    baseline_tokens = sum(v[0] for v in efficiency.values())
    treatment_tokens = sum(v[1] for v in efficiency.values())
    baseline_ms = sum(v[2] for v in efficiency.values())
    treatment_ms = sum(v[3] for v in efficiency.values())
    return {
        "cases": len(seen),
        "wins": wins,
        "losses": losses,
        "ties": sum(v == 0 for v in seen.values()),
        # Accuracy dominates efficiency. Cost only breaks an accuracy tie.
        "utility": float(wins - 2 * losses),
        "baseline_tokens": baseline_tokens,
        "treatment_tokens": treatment_tokens,
        "token_delta": treatment_tokens - baseline_tokens,
        "baseline_ms": baseline_ms,
        "treatment_ms": treatment_ms,
        "latency_delta_ms": treatment_ms - baseline_ms,
        "disjoint_holdout": not bool(set(seen) & set(dev_case_ids)),
        "case_ids": sorted(seen),
        "reports": [str(path) for path in reports],
    }
