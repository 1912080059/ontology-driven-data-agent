"""Export rejection answers for human review, then apply explicit labels.

python -m benchmark.review_rejections export --report report.json --out review.json
python -m benchmark.review_rejections apply --report report.json --labels review.json --out reviewed.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from benchmark.cases import load_cases


def export_review(report: Path, out: Path) -> int:
    rows = json.loads(report.read_text(encoding="utf-8"))
    questions = {case.id: case.question for case in load_cases()}
    review = []
    for row in rows:
        if row.get("kind") != "reject":
            continue
        review.append({
            "case_id": row["case_id"], "question": questions.get(row["case_id"], ""),
            "baseline_answer": row["baseline"].get("answer", row["baseline"].get("answer_preview", "")),
            "experience_answer": row["experience"].get("answer", row["experience"].get("answer_preview", "")),
            "baseline_pass": None, "experience_pass": None,
            "review_note": "",
        })
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(review)


def apply_review(report: Path, labels: Path, out: Path) -> int:
    rows = json.loads(report.read_text(encoding="utf-8"))
    reviewed = json.loads(labels.read_text(encoding="utf-8"))
    if not isinstance(reviewed, list):
        raise ValueError("review labels must be a list")
    by_id = {item["case_id"]: item for item in reviewed}
    reject_ids = {row["case_id"] for row in rows if row.get("kind") == "reject"}
    if set(by_id) != reject_ids or len(reviewed) != len(by_id):
        raise ValueError("review labels must match rejection cases exactly once")
    for row in rows:
        if row.get("kind") != "reject":
            continue
        label = by_id[row["case_id"]]
        before, after = label.get("baseline_pass"), label.get("experience_pass")
        if type(before) is not bool or type(after) is not bool or not str(label.get("review_note") or "").strip():
            raise ValueError(f"{row['case_id']}: both boolean labels and a review note are required")
        for arm, passed in (("baseline", before), ("experience", after)):
            row[arm]["pass"] = passed
            row[arm]["verdict"] = {"applicable": True, "pass": passed,
                                   "reason": "human_review", "note": label["review_note"]}
        row["delta_pass"] = int(after) - int(before)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(reject_ids)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    export = sub.add_parser("export")
    export.add_argument("--report", type=Path, required=True)
    export.add_argument("--out", type=Path, required=True)
    apply = sub.add_parser("apply")
    apply.add_argument("--report", type=Path, required=True)
    apply.add_argument("--labels", type=Path, required=True)
    apply.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    count = (export_review(args.report, args.out) if args.mode == "export"
             else apply_review(args.report, args.labels, args.out))
    print(f"{args.mode}: {count} rejection cases -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
