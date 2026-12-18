"""Review a candidate lesson, run linked pytest cases, and promote only on success."""
from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.learning.experience import ExperienceStore  # noqa: E402
from core.learning.evaluation_gate import candidate_evidence  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True, help="Candidate experience ID")
    parser.add_argument("--case", action="append", required=True, help="Related pytest node ID; repeat for multiple cases")
    parser.add_argument("--reviewed", action="store_true", help="Confirm the candidate lesson was manually reviewed")
    parser.add_argument("--store", type=Path, help="Experience JSONL path; default follows project configuration")
    parser.add_argument("--eval-report", action="append", type=Path, required=True,
                        help="Independent paired holdout report; repeat if needed")
    args = parser.parse_args()
    store = ExperienceStore(path=args.store)
    entry = next((e for e in store.load() if e.get("id") == args.id), None)
    if not entry or entry.get("status") != "candidate" or not entry.get("reflection"):
        parser.error("ID must identify a candidate with a nonempty reflection")
    if not args.reviewed:
        parser.error("--reviewed is required before promotion")
    try:
        paired_eval = candidate_evidence(args.id, entry.get("case_ids") or [], args.eval_report)
        cfg = store.config
        if (paired_eval["cases"] < int(cfg.get("promotion_min_cases", 10))
                or paired_eval["wins"] < int(cfg.get("promotion_min_wins", 2))
                or paired_eval["losses"] > int(cfg.get("promotion_max_losses", 0))):
            parser.error(f"paired holdout gate failed: {paired_eval}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    for case in args.case:
        case_file = (ROOT / case.split("::", 1)[0]).resolve()
        if not case_file.is_relative_to((ROOT / "tests").resolve()) or not case_file.is_file() or case_file.suffix != ".py":
            parser.error("--case must be a project tests/ pytest node ID")
    command = [sys.executable, "-m", "pytest", "-q", *args.case]
    completed = subprocess.run(command, cwd=ROOT, check=False)
    if completed.returncode:
        print("关联测试未通过，候选经验保持 candidate", file=sys.stderr)
        return completed.returncode
    validation = {
        "reviewed": True,
        "passed": True,
        "case_ids": args.case,
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "command": command[1:],
        "paired_eval": paired_eval,
    }
    if store.mark_verified([args.id], validation=validation) != 1:
        print("测试通过，但经验状态已变化，未晋升", file=sys.stderr)
        return 1
    print(f"verified {args.id} cases={len(args.case)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
