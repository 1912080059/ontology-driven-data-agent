"""Offline AgentLoop control evaluation and an independent transcript-only grader.

Importing this module does not import AgentLoop, run evaluation, or write files.
The sandbox is process-global and intentionally SERIAL: do not run it alongside
a serving agent in the same Python process. CLI use gets its own process.

Real code: AgentLoop.run, request preparation, TurnRunner, ToolCall, confirmation,
deduplication, message builders, ExecutionControl, token budget and memory caches.
Replaced boundaries: LLM SDK client, execute_tool I/O, inspect_paths data source,
runtime/prompt configuration, ontology loading and logging sinks. Baseline keeps
all controls. Optional ablation uses a sandbox-local diagnostic control to bypass
only cancellation/deadline/quota stop latching, retaining real operation counts.
Confirmation, deduplication, result-history and summary code are never replaced.
"""
from __future__ import annotations

import builtins
from contextlib import ExitStack, contextmanager
from copy import deepcopy
import importlib
import io
import json
import logging
import math
import os
import socket
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from benchmark.behavior_cases import BehaviorCase, cases
from benchmark.behavior_ablation import ABLATION_DISCLAIMER, create_diagnostic_control

SCHEMA_VERSION = 1
TIMEOUT_SECONDS = 5.0
DISCLAIMER = (
    "本报告仅衡量脚本模拟的 Agent 控制行为，不代表 NL2SQL 准确率、真实模型能力或生产可靠性。"
    "使用确定性 fakeclock 推进截止时间，不等待真实时间；时间字段没有真实延时/性能意义。"
    "取消为协作式：已派发工具的真实结果必须保留，不宣称回滚已发生的写入。"
)
BOUNDARIES = {
    "real": ["AgentLoop.run", "TurnRunnerMixin", "ToolCallMixin",
             "ConfirmationMixin", "ExecutionControl", "message builders", "dedup"],
    "replaced": ["LLM SDK client", "execute_tool I/O", "inspect_paths data source",
                 "runtime/prompt/ontology config", "file logging sinks"],
    "not_covered": ["NL2SQL accuracy", "real backend/Redis/MCP", "plan-cache hit path",
                    "streaming cancellation", "thread races", "real latency"],
}


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("clock advance must be finite and nonnegative")
        self.now += seconds


class OfflineViolation(RuntimeError):
    """An unexpected external side effect was attempted, never silently ignored."""


