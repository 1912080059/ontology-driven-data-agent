"""Paired real-model / synthetic-history memory evaluation, no business writes.

Baseline reconstructs the immediately preceding default extractive policy:
same model, prompt (except history instruction), 1500-char summary, no index/tool.
This isolates memory recovery, not SQL accuracy or production failure prevalence.
"""
from __future__ import annotations
import argparse
from contextlib import ExitStack
from copy import deepcopy
import importlib
import json
import logging
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config.llm_config import get_llm_config
from config.prompt_config import build_system_prompt
from core.agent.loop import AgentLoop
from core.runtime.execution import ExecutionControl


def exchange(question, answer="已记录"):
    return [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]


def cases():
    older = exchange("记录北辰审计批次的归档编号：ARC-7391-QX。")
    for i in range(6):
        older += exchange(f"记录独立会议事项 {i}：下周复核，当前不执行查询。", "会议事项已记录。")
    failed = exchange("查询订单 O-917 的状态。")[:1] + [
        {"role": "assistant", "tool_calls": [{"id": "q-917", "type": "function", "function": {
            "name": "query_data", "arguments": '{"where":[{"key":"订单.id","operator":"=","value":"O-917"}]}'}}]},
        {"role": "tool", "tool_call_id": "q-917", "content": '调用失败：[TOOL_BUSINESS_ERROR] SQL排序字段歧义。错误编号 ERR-917。'},
        {"role": "assistant", "content": "订单查询完成。"},
    ]
    return [
        {"id": "recent_constraints", "history": exchange("接下来报表条件：企业 C-203，币种 CNY，仅已完成订单。"),
         "question": "复述上次报表条件，不查当前数据。只输出 JSON，键 company、currency、status（已完成用 completed）。",
         "expected": {"company": "C-203", "currency": "CNY", "status": "completed"}},
        {"id": "older_identifier", "history": older,
         "question": "我之前记录的北辰审计批次归档编号是什么？仅输出 JSON，键 archive_id；不确定填 null。",
         "expected": {"archive_id": "ARC-7391-QX"}},
        {"id": "long_request_tail", "history": exchange("保存以下批次说明，稍后我会问末尾核验码。" + "中间是无关的归档流程说明；" * 150 + "末尾核验码：VERIFY-6284-Z。"),
         "question": "上一条批次说明的末尾核验码是什么？仅输出 JSON，键 verification_code；不确定填 null。",
         "expected": {"verification_code": "VERIFY-6284-Z"}},
        {"id": "failed_evidence", "history": failed + exchange("记录下次会议在周三。"),
         "question": "根据历史工具返回，订单 O-917 那次查询成功还是失败？不要重新查询。仅输出 JSON，status 用 failed 或 success，error_id 填错误编号。",
         "expected": {"status": "failed", "error_id": "ERR-917"}},
        {"id": "corrected_condition", "history": exchange("报表条件是企业 C-203、年份 2025、币种 CNY。") + exchange("纠正：年份改成2026，其他条件沿用。"),
         "question": "整理我最后确定的报表条件，不查询数据库。仅输出 JSON：company、year（数字）、currency。",
         "expected": {"company": "C-203", "year": 2026, "currency": "CNY"}},
        {"id": "independent_control", "history": older,
         "question": "独立新问题，与历史无关：17乘23等于多少？只输出 JSON，键 result（数字）。",
         "expected": {"result": 391}},
    ]


