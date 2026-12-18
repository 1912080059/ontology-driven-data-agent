"""Live paired policy evaluation. Real reads and synthetic long-context continuations.

Only history compaction differs. No production configuration/session writes.
Synthetic fixtures test a failure mechanism, not production prevalence.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib
import json
import logging
from pathlib import Path
import sys
import time
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.llm_config import get_llm_config, create_llm_client
from core.agent.loop import AgentLoop
from core.agent.compaction import compact_tool_history, compact_reusable_history, context_input_budget
from core.agent.write_policy import is_write_tool
from core.runtime.budget import estimate_tokens_from_messages, estimate_tokens_from_text
from core.runtime.execution import ExecutionControl
from core.observability.trace import extract_usage
from core.tools.tool_executor import execute_tool
from benchmark.sql_exec import execute_readonly
from benchmark.resultset import snapshot, is_order_sensitive
from benchmark.experience_eval import _agent_verdict


def old_compact(self, last_prompt_tokens, request_id, emit):
    """Pre-change runtime policy: 12K estimate, prefix summaries, retain 2 rounds."""
    estimated = estimate_tokens_from_messages(self._messages_with_evidence()) + estimate_tokens_from_text(
        json.dumps(self._tools, ensure_ascii=False, separators=(",", ":")))
    previous = getattr(self, "_last_context_estimate", None)
    self._last_context_estimate = estimated
    if previous is not None and last_prompt_tokens > 0:
        estimated = max(estimated, last_prompt_tokens + estimated - previous)
    if estimated < 12000:
        return last_prompt_tokens
    messages = self._context_messages()
    view = compact_tool_history(messages, 2, {key for key in self._result_cache
                                             if key.startswith("P") and self._cache_get(key) is not None})
    if getattr(self, "_model_history_prefix", None) is not None:
        self._model_history_prefix = view
        self._model_history_start = len(self.messages)
    else:
        self.messages = view
    self._last_context_estimate = estimate_tokens_from_messages(self._messages_with_evidence()) + estimate_tokens_from_text(
        json.dumps(self._tools, ensure_ascii=False, separators=(",", ":")))
    if view != messages:
        emit({"type": "context_compacted", "old_count": len(messages), "new_count": len(view)})
    return last_prompt_tokens


def settings():
    cfg = deepcopy(get_llm_config())
    cfg.setdefault("experience", {})["enabled"] = False
    cfg["experience"]["learned_skills_enabled"] = False
    cfg.setdefault("cache", {}).setdefault("semantic", {})["enabled"] = False
    cfg.setdefault("plan_cache", {})["enabled"] = False
    cfg.setdefault("verified_plans", {})["enabled"] = False
    cfg["models"] = {"fallbacks": []}
    cfg["timeout"] = 45
    cfg.setdefault("observability", {})["trace_enabled"] = False
    return cfg


def live_case(case, gold, mode, trial, cfg):
    events, observations = [], []
    with ExitStack() as stack:
        for module in ("config.llm_config", "core.agent.config", "core.agent.loop",
                       "core.agent.messages", "core.agent.turn_runner", "core.observability.trace"):
            stack.enter_context(patch.object(importlib.import_module(module), "get_llm_config", lambda: deepcopy(cfg)))
        stack.enter_context(patch("core.learning.monitor.record_request", lambda *a, **kw: None))
        if mode == "old":
            stack.enter_context(patch.object(AgentLoop, "_compact_turn_history", old_compact))

        def read(name, params, **kw):
            if name not in {"list_entities", "semantic_retrieval", "query_data", "handle_data"} or is_write_tool(name, params):
                raise RuntimeError("Evaluation permits read tools only")
            result = execute_tool(name, params, **kw)
            observations.append({"tool": name, "success": result.get("success"),
                                 "params": {k: v for k, v in params.items() if k not in {"valid_paths", "list"}},
                                 "sql": (result.get("data") or {}).get("sql") if isinstance(result.get("data"), dict) else None,
                                 "error": result.get("error")})
            return result

        stack.enter_context(patch("core.agent.tool_calls.execute_tool", read))
        agent = AgentLoop()
        request_id = "context_ab_" + uuid.uuid4().hex[:12]
        started = time.perf_counter()
        error = None
        answer = ""
        try:
            answer = agent.run(case["question"], event_callback=events.append,
                               request_id=request_id, session_id=request_id,
                               execution_control=ExecutionControl(request_id=request_id, timeout_seconds=120, max_tool_calls=20))
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        elapsed = round((time.perf_counter() - started) * 1000)
        summary = next((e for e in reversed(events) if e["type"] == "request_summary"), {})
        sql = getattr(agent, "_last_sql", "")
        verdict = _agent_verdict(sql, gold) if sql else {"pass": False, "reason": "no_final_sql"}
        return {"track": "live_business", "case_id": case["id"], "trial": trial, "mode": mode,
                "question": case["question"], "answer": answer, "error": error,
                "outcome_pass": verdict.get("pass", False), "verdict": verdict,
                "status": summary.get("status"), "total_tokens": summary.get("total_tokens", 0),
                "prompt_tokens": summary.get("total_prompt_tokens", 0),
                "cache_hit_tokens": summary.get("cache_hit_tokens", 0),
                "llm_calls": summary.get("llm_calls", 0), "tool_calls": summary.get("tool_calls", 0),
                "duplicate_calls": sum(e["type"] == "duplicate_call" for e in events),
                "compactions": sum(e["type"] == "context_compacted" for e in events),
                "elapsed_ms": elapsed, "summary": summary, "observations": observations,
                "sql": sql, "decisions": [e["decisions"] for e in events if e["type"] == "llm_thinking"]}


def stress_case(mode, trial, cfg):
    # Fixed, synthetic transcript: four completed read calls, critical values at
    # the tail of the first two results. Both arms start from identical evidence.
    expected = {"supplier_code": "SUP-7391", "customer_code": "CUS-2846"}
    records = {}
    for i, key in enumerate(["supplier_code", "customer_code", "audit_c", "audit_d"]):
        padding = " ".join(hashlib.sha256(f"{i}:{j}".encode()).hexdigest()[:20] for j in range(950))
        records[key] = json.dumps({"record": key, "audit_details": padding,
                                   "verified_value": expected.get(key, "checked")}, ensure_ascii=False)
    tools = [{"type": "function", "function": {"name": "read_record", "description": "读取本任务的指定记录。",
              "parameters": {"type": "object", "properties": {"record": {"type": "string"}}, "required": ["record"]}}}]
    messages = [{"role": "system", "content": "依据工具返回回答。缺失证据时可以调用 read_record。不得编造值。只输出 JSON。"},
                {"role": "user", "content": "核对 supplier_code、customer_code、audit_c、audit_d 四条记录后，输出供应商编码和客户编码，JSON 键为 supplier_code 和 customer_code。"}]
    for i, (key, value) in enumerate(records.items()):
        messages.extend([{"role": "assistant", "content": None, "tool_calls": [{"id": f"seed_{i}", "type": "function",
                         "function": {"name": "read_record", "arguments": json.dumps({"record": key})}}]},
                         {"role": "tool", "tool_call_id": f"seed_{i}", "content": value}])
    before = estimate_tokens_from_messages(messages)
    assert before > 12000
    client = create_llm_client(cfg)
    total = prompt = cache = calls = compactions = repeats = 0
    answer, error = "", None
    usage_rows = []
    started = time.perf_counter()
    previous = None
    last_tokens = 0
    try:
        for turn in range(6):
            estimated = estimate_tokens_from_messages(messages) + estimate_tokens_from_text(json.dumps(tools, ensure_ascii=False))
            calibrated = max(estimated, last_tokens + estimated - previous) if previous is not None else estimated
            previous = estimated
            if mode == "old" and calibrated >= 12000:
                view = compact_tool_history(messages, 2)
                compactions += view != messages
                messages = view
                previous = estimate_tokens_from_messages(messages) + estimate_tokens_from_text(json.dumps(tools, ensure_ascii=False))
            limits = context_input_budget(cfg["context_compaction"], cfg["model"])
            if mode == "new" and limits is not None and calibrated >= limits[0]:
                view = compact_reusable_history(messages, 2)
                compactions += view != messages
                messages = view
                previous = estimate_tokens_from_messages(messages) + estimate_tokens_from_text(json.dumps(tools, ensure_ascii=False))
            response = client.chat.completions.create(model=cfg["model"], messages=messages, tools=tools, tool_choice="auto")
            usage = extract_usage(response)
            usage_rows.append(usage)
            total += usage["total_tokens"]
            prompt += usage["prompt_tokens"]
            cache += usage["cache_hit_tokens"]
            last_tokens = usage["prompt_tokens"]
            calls += 1
            msg = response.choices[0].message
            if not msg.tool_calls:
                answer = msg.content or ""
                break
            calls_json = [{"id": c.id, "type": "function", "function": {"name": c.function.name,
                           "arguments": c.function.arguments}} for c in msg.tool_calls]
            messages.append({"role": "assistant", "content": msg.content, "tool_calls": calls_json})
            for call in msg.tool_calls:
                params = json.loads(call.function.arguments)
                key = params.get("record")
                repeats += key in records
                content = records.get(key, "记录不存在") if call.function.name == "read_record" else "工具不可用"
                messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    parsed = None
    try:
        stripped = answer.strip()
        if stripped.startswith("```"):
            stripped = "\n".join(stripped.splitlines()[1:-1])
        parsed = json.loads(stripped)
    except ValueError:
        pass
    return {"track": "synthetic_live_continuation", "case_id": "early_evidence_tail", "trial": trial,
            "mode": mode, "outcome_pass": parsed == expected, "answer": answer, "error": error,
            "total_tokens": total, "prompt_tokens": prompt, "cache_hit_tokens": cache,
            "llm_calls": calls, "tool_calls": repeats, "duplicate_calls": repeats,
            "compactions": compactions, "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "initial_estimated_tokens": before, "seed_tool_calls": 4, "expected": expected, "usage": usage_rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--output", type=Path, default=ROOT / "benchmark/reports/context_compaction_ab.json")
    parser.add_argument("--track", choices=["all", "business", "stress"], default="all")
    args = parser.parse_args()
    logging.disable(logging.INFO)
    cfg = settings()
    if args.track != "stress":
        import requests
        from config.backend_config import build_url, get_backend_headers
        requests.get(build_url("/objectTypes"), headers=get_backend_headers(), timeout=10).raise_for_status()
    catalog = [json.loads(line) for line in (ROOT / "benchmark/cases.jsonl").read_text(encoding="utf-8").splitlines()]
    selected = [c for c in catalog if c["id"] in {"multi_hop_001", "role_ambiguous_024", "aggregation_011"}]
    golds = {}
    if args.track != "stress":
        for case in selected:
            result = execute_readonly(case["sql_gold"])
            golds[case["id"]] = {**snapshot(result["columns"], result["rows"]), "order_sensitive": is_order_sensitive(case["sql_gold"])}
    report = {"started_at": datetime.now(timezone.utc).isoformat(), "model": cfg["model"],
              "trials": args.trials, "new_policy": cfg["context_compaction"],
              "method": "Independent live calls; alternating arm order; only compaction differs. Caches/learning disabled; provider prefix cache not controlled. Business grader compares final SQL gold projection, not answer prose. Synthetic results are diagnostic only.",
              "gold": golds, "runs": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    save()
    for trial in range(1, args.trials + 1):
        jobs = (selected if args.track != "stress" else []) + ([None] if args.track != "business" else [])
        for index, case in enumerate(jobs):
            for mode in (("old", "new") if (trial + index) % 2 else ("new", "old")):
                name = case["id"] if case else "early_evidence_tail"
                print(json.dumps({"event": "start", "case": name, "trial": trial, "mode": mode}), flush=True)
                row = live_case(case, golds[name], mode, trial, cfg) if case else stress_case(mode, trial, cfg)
                report["runs"].append(row)
                save()
                print(json.dumps({"event": "done", **{k: row[k] for k in ("case_id", "trial", "mode", "outcome_pass", "total_tokens", "llm_calls", "duplicate_calls", "compactions", "elapsed_ms", "error")}}, ensure_ascii=False), flush=True)
    after = {}
    if args.track != "stress":
        for case in selected:
            result = execute_readonly(case["sql_gold"])
            after[case["id"]] = {**snapshot(result["columns"], result["rows"]), "order_sensitive": is_order_sensitive(case["sql_gold"])}
    report["gold_unchanged"] = golds == after
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    save()


if __name__ == "__main__":
    main()