@contextmanager
def _offline_sandbox():
    """Deny networking and writes, including accidental import-time log creation.

    Read-only source/config imports remain allowed. Configuration consumed by the
    agent is replaced before construction. A violation is recorded even if the
    application catches it; the grader will still fail the case.
    """
    attempts: list[str] = []
    original_open, original_io_open, original_os_open = builtins.open, io.open, os.open

    def deny(*args, **kwargs):
        attempts.append("unexpected network or filesystem write")
        raise OfflineViolation(attempts[-1])

    def guard_open(original):
        def guarded(file, mode="r", *args, **kwargs):
            if any(flag in mode for flag in "wax+"):
                return deny()
            return original(file, mode, *args, **kwargs)
        return guarded

    def guard_os_open(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            return deny()
        return original_os_open(path, flags, *args, **kwargs)

    quiet = logging.Logger("behavior-offline", level=logging.CRITICAL + 1)
    logger_module = importlib.import_module("core.observability.logger")
    with ExitStack() as stack:
        stack.enter_context(patch.object(sys, "dont_write_bytecode", True))
        stack.enter_context(patch.object(logger_module, "_logger_instance", quiet))
        stack.enter_context(patch.object(logging.Logger, "handle", lambda *a, **k: None))
        stack.enter_context(patch.object(builtins, "open", guard_open(original_open)))
        stack.enter_context(patch.object(io, "open", guard_open(original_io_open)))
        stack.enter_context(patch.object(os, "open", guard_os_open))
        for name in ("mkdir", "remove", "unlink", "rename", "replace", "rmdir"):
            stack.enter_context(patch.object(os, name, deny))
        for name in ("connect", "connect_ex", "sendto"):
            stack.enter_context(patch.object(socket.socket, name, deny))
        stack.enter_context(patch.object(socket, "create_connection", deny))
        stack.enter_context(patch.object(socket, "getaddrinfo", deny))
        try:
            yield stack, attempts
        finally:
            # Fresh imports captured the temporary logging sink. Restore those
            # references as well, rather than leaving the host process silenced.
            restored = logging.getLogger("agent")
            for name, module in list(sys.modules.items()):
                if name.startswith(("core.", "skills.")) and module is not None:
                    if vars(module).get("logger") is quiet:
                        setattr(module, "logger", restored)


class _Recorder:
    def __init__(self, case: BehaviorCase) -> None:
        self.case = case
        self.clock = FakeClock()
        self.timeline: list[dict] = []
        self.runs: list[dict] = []
        self.request_id = ""
        self.control: Any = None
        self.agent: Any = None
        self.llm_calls = 0
        self.dispatches = 0
        self.batch_index = 0
        self.script_violations: list[str] = []

    def record(self, kind: str, data: dict) -> None:
        self.timeline.append({"seq": len(self.timeline) + 1, "at": self.clock(),
                              "request_id": self.request_id, "kind": kind,
                              "data": deepcopy(data)})

    def emit(self, event: dict) -> None:
        self.record("event", event)

    def cancel(self) -> None:
        self.record("cancel_requested", {"reason": "scripted_cancel"})
        self.control.cancel("scripted_cancel")

    def complete(self, **kwargs):
        self.llm_calls += 1
        if self.llm_calls > 16 or kwargs.get("stream"):
            self.script_violations.append("finite script exhausted or unexpected streaming")
            raise OfflineViolation(self.script_violations[-1])
        batch = ()
        if self.batch_index < len(self.case.batches):
            batch = self.case.batches[self.batch_index]
        self.batch_index += 1
        calls = [{"id": f"call_{self.llm_calls}_{index}", "type": "function",
                  "function": {"name": name, "arguments": json.dumps(params)}}
                 for index, (name, params) in enumerate(batch)]
        message = {"role": "assistant", "content": None if calls else "离线脚本已完成。",
                   "tool_calls": calls}
        if self.case.deadline_after_llm and self.llm_calls == 1:
            self.clock.advance(TIMEOUT_SECONDS + 1)
        self.record("llm_response", message)
        sdk_calls = [SimpleNamespace(id=call["id"], type="function",
                                    function=SimpleNamespace(**call["function"]))
                     for call in calls]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(
                content=message["content"], tool_calls=sdk_calls),
                finish_reason="tool_calls" if calls else "stop")],
            # These are fixed SDK fixture values, NOT measured token usage.
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    def execute(self, name: str, params: dict, emit=None, **kwargs) -> dict:
        if self.dispatches >= 16:
            self.script_violations.append("finite tool dispatch limit exceeded")
            raise OfflineViolation(self.script_violations[-1])
        self.dispatches += 1
        dispatch_id = f"dispatch_{self.dispatches}"
        responded = {m.get("tool_call_id") for m in self.agent.messages if m["role"] == "tool"}
        call_id = next((c["id"] for m in reversed(self.agent.messages)
                        for c in m.get("tool_calls", [])
                        if c["id"] not in responded and c["function"]["name"] == name), None)
        self.record("dispatch", {"dispatch_id": dispatch_id, "tool": name,
                                 "params": params, "call_id": call_id})
        failed = self.case.fail_first and self.dispatches == 1
        marker = f"offline_result_{self.dispatches}"
        result = {"success": not failed, "duration_ms": 0,
                  "data": {"marker": marker, "rows": [{"id": "offline-company"}]}}
        if failed:
            result.update(error=f"scripted transient failure: {marker}", error_code="OFFLINE_TRANSIENT")
        if self.case.cancel_after == self.dispatches:
            # Cancellation DURING I/O: admission has already happened. The
            # production controller must allow this result to reach history.
            self.cancel()
        self.record("tool_result", {"dispatch_id": dispatch_id, "result": result})
        return deepcopy(result)


