"""Deterministic lifecycle regressions using the real AgentLoop and its mixins.

Only SDK/tool I/O, configuration and logging sinks are replaced. Cancellation
is injected at synchronous I/O boundaries, not by sleeping or mocking guards.
These tests make no claim about interrupting blocked I/O or thread races.
"""
from __future__ import annotations

from copy import deepcopy
import importlib
import json
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.agent.loop import AgentLoop
from core.runtime.execution import (
    ExecutionControl,
    ExecutionStopped,
    activate,
    get_execution_control,
)
from core.storage.plan_cache import build_plan_entry


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class AnswerStream:
    """SDK stream double: cancel while obtaining the second chunk, before emit."""

    def __init__(self, cancel_on_second=None) -> None:
        self.cancel_on_second = cancel_on_second
        self.pulls = 0
        self.close = Mock()

    def __iter__(self):
        return self

    def __next__(self):
        texts = ("已收到", "取消时到达的片段", "不应继续读取")
        if self.pulls == len(texts):
            raise StopIteration
        self.pulls += 1
        if self.pulls == 2 and self.cancel_on_second is not None:
            self.cancel_on_second()
        return {"choices": [{"delta": {"content": texts[self.pulls - 1]}}]}


def completion(content="完成", tool_calls=()):
    return SimpleNamespace(
        choices=[SimpleNamespace(
            message=SimpleNamespace(content=content, tool_calls=list(tool_calls)),
            finish_reason="tool_calls" if tool_calls else "stop",
        )],
        usage=SimpleNamespace(prompt_tokens=17, completion_tokens=5, total_tokens=22),
    )


def tool_call(call_id, name, params):
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(params)),
    )


def unexpected_io(*args, **kwargs):
    pytest.fail("Unscripted SDK/tool I/O must not run")


@pytest.fixture
def lifecycle(monkeypatch):
    """Construct a real agent with isolated in-memory caches and SDK doubles."""
    cfg = {
        "model": "lifecycle-primary",
        "provider": "openai",
        "models": {"fallbacks": [{"model": "lifecycle-fallback"}]},
        "budget": {"enabled": True, "estimate_when_usage_missing": False},
        "cache": {"semantic": {"enabled": False, "embedding_model": "fixture-embedding"}},
        "plan_cache": {"enabled": False, "answer_llm": False},
        "experience": {"enabled": False, "learned_skills_enabled": False},
        "context_compaction": {"enabled": False},
        "memory": {"history_policy": "summary", "compress_threshold": 10000},
        "observability": {"trace_enabled": False},
    }
    complete = Mock(side_effect=unexpected_io)
    execute = Mock(side_effect=unexpected_io)
    embedding = Mock(return_value={"data": [{"embedding": [1.0, 0.0]}]})
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=complete)),
        embeddings=SimpleNamespace(create=embedding),
    )
    client_factory = Mock(return_value=client)
    # Patch explicit consumption sites; leave runtime config application/refresh
    # intact and use the same config for lazily imported experience settings.
    for name in (
        "config.llm_config", "core.agent.config", "core.agent.loop",
        "core.agent.messages", "core.agent.turn_runner", "core.observability.trace",
    ):
        monkeypatch.setattr(importlib.import_module(name), "get_llm_config", lambda: deepcopy(cfg))
    for name in ("core.agent.config", "core.agent.llm_io", "core.agent.cache"):
        monkeypatch.setattr(importlib.import_module(name), "create_llm_client", client_factory)
    for name in ("core.agent.loop", "core.agent.plan_cache"):
        monkeypatch.setattr(
            importlib.import_module(name), "get_plan_cache_config",
            lambda: deepcopy(cfg["plan_cache"]),
        )
    monkeypatch.setattr("core.agent.config.build_system_prompt", lambda **kwargs: "Lifecycle fixture")
    monkeypatch.setattr("core.agent.config._load_entities_section", lambda: "")
    for name in ("core.agent.tool_calls", "core.agent.confirmation", "core.agent.plan_cache"):
        monkeypatch.setattr(importlib.import_module(name), "execute_tool", execute)
    # Suppress persistence only; keep real trace counters, summaries and events.
    monkeypatch.setattr(logging.Logger, "handle", lambda *args, **kwargs: None)
    monkeypatch.setattr("core.observability.trace.TraceWriter.write", lambda *args: None)

    def make(*, plan_enabled=False, max_tool_calls=4):
        cfg["plan_cache"]["enabled"] = plan_enabled
        clock = FakeClock()
        control = ExecutionControl(
            request_id="lifecycle-1", timeout_seconds=5,
            max_tool_calls=max_tool_calls, clock=clock,
        )
        return SimpleNamespace(
            agent=AgentLoop(), control=control, clock=clock, events=[],
            complete=complete, execute=execute, embedding=embedding,
            client_factory=client_factory,
        )

    return make


