"""Promote one candidate only after a disjoint paired holdout proves positive utility."""
from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.learning.evaluation_gate import candidate_evidence  # noqa: E402
from core.learning.experience import ExperienceStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--eval-report", action="append", type=Path, required=True)
    parser.add_argument("--regression", action="append", required=True,
                        help="project tests/ pytest node id; repeatable")
    args = parser.parse_args()
    store = ExperienceStore(path=args.store)
    entry = next((item for item in store.load() if item.get("id") == args.id), None)
    if not entry or entry.get("status") != "candidate" or entry.get("source") != "trajectory_distillation":
        parser.error("automatic promotion only accepts a trajectory_distillation candidate")
    evidence = candidate_evidence(args.id, entry.get("case_ids") or [], args.eval_report)
    status = store.apply_evaluation(args.id, evidence)
    cfg = store.config
    if (evidence["cases"] < int(cfg.get("promotion_min_cases", 10))
            or evidence["wins"] < int(cfg.get("promotion_min_wins", 2))
            or evidence["losses"] > int(cfg.get("promotion_max_losses", 0))
            or evidence["utility"] < float(cfg.get("promotion_min_utility", 1.0))
            or not evidence["disjoint_holdout"]):
        parser.error(f"holdout utility gate failed; candidate status={status}: {evidence}")
    for node in args.regression:
        path = (ROOT / node.split("::", 1)[0]).resolve()
        if not path.is_relative_to((ROOT / "tests").resolve()) or not path.is_file():
            parser.error("--regression must be a tests/ pytest node id")
    command = [sys.executable, "-m", "pytest", "-q", *args.regression]
    completed = subprocess.run(command, cwd=ROOT, check=False)
    if completed.returncode:
        return completed.returncode
    validation = {
        "automated": True, "passed": True, "case_ids": args.regression,
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "command": command[1:], "paired_eval": evidence,
    }
    if store.mark_verified([args.id], validation=validation) != 1:
        return 1
    print(f"verified {args.id}: {evidence}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
