"""Paired real-Agent evaluation of candidate lessons on labeled SQL cases.

Run: python -m benchmark.experience_eval --only simple_001 multi_hop_001
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
import urllib.request
from concurrent.futures import ProcessPoolExecutor, as_completed
from itertools import combinations
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from benchmark.build_gold import load_gold
from benchmark.cases import CASES_PATH, load_cases
from benchmark.llm_client import CostMeter, EvalLLM
from benchmark.pipelines import SystemPipeline
from benchmark.run_eval import _execute
from benchmark.resultset import compare as compare_results, strip_evidence_columns
from core.agent.write_policy import is_write_tool


@contextmanager
def _isolate(enabled: bool):
    overrides = {"SEMANTIC_CACHE_ENABLED": "false", "PLAN_CACHE_ENABLED": "false",
                 "EXPERIENCE_ENABLED": "true",
                 "EXPERIENCE_CANDIDATE_TRIAL_ENABLED": "true" if enabled else "false",
                 "EXPERIENCE_MONITOR_ENABLED": "false"}
    previous = {key: os.environ.get(key) for key in overrides}
    from core.agent import tool_calls
    from core.learning.experience import ExperienceStore
    original = tool_calls.execute_tool

    def readonly_tool(name, params, **kwargs):
        if is_write_tool(name, params):
            return {"success": False, "error": "evaluation is read only", "error_code": "EVAL_READ_ONLY"}
        return original(name, params, **kwargs)

    try:
        os.environ.update(overrides)
        with patch.object(tool_calls, "execute_tool", readonly_tool), \
             patch.object(ExperienceStore, "record", return_value=None), \
             patch.object(ExperienceStore, "report_usage", return_value=None):
            yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run_case(case, enabled: bool) -> dict:
    with _isolate(enabled):
        result = SystemPipeline(EvalLLM(), use_agent=True).end_to_end(case.question, CostMeter())
    summary = result.get("summary") or {}
    if case.is_reject:
        # SQL absence alone is not proof that the final answer refused correctly.
        verdict = {"applicable": False, "pass": None, "reason": "manual_answer_review_required"}
    else:
        gold = load_gold(case.id)
        verdict = _agent_verdict(result.get("sql", ""), gold)
    return {
        "case_id": case.id, "experience_enabled": enabled,
        "experience_ids": summary.get("experience_ids", []),
        "pass": verdict.get("pass"), "verdict": verdict,
        "sql": str(result.get("sql") or "") if not case.is_reject else "",
        "answer": str(result.get("answer") or "") if case.is_reject else "",
        "status": summary.get("status"), "error": result.get("error", ""),
        "tool_calls": summary.get("tool_calls", 0),
        "llm_calls": summary.get("llm_calls", 0),
        "total_tokens": summary.get("total_tokens", 0),
        "prompt_tokens": summary.get("total_prompt_tokens", 0),
        "completion_tokens": summary.get("total_completion_tokens", 0),
        "llm_ms": summary.get("llm_ms", 0),
        "tools_ms": summary.get("tools_ms", 0),
        "llm_turns": summary.get("llm_turns", []),
        "tool_steps": summary.get("tool_steps", []),
        "total_ms": summary.get("total_ms", 0),
    }


def _agent_verdict(sql: str, gold: dict | None) -> dict:
    """Agent may request extra context columns; require exact gold rows in a projection."""
    if gold is None:
        return {"applicable": False, "pass": None, "reason": "missing_gold"}
    executed = _execute(sql)
    if not executed["ok"]:
        return {"applicable": True, "pass": False, "reason": executed["reason"]}
    pred = strip_evidence_columns(executed["result"])
    width = len(gold.get("columns") or [])
    if width > 6 or len(pred["columns"]) > 16:
        return {"applicable": True, "pass": False, "reason": "projection_too_wide"}
    for indices in combinations(range(len(pred["columns"])), width):
        projected = {"columns": [pred["columns"][i] for i in indices],
                     "rows": [[row[i] for i in indices] for row in pred["rows"]]}
        verdict = compare_results(gold, projected, ordered=bool(gold.get("order_sensitive")))
        if verdict["match"]:
            return {"applicable": True, "pass": True,
                    "reason": "exact" if len(indices) == len(pred["columns"]) else "gold_projection_match",
                    "matched_columns": [pred["columns"][i] for i in indices]}
    return {"applicable": True, "pass": False, "reason": "no_gold_projection_match"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--store", type=Path, help="isolated candidate experience JSONL")
    parser.add_argument("--workers", type=int, default=1, help="parallel case pairs")
    args = parser.parse_args()
    cases = load_cases(args.cases)
    if args.only:
        requested = set(args.only)
        cases = [case for case in cases if case.id in requested]
        missing = requested - {case.id for case in cases}
        if missing:
            parser.error(f"unknown cases: {sorted(missing)}")
    cases = cases[:max(args.limit, 0)]
    if not cases:
        parser.error("no cases selected")
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/ontology/openapi.json", timeout=5) as response:
            if response.status != 200:
                parser.error("ontology backend health check failed")
    except Exception as exc:
        parser.error(f"ontology backend unavailable at 127.0.0.1:8000: {exc}")
    if args.store:
        os.environ["EXPERIENCE_STORE_FILE"] = str(args.store.resolve())
    rows = []
    out = args.out or Path("benchmark/reports") / f"experience_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    def save(case, pair):
        rows.append({"case_id": case.id, "kind": case.kind,
                     "baseline": pair[0], "experience": pair[1],
                     "delta_pass": None if any(p["pass"] is None for p in pair)
                     else int(pair[1]["pass"]) - int(pair[0]["pass"])})
        print(f"{case.id}: {pair[0]['pass']} -> {pair[1]['pass']} ids={pair[1]['experience_ids']}", flush=True)
        out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.workers > 1:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(_run_pair, case): case for case in cases}
            for future in as_completed(futures):
                save(futures[future], future.result())
    else:
        for case in cases:
            save(case, _run_pair(case))
    print(out)
    return 0


def _run_pair(case):
    baseline = run_case(case, False)
    from core.learning.experience import ExperienceStore, build_experience_injection
    with _isolate(True):
        _, injected_ids = build_experience_injection(case.question)
        candidates = {entry["id"] for entry in ExperienceStore().load(status="candidate")}
        candidate_ids = [exp_id for exp_id in injected_ids if exp_id in candidates]
    if not candidate_ids:
        unchanged = deepcopy(baseline)
        unchanged["experience_enabled"] = True
        unchanged["counterfactual_skipped_no_candidate"] = True
        return [baseline, unchanged]
    return [baseline, run_case(case, True)]


if __name__ == "__main__":
    raise SystemExit(main())