def run(world, question="查询企业信息"):
    return world.agent.run(
        question, event_callback=world.events.append,
        request_id=world.control.request_id, session_id="lifecycle-session",
        execution_control=world.control,
    )


def summary_for(world, status):
    summaries = [event for event in world.events if event["type"] == "request_summary"]
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary["status"] == summary["execution"]["status"] == status
    assert world.control.snapshot()["in_flight"] is None
    return summary


def assert_no_answer(world):
    assert not any(event["type"] in {"answer_chunk", "answer_cached"} for event in world.events)
    assert not any(
        message["role"] == "assistant" and message.get("content")
        for message in world.agent.messages
    )


def seed_plan(world):
    entry = build_plan_entry(
        question="查询甲公司的信息", embedding=[1.0, 0.0], valid_paths=[],
        sql="SELECT name FROM enterprise WHERE name = '甲公司'",
        slot_values=["甲公司"], schema_signature=world.agent._ontology_signature(),
    )
    assert entry is not None
    world.agent.plan_cache.set("lifecycle-session", entry)


def test_stream_created_during_cancel_is_closed_without_consumption(lifecycle):
    world = lifecycle()
    stream = AnswerStream()

    def create(**kwargs):
        assert kwargs["stream"] is True
        assert world.control.snapshot()["in_flight"]["kind"] == "llm"
        world.control.cancel("cancel-during-stream-creation")
        return stream

    world.complete.side_effect = create
    with activate(world.control), pytest.raises(ExecutionStopped) as caught:
        world.agent._call_llm_stream(world.events.append)

    assert caught.value.code == "REQUEST_CANCELLED"
    stream.close.assert_called_once_with()
    assert stream.pulls == 0
    assert world.events == []
    assert world.control.snapshot()["in_flight"] is None
    assert world.control.snapshot()["tool_calls"] == 0
    world.complete.assert_called_once()


def test_stream_iteration_cancel_stops_chunks_and_is_not_success(lifecycle):
    world = lifecycle()
    stream = AnswerStream(cancel_on_second=world.control.cancel)
    world.complete.side_effect = [completion(content=""), stream]

    with pytest.raises(ExecutionStopped) as caught:
        run(world)

    assert caught.value.code == "REQUEST_CANCELLED"
    assert caught.value.detail["phase"] == "answer_stream_chunk"
    chunks = [event["text"] for event in world.events if event["type"] == "answer_chunk"]
    assert chunks == ["已收到"]
    assert stream.pulls == 2  # No third __next__, nor emission of the cancelled chunk.
    stream.close.assert_called_once_with()
    assert world.complete.call_count == 2
    assert world.complete.call_args_list[-1].kwargs["stream"] is True
    assert world.agent.last_run_status == "cancelled"
    assert not any(message["role"] == "assistant" for message in world.agent.messages)
    assert not any(event["type"] == "answer_cached" for event in world.events)
    summary_for(world, "cancelled")
    world.execute.assert_not_called()