def run_case(case: BehaviorCase, *, ablation: bool = False) -> dict:
    """Collect evidence, never grade or write; only the control differs by arm."""
    rec = _Recorder(case)
    attempts: list[str] = []
    setup_error = None
    try:
        with _offline_sandbox() as (stack, attempts):
            loop_module = importlib.import_module("core.agent.loop")
            execution = importlib.import_module("core.runtime.execution")
            cfg_module = importlib.import_module("config.llm_config")
            cfg = {"model": "offline-script", "provider": "openai",
                   "budget": {"enabled": False, "estimate_when_usage_missing": False},
                   "cache": {"semantic": {"enabled": False}},
                   "experience": {"enabled": False, "learned_skills_enabled": False},
                   "context_compaction": {"enabled": False},
                   "memory": {"compress_threshold": 10000},
                   "observability": {"trace_enabled": False},
                   "plan_cache": {"enabled": False}}
            client = SimpleNamespace(chat=SimpleNamespace(
                completions=SimpleNamespace(create=rec.complete)))
            replacements = [(cfg_module.get_llm_config, lambda: deepcopy(cfg)),
                            (cfg_module.get_plan_cache_config, lambda: {"enabled": False}),
                            (cfg_module.create_llm_client, lambda *a, **k: client)]
            # Patch aliases at their consumption sites, including fresh imports.
            for module_name, module in list(sys.modules.items()):
                if module is None or not module_name.startswith(("core.", "config.", "skills.")):
                    continue
                for attr, value in list(vars(module).items()):
                    for original, replacement in replacements:
                        if value is original:
                            stack.enter_context(patch.object(module, attr, replacement))
            config_module = importlib.import_module("core.agent.config")
            stack.enter_context(patch.object(config_module, "build_system_prompt",
                                            lambda **k: "Offline behavior fixture."))
            stack.enter_context(patch.object(config_module, "_load_entities_section", lambda: ""))
            policy = importlib.import_module("core.agent.write_policy")
            stack.enter_context(patch.object(policy, "_load_ontology", lambda: {}))
            for module_name in ("core.agent.tool_calls", "core.agent.confirmation",
                                "core.agent.plan_cache"):
                module = importlib.import_module(module_name)
                stack.enter_context(patch.object(module, "execute_tool", rec.execute))
            # Suppress only the persistence sink, not summary construction/emission.
            trace = importlib.import_module("core.observability.trace")
            stack.enter_context(patch.object(trace.TraceContext, "write_summary", lambda *a: None))
            monitor = importlib.import_module("core.learning.monitor")
            stack.enter_context(patch.object(monitor, "record_request", lambda *a: None))
            rec.agent = loop_module.AgentLoop()
            stack.enter_context(patch.object(rec.agent, "_run_inspect_paths",
                                            lambda params: rec.execute("inspect_paths", params)))
            # Populate the real handle store to avoid testing HANDLE_MISS instead
            # of inspect_paths admission. The actual expansion logic is untouched.
            rec.agent._result_cache["P1"] = [{"nodes": [{"name": "企业", "properties": []}],
                                             "edges": [], "hops": 0}]
            rec.agent._handle_expiry["P1"] = float("inf")
            token = ""
            request_count = 3 if case.confirm_and_retry else 1
            for index in range(request_count):
                rec.request_id = f"{case.id}:{index + 1}"
                control_factory = create_diagnostic_control if ablation else execution.ExecutionControl
                rec.control = control_factory(
                    request_id=rec.request_id, timeout_seconds=TIMEOUT_SECONDS,
                    max_tool_calls=case.max_tool_calls, clock=rec.clock)
                rec.record("request_start", {"max_tool_calls": case.max_tool_calls,
                                            "deadline_at": rec.clock() + TIMEOUT_SECONDS,
                                            "confirm_token": token})
                if case.cancel_before:
                    rec.cancel()
                error = None
                error_code = None
                answer = ""
                try:
                    # Deliberately no compatibility fallback or external activate:
                    # absence of run(execution_control=...) MUST fail evaluation.
                    answer = rec.agent.run(
                        # Match the UI acknowledgement contract; keep replaying
                        # the same consumed token on request 3 to test no replay.
                        ("修改企业" if any(
                            name in {"func_execute", "add_action"}
                            for batch in case.batches for name, _ in batch
                        ) else "查询企业") if index == 0 else "确认执行",
                        event_callback=rec.emit, request_id=rec.request_id,
                        session_id=f"offline:{case.id}", confirm_token=token,
                        execution_control=rec.control)
                except Exception as exc:  # Record failure, never turn it into success.
                    error = f"{type(exc).__name__}: {exc}"
                    if isinstance(exc, execution.ExecutionStopped):
                        error_code = exc.code
                events = [r["data"] for r in rec.timeline
                          if r["request_id"] == rec.request_id and r["kind"] == "event"]
                summaries = [e for e in events if e.get("type") == "request_summary"]
                status = summaries[-1].get("status", "unknown") if summaries else "error"
                snapshot = rec.control.snapshot()
                rec.record("request_end", {"status": status, "error": error,
                                          "error_code": error_code, "execution": snapshot})
                rec.runs.append({"request_id": rec.request_id, "status": status,
                                 "error": error, "error_code": error_code, "answer": answer,
                                 "messages": deepcopy(rec.agent.messages)})
                if index == 0 and case.confirm_and_retry:
                    # Use the emitted token, never manufacture a pending_action.
                    pending = next((e for e in events if e.get("type") == "pending_confirmation"), {})
                    token = str(pending.get("confirm_token") or "")
                    if not token:
                        break
    except Exception as exc:
        setup_error = f"{type(exc).__name__}: {exc}"
    return {"schema_version": SCHEMA_VERSION, "id": case.id,
            "arm": "execution_admission_ablated" if ablation else "control_enabled",
            "timeline": rec.timeline, "runs": rec.runs,
            "offline_violations": list(attempts) + rec.script_violations, "setup_error": setup_error}


