"""Build opt-in exact-question plans only from gold SQL rechecked on current DB."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from benchmark.build_gold import load_gold
from benchmark.cases import load_cases
from benchmark.experience_eval import _agent_verdict
from benchmark.sql_exec import assert_select_only
from core.learning.verified_plans import schema_digest


def build(cases, out: Path, sql_by_id: dict[str, str] | None = None) -> list[dict]:
    plans = []
    signature = schema_digest()
    for case in cases:
        if case.is_reject:
            continue
        if sql_by_id is not None and case.id not in sql_by_id:
            continue
        gold = load_gold(case.id)
        if gold is None:
            continue
        sql = assert_select_only(sql_by_id[case.id] if sql_by_id is not None else case.sql_gold)
        verdict = _agent_verdict(sql, gold)
        if not verdict["pass"]:
            raise ValueError(f"gold drift or SQL failure: {case.id}")
        plans.append({
            "id": "plan-" + hashlib.sha256((case.id + sql).encode("utf-8")).hexdigest()[:12],
            "case_id": case.id, "question": case.question, "sql": sql,
            "source": "evaluated_agent_trace" if sql_by_id is not None else "gold_sql",
            "schema_digest": signature, "verified": True,
            "gold_sha256": hashlib.sha256(json.dumps(gold, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest(),
            "validation": verdict,
        })
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(plan, ensure_ascii=False) + "\n" for plan in plans), encoding="utf-8")
    return plans


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--from-report", type=Path,
                        help="Use passing Agent SQL from a paired report; re-execute against gold")
    args = parser.parse_args()
    cases = load_cases()
    if args.only:
        selected = set(args.only)
        cases = [case for case in cases if case.id in selected]
        if {case.id for case in cases} != selected:
            parser.error("unknown case id")
    sql_by_id = None
    if args.from_report:
        sql_by_id = {}
        for row in json.loads(args.from_report.read_text(encoding="utf-8")):
            if row.get("kind") == "reject":
                continue
            valid_arms = [arm for arm in (row.get("baseline") or {}, row.get("experience") or {})
                          if arm.get("pass") is True and arm.get("sql")]
            if valid_arms:
                chosen = min(valid_arms, key=lambda arm: int(arm.get("total_tokens") or 0))
                sql_by_id[row["case_id"]] = chosen["sql"]
        if not sql_by_id:
            parser.error("report has no passing Agent SQL; regenerate with the current evaluator")
    plans = build(cases, args.out, sql_by_id=sql_by_id)
    print(f"verified plans: {len(plans)} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