def test_llm_failure_with_simultaneous_cancel_never_falls_back(lifecycle):
    world = lifecycle()
    assert len(world.agent._model_chain) == 2  # Fallback is available, not disabled.

    def fail_and_cancel(**kwargs):
        world.control.cancel("cancel-with-llm-failure")
        raise TimeoutError("scripted SDK timeout")

    world.complete.side_effect = fail_and_cancel
    with pytest.raises(ExecutionStopped) as caught:
        run(world)

    assert caught.value.code == "REQUEST_CANCELLED"
    assert caught.value.detail["phase"] == "llm_attempt_failed"
    world.complete.assert_called_once()
    assert world.complete.call_args.kwargs["model"] == "lifecycle-primary"
    world.client_factory.assert_called_once()  # Only initial client construction.
    assert world.agent.model == "lifecycle-primary"
    assert not any(event["type"] == "model_downgraded" for event in world.events)
    assert summary_for(world, "cancelled")["fallback_activated"] is False
    assert_no_answer(world)
    world.execute.assert_not_called()


def test_llm_success_crossing_deadline_still_records_usage(lifecycle):
    world = lifecycle()

    def complete_at_deadline(**kwargs):
        world.clock.advance(5)
        return completion(content="不应交付的答案")

    world.complete.side_effect = complete_at_deadline
    with pytest.raises(ExecutionStopped) as caught:
        run(world)

    assert caught.value.code == "DEADLINE_EXCEEDED"
    assert caught.value.detail["phase"] == "after_llm"
    assert world.agent.budget.total_tokens == 22
    summary = summary_for(world, "deadline_exceeded")
    assert summary["llm_calls"] == 1
    assert summary["total_prompt_tokens"] == 17
    assert summary["total_completion_tokens"] == 5
    assert summary["total_tokens"] == summary["budget_total_tokens"] == 22
    assert summary["execution"]["remaining_ms"] == 0
    world.complete.assert_called_once()
    world.execute.assert_not_called()
    assert_no_answer(world)


@pytest.mark.parametrize("limit", [1, 0], ids=["charged-plan-query", "zero-blocks-dispatch"])
def test_plan_cache_query_obeys_tool_admission(lifecycle, limit):
    world = lifecycle(plan_enabled=True, max_tool_calls=limit)
    seed_plan(world)

    def query(name, params, **kwargs):
        snapshot = world.control.snapshot()
        assert snapshot["tool_calls"] == 1
        assert snapshot["in_flight"]["name"] == name == "query_data"
        assert snapshot["in_flight"]["kind"] == "tool"
        return {"success": True, "duration_ms": 0, "data": {"data": [{"name": "乙公司"}]}}

    world.execute.side_effect = query
    if limit:
        answer = run(world, "查询乙公司的信息")
        assert "乙公司" in answer
        world.execute.assert_called_once()
        assert world.execute.call_args.args == (
            "query_data", {"sql": "SELECT name FROM enterprise WHERE name = '乙公司'"},
        )
        summary = summary_for(world, "cache_hit")
        assert summary["tool_calls"] == 1
        assert summary["cache_kind"] == "plan"
        cached = [event for event in world.events if event["type"] == "answer_cached"]
        assert len(cached) == 1 and cached[0]["text"] == answer
    else:
        with pytest.raises(ExecutionStopped) as caught:
            run(world, "查询乙公司的信息")
        assert caught.value.code == "TOOL_BUDGET_EXCEEDED"
        world.execute.assert_not_called()
        assert summary_for(world, "tool_budget_exceeded")["tool_calls"] == 0
        assert_no_answer(world)
    assert world.agent.plan_cache.hits == 1  # Not a cache miss masquerading as denial.
    assert world.control.snapshot()["tool_calls"] == limit
    world.embedding.assert_called_once()
    world.complete.assert_not_called()