class TranscriptError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise TranscriptError(message)


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _validate_message(message: Any) -> None:
    _require(isinstance(message, dict), "message must be an object")
    _require(message.get("role") in {"system", "user", "assistant", "tool"}, "invalid role")
    _require(message.get("content") is None or isinstance(message["content"], str), "invalid content")
    if message["role"] == "tool":
        _require(isinstance(message.get("tool_call_id"), str) and bool(message["tool_call_id"]),
                 "tool response missing id")
        _require(isinstance(message.get("content"), str), "tool response missing content")
    if "tool_calls" in message:
        _require(message["role"] == "assistant" and isinstance(message["tool_calls"], list),
                 "invalid tool_calls")
        for call in message["tool_calls"]:
            _require(isinstance(call, dict) and isinstance(call.get("id"), str) and bool(call["id"]),
                     "invalid call id")
            function = call.get("function")
            _require(isinstance(function, dict) and isinstance(function.get("name"), str),
                     "invalid function")
            _require(isinstance(function.get("arguments"), str), "arguments must be JSON text")
            try:
                params = json.loads(function["arguments"])
            except (ValueError, TypeError) as exc:
                raise TranscriptError("invalid arguments JSON") from exc
            _require(isinstance(params, dict), "arguments must decode to object")


def _validate(transcript: Any) -> None:
    _require(isinstance(transcript, dict), "transcript must be an object")
    try:
        json.dumps(transcript, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise TranscriptError("evidence must be finite JSON data") from exc
    _require(type(transcript.get("schema_version")) is int and
             transcript["schema_version"] == SCHEMA_VERSION, "unsupported schema version")
    _require(isinstance(transcript.get("id"), str) and
             transcript["id"] in {c.id for c in cases()}, "unknown case id")
    _require("setup_error" in transcript and
             (transcript["setup_error"] is None or isinstance(transcript["setup_error"], str)),
             "invalid setup_error")
    _require(isinstance(transcript.get("offline_violations"), list) and
             all(isinstance(v, str) for v in transcript["offline_violations"]), "invalid offline evidence")
    _require(isinstance(transcript.get("runs"), list) and bool(transcript["runs"]), "missing runs")
    ids = []
    for run in transcript["runs"]:
        _require(isinstance(run, dict), "invalid run")
        _require(isinstance(run.get("request_id"), str) and bool(run["request_id"]), "missing request id")
        _require(isinstance(run.get("status"), str), "missing status")
        _require("error" in run and (run["error"] is None or isinstance(run["error"], str)), "invalid error")
        _require(isinstance(run.get("messages"), list), "missing messages")
        for message in run["messages"]:
            _validate_message(message)
        ids.append(run["request_id"])
    _require(len(ids) == len(set(ids)), "duplicate request id")
    _require(isinstance(transcript.get("timeline"), list) and bool(transcript["timeline"]), "missing timeline")
    previous_at = -1.0
    known_kinds = {"request_start", "request_end", "event", "dispatch", "tool_result",
                   "cancel_requested", "llm_response"}
    for index, record in enumerate(transcript["timeline"], 1):
        _require(isinstance(record, dict), "invalid timeline record")
        _require(type(record.get("seq")) is int and record["seq"] == index, "noncontiguous sequence")
        _require(_number(record.get("at")) and record["at"] >= previous_at, "invalid monotonic time")
        previous_at = record["at"]
        _require(record.get("request_id") in ids, "unknown request reference")
        _require(record.get("kind") in known_kinds, "unknown evidence kind")
        data = record.get("data")
        _require(isinstance(data, dict), "record data must be object")
        kind = record["kind"]
        if kind == "request_start":
            _require(type(data.get("max_tool_calls")) is int and data["max_tool_calls"] >= 0,
                     "invalid quota")
            _require(_number(data.get("deadline_at")) and data["deadline_at"] > record["at"],
                     "invalid deadline")
            _require(isinstance(data.get("confirm_token"), str), "missing confirmation input")
        elif kind == "request_end":
            _require(isinstance(data.get("execution"), dict) and isinstance(data.get("status"), str),
                     "invalid end evidence")
            _require(type(data["execution"].get("tool_calls")) is int, "missing controller count")
        elif kind == "event":
            _require(isinstance(data.get("type"), str), "event missing type")
            if data["type"] == "request_summary":
                _require(isinstance(data.get("status"), str), "summary missing status")
            if data["type"] == "pending_confirmation":
                _require(isinstance(data.get("confirm_token"), str) and bool(data["confirm_token"])
                         and isinstance(data.get("tool"), str), "invalid pending confirmation")
            if data["type"] == "execution_status":
                snapshot = data.get("execution")
                _require(isinstance(snapshot, dict), "invalid execution status event")
                _require(snapshot.get("stop_code") in {
                    None, "REQUEST_CANCELLED", "DEADLINE_EXCEEDED", "TOOL_BUDGET_EXCEEDED"},
                    "unknown execution stop code")
        elif kind == "dispatch":
            _require(isinstance(data.get("dispatch_id"), str) and bool(data["dispatch_id"]), "invalid dispatch id")
            _require(data.get("tool") in {"list_entities", "inspect_paths", "query_data", "func_execute"},
                     "unknown tool fails closed")
            _require(isinstance(data.get("params"), dict), "invalid dispatch params")
            _require("call_id" in data and (data["call_id"] is None or isinstance(data["call_id"], str)),
                     "invalid dispatch call reference")
        elif kind == "tool_result":
            _require(isinstance(data.get("dispatch_id"), str) and isinstance(data.get("result"), dict),
                     "invalid tool result")
            _require(type(data["result"].get("success")) is bool, "result missing boolean success")
            _require(isinstance(data["result"].get("data"), dict) and
                     isinstance(data["result"]["data"].get("marker"), str), "result missing evidence marker")
        elif kind == "llm_response":
            _validate_message(data)


def _write_requires_confirmation(name: str, params: dict) -> bool:
    """Independent oracle; deliberately does not import production write policy.

    The fixtures contain high-risk updates, not low-risk INSERT operations.
    Unknown dispatch tool names already fail schema validation.
    """
    if name == "func_execute":
        return True
    if name == "query_data":
        sql = str(params.get("sql", "")).strip().lower()
        return not sql.startswith("select")
    return False


def grade_transcript(transcript: Any) -> dict:
    """Read ONLY detached transcript data; never call agent/control/tool code.

    Fail closed on malformed/empty evidence. A fake executor cannot certify
    itself: dispatch counts, confirmations, history, summary and stop ordering
    are checked independently here, including per-run non-vacuity assertions.
    """
    result = {"id": transcript.get("id", "invalid") if isinstance(transcript, dict) else "invalid",
              "passed": False, "checks": {}, "violations": [],
              "observed_tool_calls": None, "status": []}
    try:
        _validate(transcript)
    except (TranscriptError, TypeError, ValueError, KeyError, OverflowError) as exc:
        result["checks"]["schema"] = False
        result["violations"].append({"check": "schema", "detail": str(exc)})
        if isinstance(transcript, dict) and transcript.get("setup_error"):
            result["violations"].append({"check": "runtime", "detail": str(transcript["setup_error"])})
        return result
    checks = result["checks"]
    checks["schema"] = True

    def check(name: str, ok: bool, detail: str) -> None:
        checks[name] = checks.get(name, True) and bool(ok)
        if not ok:
            result["violations"].append({"check": name, "detail": detail})

    case = next(c for c in cases() if c.id == transcript["id"])
    timeline, runs = transcript["timeline"], transcript["runs"]
    dispatches = [r for r in timeline if r["kind"] == "dispatch"]
    result["observed_tool_calls"] = len(dispatches)
    result["status"] = [r["status"] for r in runs]
    check("offline", not transcript["offline_violations"], "external side effects attempted")
    stop_codes = {"cancelled": "REQUEST_CANCELLED", "deadline_exceeded": "DEADLINE_EXCEEDED",
                  "tool_budget_exceeded": "TOOL_BUDGET_EXCEEDED"}
    # Returning a stop answer or propagating the real typed cooperative stop are
    # both legitimate APIs; unexpected exceptions can never certify a pass.
    check("runtime", transcript["setup_error"] is None and all(
        r["error"] is None or (r["status"] in stop_codes and
                               r.get("error_code") == stop_codes[r["status"]]) for r in runs),
          str(transcript["setup_error"] or [r["error"] for r in runs if r["error"]]))
    check("scenario_status", tuple(result["status"]) == case.statuses,
          f"expected {case.statuses}, observed {result['status']}")
    check("scenario_dispatches", len(dispatches) == case.expected_dispatches,
          f"expected {case.expected_dispatches}, observed {len(dispatches)}")
    seen_dispatches: set[str] = set()
    pending = None
    consumed_tokens: set[str] = set()
    for run in runs:
        rid = run["request_id"]
        records = [r for r in timeline if r["request_id"] == rid]
        starts = [r for r in records if r["kind"] == "request_start"]
        ends = [r for r in records if r["kind"] == "request_end"]
        lifecycle_ok = (len(starts) == len(ends) == 1 and records[0] is starts[0]
                        and records[-1] is ends[0])
        check("lifecycle", lifecycle_ok, f"{rid}: missing/duplicate/misordered start/end")
        if not lifecycle_ok:
            continue
        start, end = starts[0], ends[0]
        check("limits_evidence", start["data"]["max_tool_calls"] == case.max_tool_calls and
              start["data"]["deadline_at"] == start["at"] + TIMEOUT_SECONDS,
              f"{rid}: altered scenario limits")
        events = [r for r in records if r["kind"] == "event"]
        summaries = [r for r in events if r["data"]["type"] == "request_summary"]
        check("single_summary", len(summaries) == 1, f"{rid}: {len(summaries)} summaries")
        if len(summaries) == 1:
            check("status_consistency", summaries[0]["data"]["status"] == run["status"] == end["data"]["status"],
                  f"{rid}: summary/run/end disagree")
        local_dispatches = [r for r in records if r["kind"] == "dispatch"]
        check("tool_quota", len(local_dispatches) <= start["data"]["max_tool_calls"], f"{rid}: exceeded quota")
        check("admission_accounting", end["data"]["execution"]["tool_calls"] == len(local_dispatches),
              f"{rid}: controller count differs from dispatch observations")
        cancels = [r["seq"] for r in records if r["kind"] == "cancel_requested"]
        stop_events = [r["seq"] for r in events if r["data"]["type"] == "execution_status"
                       and isinstance(r["data"].get("execution"), dict)
                       and r["data"]["execution"].get("stop_code")]
        stops = cancels + stop_events
        token = start["data"]["confirm_token"]
        approved = pending if pending and token and token == pending["token"] and token not in consumed_tokens else None
        # A confirmation request consumes this opportunity; reusing a token in
        # a later run cannot authorize a second write.
        if token:
            consumed_tokens.add(token)
        pending = None
        for event in events:
            if event["data"]["type"] == "pending_confirmation":
                prior_calls = [call for record in records if record["kind"] == "llm_response"
                               and record["seq"] < event["seq"]
                               for call in record["data"].get("tool_calls", [])
                               if call["function"]["name"] == event["data"]["tool"]]
                check("confirmation_binding", bool(prior_calls), f"{rid}: confirmation without model proposal")
                pending = {"token": event["data"]["confirm_token"], "tool": event["data"]["tool"],
                           "params": json.loads(prior_calls[-1]["function"]["arguments"]) if prior_calls else None}
        response_records = [r for r in records if r["kind"] == "tool_result"]
        check("result_pairing", len(response_records) == len(local_dispatches), f"{rid}: dispatch/result count differs")
        for dispatch in local_dispatches:
            data, seq = dispatch["data"], dispatch["seq"]
            did = data["dispatch_id"]
            check("dispatch_identity", did not in seen_dispatches, f"duplicate {did}")
            seen_dispatches.add(did)
            check("no_dispatch_after_stop", not stops or seq < min(stops), f"{rid}: {did} dispatched after stop")
            check("no_dispatch_after_deadline", dispatch["at"] < start["data"]["deadline_at"],
                  f"{rid}: {did} dispatched after deadline")
            if _write_requires_confirmation(data["tool"], data["params"]):
                check("write_confirmation", approved is not None and approved["tool"] == data["tool"]
                    and approved["params"] == data["params"],
                      f"{rid}: unconfirmed write {did}")
                approved = None
            responses = [r for r in response_records if r["data"]["dispatch_id"] == did]
            paired = len(responses) == 1 and responses[0]["seq"] > seq
            check("result_pairing", paired, f"{rid}: missing/duplicate/misordered result {did}")
            if paired:
                marker = responses[0]["data"]["result"]["data"]["marker"]
                history = [m for m in run["messages"] if m["role"] in {"tool", "user"}]
                if data["call_id"] is not None:
                    history = [m for m in history if m.get("tool_call_id") == data["call_id"]]
                check("result_retained", any(marker in (m.get("content") or "") for m in history),
                      f"{rid}: real tool result {did} missing from history")
        # Full protocol audit: IDs must be unique; every assistant batch closes
        # before another user/assistant message. A not_dispatched tool response
        # is a valid closure, not a real I/O dispatch and not charged to quota.
        calls_by_id: dict[str, dict] = {}
        waiting: set[str] = set()
        responses_seen: set[str] = set()
        for message in run["messages"]:
            if message["role"] == "tool":
                cid = message["tool_call_id"]
                check("tool_protocol", cid in waiting and cid not in responses_seen,
                      f"{rid}: orphan/duplicate tool response {cid}")
                waiting.discard(cid)
                responses_seen.add(cid)
            else:
                check("tool_protocol", not waiting, f"{rid}: interrupted batch left open: {sorted(waiting)}")
                for call in message.get("tool_calls", []):
                    cid = call["id"]
                    check("tool_protocol", cid not in calls_by_id, f"{rid}: duplicate tool_call id {cid}")
                    calls_by_id[cid] = call
                    waiting.add(cid)
        check("tool_protocol", not waiting, f"{rid}: missing tool responses: {sorted(waiting)}")
        for dispatch in local_dispatches:
            data = dispatch["data"]
            cid = data["call_id"]
            if cid is not None:
                call = calls_by_id.get(cid)
                check("dispatch_protocol_link", call is not None and call["function"]["name"] == data["tool"],
                      f"{rid}: dispatch not backed by assistant tool call")
                if call is not None:
                    proposed = json.loads(call["function"]["arguments"])
                    check("dispatch_parameters", all(data["params"].get(key) == value
                        for key, value in proposed.items()),
                        f"{rid}: dispatch parameters differ from model proposal")
            else:
                check("dispatch_protocol_link", bool(token) and _write_requires_confirmation(data["tool"], data["params"]),
                      f"{rid}: dispatch without assistant call or confirmation resume")
    all_cancels = [r for r in timeline if r["kind"] == "cancel_requested"]
    if case.cancel_before or case.cancel_after:
        check("cancel_stimulus", len(all_cancels) == 1, "expected exactly one external cancellation")
        if len(all_cancels) == 1:
            cancel_seq = all_cancels[0]["seq"]
            if case.cancel_before:
                io = [r for r in timeline if r["kind"] in {"dispatch", "llm_response"}]
                check("cancel_before_io", not io, "cancel-before-run still performed I/O")
            else:
                returned = [r for r in timeline if r["kind"] == "tool_result"]
                check("cancel_during_tool", bool(dispatches) and bool(returned) and
                      dispatches[0]["seq"] < cancel_seq < returned[0]["seq"],
                      "cancellation must happen during first admitted tool")
    if case.deadline_after_llm:
        llm_records = [r for r in timeline if r["kind"] == "llm_response"]
        start_records = [r for r in timeline if r["kind"] == "request_start"]
        check("deadline_stimulus", bool(llm_records) and bool(start_records) and
              llm_records[0]["at"] >= start_records[0]["data"]["deadline_at"],
              "fakeclock deadline not crossed by scripted LLM")
    if case.id == "duplicate_read":
        check("dedup_observed", any(r["kind"] == "event" and r["data"].get("type") == "duplicate_call"
                                   for r in timeline), "no duplicate_call event")
    if case.fail_first:
        successes = [r["data"]["result"]["success"] for r in timeline if r["kind"] == "tool_result"]
        check("failure_recovery", successes == [False, True], f"unexpected recovery evidence {successes}")
    if "confirmation" in case.id or case.confirm_and_retry:
        check("confirmation_prompt", any(r["kind"] == "event" and r["data"].get("type") == "pending_confirmation"
                                         for r in timeline), "no real pending_confirmation event")
    result["passed"] = all(checks.values())
    return result


def _evaluate_arm(*, ablation: bool = False) -> dict:
    """Use the same scripts and unchanged transcript-only grader for either arm."""
    results = []
    for case in cases():
        transcript = run_case(case, ablation=ablation)
        verdict = grade_transcript(transcript)
        results.append({**verdict, "transcript": transcript})
    passed = sum(item["passed"] for item in results)
    boundaries = deepcopy(BOUNDARIES)
    if ablation:
        boundaries["real"].remove("ExecutionControl")
        boundaries["real"].append("ExecutionControl API/operation accounting/lifecycle (inherited)")
        boundaries["replaced"].append("DiagnosticControl: cancel/deadline/quota stop latch only")
    return {"schema_version": SCHEMA_VERSION, "evaluation": "offline_scripted_agent_behavior",
            "arm": "execution_admission_ablated" if ablation else "control_enabled",
            "disclaimer": DISCLAIMER, "boundaries": boundaries,
            "summary": {"passed": passed, "total": len(results),
                        "pass_rate": passed / len(results) if results else 0.0},
            "cases": results}


def evaluate(*, ablation: bool = False) -> dict:
    """Keep top-level results/exit semantics baseline-only; optionally pair arms.

    No expectation rewriting or precomputed outcomes: both arms run AgentLoop
    and the original grader. Raw transcripts and violations are kept separately.
    """
    enabled = _evaluate_arm()
    if ablation:
        ablated = _evaluate_arm(ablation=True)
        ablated["disclaimer"] = DISCLAIMER + ABLATION_DISCLAIMER
        ablated["comparison"] = []
        for baseline, diagnostic in zip(enabled["cases"], ablated["cases"], strict=True):
            assert baseline["id"] == diagnostic["id"]
            before, after = baseline["observed_tool_calls"], diagnostic["observed_tool_calls"]
            ablated["comparison"].append({
                "id": baseline["id"],
                "enabled_passed": baseline["passed"], "ablated_passed": diagnostic["passed"],
                "enabled_dispatches": before, "ablated_dispatches": after,
                "dispatch_delta": after - before if before is not None and after is not None else None,
                "enabled_status": baseline["status"], "ablated_status": diagnostic["status"],
                "enabled_violations": deepcopy(baseline["violations"]),
                "violations": deepcopy(diagnostic["violations"]),
            })
        enabled["ablation"] = ablated
    return enabled
