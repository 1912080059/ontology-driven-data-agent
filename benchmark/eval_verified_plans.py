"""Verify exact-question plan replay against gold through the real AgentLoop."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from benchmark.build_gold import load_gold
from benchmark.cases import load_cases
from benchmark.experience_eval import _agent_verdict
from core.agent_loop import AgentLoop


def evaluate(catalog: Path) -> list[dict]:
    plans = [json.loads(line) for line in catalog.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = {case.id: case for case in load_cases()}
    previous = {key: os.environ.get(key) for key in (
        "VERIFIED_PLANS_ENABLED", "VERIFIED_PLANS_FILE", "SEMANTIC_CACHE_ENABLED",
        "PLAN_CACHE_ENABLED", "EXPERIENCE_CANDIDATE_TRIAL_ENABLED")}
    os.environ.update({"VERIFIED_PLANS_ENABLED": "true", "VERIFIED_PLANS_FILE": str(catalog.resolve()),
                       "SEMANTIC_CACHE_ENABLED": "false", "PLAN_CACHE_ENABLED": "false",
                       "EXPERIENCE_CANDIDATE_TRIAL_ENABLED": "false"})
    rows = []
    try:
        for plan in plans:
            case = cases[plan["case_id"]]
            events = []
            loop = AgentLoop()
            answer = loop.run(case.question, session_id="eval::verified-plan", event_callback=events.append)
            summary = next((event for event in events if event.get("type") == "request_summary"), {})
            verdict = _agent_verdict(loop._last_sql, load_gold(case.id))
            rows.append({"case_id": case.id, "pass": verdict["pass"],
                         "reason": verdict.get("reason"), "status": summary.get("status"),
                         "cache_kind": summary.get("cache_kind"), "llm_calls": summary.get("llm_calls"),
                         "tool_calls": summary.get("tool_calls"), "tokens": summary.get("total_tokens"),
                         "total_ms": summary.get("total_ms"), "answer": answer})
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = evaluate(args.catalog)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    hits = [row for row in rows if row["cache_kind"] == "verified_plan"]
    print(f"verified plan hits={len(hits)}/{len(rows)}, correct_hits={sum(r['pass'] and r['llm_calls']==0 for r in hits)}, safe_fallbacks={len(rows)-len(hits)} -> {args.out}")
    return 0 if all(r["pass"] and r["llm_calls"] == 0 and r["tool_calls"] == 1 for r in hits) else 1


if __name__ == "__main__":
    raise SystemExit(main())
