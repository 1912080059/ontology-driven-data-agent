"""Independent A/B smoke evaluation on current data; never changes app config.

Control disables configurable token optimizations, not an exact historical
checkout. Both arms retain current schema fixes, prompts and write safeguards.
Only read tools may reach the backend. Model calls incur normal usage.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib
import json
from pathlib import Path
import sys
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.llm_config import get_llm_config
from core.agent.loop import AgentLoop
from core.agent.write_policy import is_write_tool
from core.runtime.execution import ExecutionControl
from core.tools.tool_executor import execute_tool
from benchmark.sql_exec import execute_readonly
from benchmark.resultset import normalize_cell


def cases():
    catalog = {d["id"]: d for d in (json.loads(s) for s in (ROOT / "benchmark/cases.jsonl").read_text(encoding="utf-8").splitlines())}
    company = {"id": "company_list", "question": "查询企业列表", "kind": "列表",
               "sql_gold": "SELECT id,name FROM company WHERE id NOT LIKE 'syn\\_%'"}
    order_sql = "SELECT so.id,so.total_amount,so.status FROM sales_order so JOIN company c ON so.company_id=c.id WHERE c.name='超聚变' AND so.id NOT LIKE 'syn\\_%'"
    first = {"id": "company_orders", "kind": "多轮首问", "question": "查询超聚变的销售订单列表", "sql_gold": order_sql}
    second = {"id": "filtered_followup", "kind": "条件追问", "question": "只看已完成的订单，并按金额降序排列", "sql_gold": order_sql + " AND so.status='已完成' ORDER BY so.total_amount DESC"}
    return [[company], [catalog["role_ambiguous_009"]], [catalog["aggregation_011"]],
            [catalog["role_ambiguous_024"]], [first, second]]


def gold(case):
    result = execute_readonly(case["sql_gold"])
    return {"columns": result["columns"], "rows": [[normalize_cell(c) for c in row] for row in result["rows"]]}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def cell_key(value):
    if isinstance(value, (float, int)):
        return str(round(float(value), 4))
    return str(value)


def coverage(expected, observed):
    # Conservative evidence coverage, not a claim that the final answer is
    # correct: separate joins/role labels still need review in the saved trace.
    wanted = {tuple(cell_key(v) for v in row) for row in expected["rows"]}
    actual = [set(cell_key(v) for v in row.values()) for result in observed
              for row in result.get("rows", []) if isinstance(row, dict)]
    matched = sum(any(set(row) <= values for values in actual) for row in wanted)
    return {"expected_distinct_rows": len(wanted), "matched_rows": matched,
            "all_rows_observed": matched == len(wanted), "answer_review": "pending"}


def run(output: Path):
    base = get_llm_config()
    # Isolate learning and answer/plan caches equally, so later arms cannot win
    # by replaying the earlier arm. Provider prefix cache remains observable.
    base.setdefault("experience", {})["enabled"] = False
    base.setdefault("cache", {}).setdefault("semantic", {})["enabled"] = False
    base.setdefault("plan_cache", {})["enabled"] = False
    base.setdefault("verified_plans", {})["enabled"] = False
    groups = cases()
    expected = {c["id"]: gold(c) for group in groups for c in group}
    report = {"started_at": datetime.now(timezone.utc).isoformat(), "model": base["model"],
              "method": "current-data configurable-optimization ablation; single independent sample per arm; shared current prompts/schema/safety; caches and learning disabled equally",
              "gold": expected, "data_hash_before": digest(expected), "runs": []}
    output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    save()
    for group_index, group in enumerate(groups):
        # Alternate arm order to reduce systematic provider-cache/time bias.
        for mode in (("control", "optimized") if group_index % 2 == 0 else ("optimized", "control")):
            cfg = deepcopy(base)
            if mode == "control":
                cfg["memory"].update(compress_threshold=30, keep_recent_turns=10, summary_mode="llm")
                cfg["context_compaction"].update(trigger_tokens=32768, tool_result_preview_rows=20)
                cfg["query_presentation"] = {"enabled": False}
                cfg["read_optimization"] = {"resume_enabled": False, "budget_reflection": False}
            with ExitStack() as stack:
                for module in ("config.llm_config", "core.agent.config", "core.agent.loop", "core.agent.messages", "core.agent.turn_runner", "core.observability.trace"):
                    stack.enter_context(patch.object(importlib.import_module(module), "get_llm_config", lambda: deepcopy(cfg)))
                stack.enter_context(patch("core.learning.monitor.record_request", lambda *a, **kw: None))
                observations = []

                def observe(name, params, **kwargs):
                    if is_write_tool(name, params):
                        raise RuntimeError("Evaluation only allows reads")
                    result = execute_tool(name, params, **kwargs)
                    if name == "query_data":
                        data = result.get("data", {})
                        rows = data.get("data", []) if isinstance(data, dict) else []
                        observations.append({"params": {k: v for k, v in params.items() if k != "valid_paths"},
                                             "success": result.get("success"), "sql": data.get("sql") if isinstance(data, dict) else None,
                                             "rows": deepcopy(rows) if isinstance(rows, list) else [], "error": result.get("error")})
                    return result

                stack.enter_context(patch("core.agent.tool_calls.execute_tool", observe))
                agent = AgentLoop()
                for case in group:
                    observations.clear()
                    events = []
                    request_id = "general_ab_" + uuid.uuid4().hex[:12]
                    print(json.dumps({"event": "start", "mode": mode, "case": case["id"], "question": case["question"]}, ensure_ascii=False), flush=True)
                    answer = ""
                    error = None
                    try:
                        answer = agent.run(case["question"], event_callback=events.append,
                                           request_id=request_id, session_id="generalization-" + mode + str(group_index),
                                           execution_control=ExecutionControl(request_id=request_id, timeout_seconds=120, max_tool_calls=24))
                    except Exception as exc:
                        error = str(exc)
                    summary = next((e for e in reversed(events) if e["type"] == "request_summary"), {})
                    row = {"case_id": case["id"], "question": case["question"], "mode": mode,
                           "request_id": request_id, "answer": answer, "error": error, "summary": summary,
                           "observations": deepcopy(observations), "coverage": coverage(expected[case["id"]], observations),
                           "decisions": [e["decisions"] for e in events if e["type"] == "llm_thinking"],
                           "tables": [e["table"] for e in events if e["type"] == "query_result"]}
                    report["runs"].append(row)
                    save()
                    print(json.dumps({"event": "done", "mode": mode, "case": case["id"],
                                      "status": summary.get("status"), "tokens": summary.get("total_tokens"),
                                      "ms": summary.get("total_ms"), "calls": summary.get("llm_calls"),
                                      "coverage": row["coverage"]}, ensure_ascii=False), flush=True)
    report["data_hash_after"] = digest({c["id"]: gold(c) for group in groups for c in group})
    report["data_unchanged"] = report["data_hash_before"] == report["data_hash_after"]
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "benchmark/reports/query_optimization_generalization.json")
    run(parser.parse_args().output)
