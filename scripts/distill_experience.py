"""Create a scoped candidate from failed Agent traces and disjoint gold corrections."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmark.cases import load_cases  # noqa: E402
from config.llm_config import create_llm_client, get_llm_config  # noqa: E402
from core.learning.distillation import Episode, distill  # noqa: E402
from core.learning.experience import ExperienceStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True, help="paired/labeled Agent report")
    parser.add_argument("--kind", required=True)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--case", action="append", default=[], help="training case id; repeatable")
    args = parser.parse_args()
    rows = json.loads(args.report.read_text(encoding="utf-8"))
    cases = {case.id: case for case in load_cases()}
    selected = set(args.case)
    episodes: list[Episode] = []
    for row in rows:
        case = cases.get(str(row.get("case_id") or ""))
        if not case or case.kind != args.kind or (selected and case.id not in selected):
            continue
        baseline = row.get("baseline") or {}
        if baseline.get("pass") is not False:
            continue
        episodes.append(Episode(
            case_id=case.id, question=case.question, task_kind=case.kind,
            entities=tuple(case.entities_gold), baseline_sql=str(baseline.get("sql") or ""),
            corrected_sql=case.sql_gold,
            tool_seq=tuple(step.get("tool") for step in baseline.get("tool_steps", []) if isinstance(step, dict)),
        ))
    if selected - {episode.case_id for episode in episodes}:
        parser.error("requested training cases must exist in the report and have failed baseline labels")
    cfg = get_llm_config()
    client = create_llm_client(cfg)
    entry = distill(client, str(cfg.get("model") or ""), episodes, ExperienceStore(path=args.store))
    if not entry:
        parser.error("candidate was rejected by storage quality gates")
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