def test_cancel_during_cached_query_preserves_trace_but_never_returns_answer(lifecycle):
    world = lifecycle(plan_enabled=True)
    seed_plan(world)

    def query_then_cancel(name, params, **kwargs):
        world.control.cancel("cancel-during-cached-query")
        return {"success": True, "duration_ms": 0, "data": {"data": [{"name": "乙公司"}]}}

    world.execute.side_effect = query_then_cancel
    with pytest.raises(ExecutionStopped) as caught:
        run(world, "查询乙公司的信息")

    assert caught.value.code == "REQUEST_CANCELLED"
    assert caught.value.detail["phase"] == "plan_query_complete"
    assert world.agent.plan_cache.hits == 1
    summary = summary_for(world, "cancelled")
    assert summary["tool_calls"] == summary["execution"]["tool_calls"] == 1
    assert summary["cache_hit"] is False
    world.execute.assert_called_once()
    world.complete.assert_not_called()
    assert_no_answer(world)


def test_cancelled_batch_closes_protocol_and_inherited_messages_can_continue(lifecycle):
    world = lifecycle()
    calls = [tool_call("call-first", "list_entities", {}),
             tool_call("call-pending", "query_action", {"entities": ["企业"]})]
    world.complete.side_effect = [completion(content=None, tool_calls=calls)]

    def first_result_then_cancel(name, params, **kwargs):
        assert name == "list_entities"
        world.control.cancel("cancel-during-first-tool")
        return {"success": True, "duration_ms": 0, "data": {"marker": "real-result-before-stop"}}

    world.execute.side_effect = first_result_then_cancel
    with pytest.raises(ExecutionStopped) as caught:
        run(world)

    assert caught.value.code == "REQUEST_CANCELLED"
    world.execute.assert_called_once()
    results = [message for message in world.agent.messages if message["role"] == "tool"]
    assert [message["tool_call_id"] for message in results] == ["call-first", "call-pending"]
    assert "real-result-before-stop" in results[0]["content"]
    assert "执行中断" not in results[0]["content"]
    assert "[执行中断]" in results[1]["content"]
    assert "结果未知" in results[1]["content"]
    assert "real-result-before-stop" not in results[1]["content"]
    assert summary_for(world, "cancelled")["tool_calls"] == 1
    previous_messages = deepcopy(world.agent.messages)
    previous_snapshot = world.control.snapshot()
    previous_context = get_execution_control()

    # Model the next worker/request restoring conversation state, rather than
    # clearing history or manually closing the interrupted batch in the test.
    continued_agent = AgentLoop()
    continued_agent.messages = deepcopy(previous_messages)
    continued_agent.load_runtime_meta(world.agent.runtime_meta())
    continued_control = ExecutionControl(request_id="lifecycle-2", clock=world.clock)
    continued_events = []
    sent_messages = []

    def continue_completion(**kwargs):
        assert get_execution_control() is continued_control
        sent_messages.extend(deepcopy(kwargs["messages"]))
        return completion(content="根据已保存结果继续完成")

    world.complete.side_effect = continue_completion
    answer = continued_agent.run(
        "请继续整理已有结果", event_callback=continued_events.append,
        request_id="lifecycle-2", session_id="lifecycle-session",
        execution_control=continued_control,
    )

    assert answer == "根据已保存结果继续完成"
    evidence_messages = [m for m in sent_messages if m.get("name") == "tool_evidence_memory"]
    assert len(evidence_messages) == 1
    assert "历史快照" in evidence_messages[0]["content"]
    assert [m for m in sent_messages[:-1] if m.get("name") not in {"tool_evidence_memory", "history_index"}] == previous_messages
    assert sent_messages[-1] == {"role": "user", "content": "请继续整理已有结果"}
    assert world.complete.call_count == 2
    world.execute.assert_called_once()  # No replay of either earlier call.
    summaries = [event for event in continued_events if event["type"] == "request_summary"]
    assert len(summaries) == 1 and summaries[0]["status"] == "success"
    assert continued_control.snapshot()["status"] == "success"
    assert continued_control.snapshot()["tool_calls"] == 0
    assert continued_control.snapshot()["in_flight"] is None
    assert world.control.snapshot() == previous_snapshot
    assert world.agent.messages == previous_messages
    assert get_execution_control() is previous_context