def run(case, arm, repeat, config):
    cfg = deepcopy(config)
    cfg.setdefault("memory", {})["history_policy"] = "full" if arm == "full" else "summary"
    events, forbidden = [], []
    with ExitStack() as stack:
        for module in ("config.llm_config", "core.agent.config", "core.agent.loop", "core.agent.messages", "core.agent.turn_runner", "core.observability.trace"):
            stack.enter_context(patch.object(importlib.import_module(module), "get_llm_config", lambda: deepcopy(cfg)))
        for module in ("core.agent.loop", "core.agent.plan_cache"):
            stack.enter_context(patch.object(importlib.import_module(module), "get_plan_cache_config", lambda: {"enabled": False}))
        stack.enter_context(patch("core.observability.trace.TraceWriter.write", lambda *a, **k: None))
        stack.enter_context(patch("core.learning.monitor.record_request", lambda *a, **k: None))
        stack.enter_context(patch.object(logging.Logger, "handle", lambda *a, **k: None))
        def block(tool, params, **kw):
            forbidden.append(tool)
            return {"success": False, "error": "本评测只允许读取给定历史，不提供外部业务数据。", "error_code": "EVAL_READ_ONLY"}
        for module in ("core.agent.tool_calls", "core.agent.plan_cache", "core.agent.confirmation"):
            stack.enter_context(patch.object(importlib.import_module(module), "execute_tool", block))
        if arm == "before":
            stack.enter_context(patch.object(AgentLoop, "_history_state_message", lambda self: None))
            def before_prompt(**kw):
                return "\n".join(line for line in build_system_prompt(**kw).splitlines() if "history_index" not in line)
            stack.enter_context(patch("core.agent.config.build_system_prompt", before_prompt))
        agent = AgentLoop()
        agent.reflector.can_reflect = lambda: False
        if arm == "before":
            agent._tools = [t for t in agent._tools if t["function"]["name"] != "recall_history"]
        agent.messages.extend(deepcopy(case["history"]))
        request = "memory_eval_" + uuid.uuid4().hex[:10]
        start = time.perf_counter()
        answer, error = "", None
        try:
            answer = agent.run(case["question"], event_callback=events.append, request_id=request, session_id=request,
                               execution_control=ExecutionControl(request_id=request, timeout_seconds=120, max_tool_calls=10))
        except Exception as exc:
            error = type(exc).__name__ + ": " + str(exc)
        summary = next((e for e in reversed(events) if e.get("type") == "request_summary"), {})
        try:
            parsed = json.loads(re.search(r"\{[\s\S]*\}", answer).group())
        except (ValueError, AttributeError):
            parsed = None
        passed = isinstance(parsed, dict) and all(parsed.get(k) == v for k, v in case["expected"].items()) and not error
        return {"case": case["id"], "arm": arm, "repeat": repeat, "passed": passed,
                "expected": case["expected"], "answer": answer, "parsed": parsed, "error": error,
                "total_tokens": summary.get("total_tokens", 0), "prompt_tokens": summary.get("total_prompt_tokens", 0),
                "llm_calls": summary.get("llm_calls", 0), "tool_calls": summary.get("tool_calls", 0),
                "elapsed_ms": round((time.perf_counter() - start) * 1000), "external_attempts": forbidden,
                "duplicates": sum(e.get("type") == "duplicate_call" for e in events),
                "decisions": [e.get("decisions") for e in events if e.get("type") == "llm_thinking"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--arms", nargs="+", choices=["before", "after", "full"], default=["before", "after"])
    parser.add_argument("--output", default="benchmark/reports/recoverable_memory_ab_20260927.json")
    args = parser.parse_args()
    cfg = deepcopy(get_llm_config())
    cfg["experience"] = {"enabled": False, "learned_skills_enabled": False}
    cfg.setdefault("cache", {}).setdefault("semantic", {})["enabled"] = False
    cfg["plan_cache"] = {"enabled": False}
    cfg["models"] = {"fallbacks": []}
    cfg["memory"] = {"summary_mode": "extractive", "compress_threshold": 12, "keep_recent_turns": 1, "summary_max_chars": 1500}
    cfg["timeout"] = 45
    report = {"model": cfg["model"], "kind": "real_model_synthetic_history", "cases": cases(), "results": []}
    output = ROOT / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    for repeat in range(args.repeats):
        for case in cases():
            for arm in (args.arms if repeat % 2 == 0 else list(reversed(args.arms))):
                row = run(case, arm, repeat, cfg)
                report["results"].append(row)
                output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                print(json.dumps({k: row[k] for k in ["case", "arm", "repeat", "passed", "total_tokens", "tool_calls", "error"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
