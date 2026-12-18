"""Capacity-aware projections preserve the evidence needed to finish a task."""
from copy import deepcopy
import json

import pytest

from core.agent.compaction import context_input_budget, compact_reusable_history
from test_execution_lifecycle import lifecycle


def batch(name="query_data", content=None):
    return [
        {"role": "assistant", "tool_calls": [{"id": "a", "function": {
            "name": name, "arguments": json.dumps({"where": "x" * 300, "customer_id": "C42"})}}]},
        {"role": "tool", "tool_call_id": "a", "content": content or json.dumps({
            "data": [{"id": "R-important", "amount": 42}], "result_id": "R1",
            "note": "仅样例，不得用于全量统计", "total_count": 200}, indent=8)},
    ]


def test_capacity_is_explicit_and_model_specific():
    assert context_input_budget({"trigger_tokens": 12000}, "unknown") is None
    cfg = {"context_window_tokens": 1000000, "model_context_windows": {"small": 32000}}
    assert context_input_budget(cfg, "large") == (888940, 987712)
    assert context_input_budget(cfg, "small") == (17740, 19712)
    assert context_input_budget({**cfg, "history_enabled": False}, "large") is None
    with pytest.raises(ValueError):
        context_input_budget({"context_window_tokens": 1000}, "small")


@pytest.mark.parametrize("capacity", [0, 1000000])
def test_ordinary_task_over_12k_keeps_all_history(lifecycle, monkeypatch, capacity):
    world = lifecycle()
    monkeypatch.setattr("core.agent.turn_runner.get_llm_config", lambda: {
        "context_compaction": {"context_window_tokens": capacity}})
    world.agent.messages += batch(content="业务数据" * 20000)
    before = deepcopy(world.agent.messages)
    world.agent._compact_turn_history(50000, "task", world.events.append)
    assert world.agent.messages == before
    assert world.agent._context_messages() == before
    assert not any(e["type"] == "context_compacted" for e in world.events)


def test_projection_keeps_parameters_values_hints_and_protocol():
    messages = batch()
    messages[-1]["content"] += "\n【下一步】核对当前条件"
    before = deepcopy(messages)
    view = compact_reusable_history(messages, 0)
    assert messages == before
    assert view[0] == messages[0]  # full arguments, including the ID after char 120
    assert view[-1]["tool_call_id"] == "a"
    assert "R-important" in view[-1]["content"]
    assert "不得用于全量统计" in view[-1]["content"]
    assert view[-1]["content"].endswith("\n【下一步】核对当前条件")
    assert compact_reusable_history(view, 0) == view


def test_only_live_schema_can_be_externalized():
    payload = {"path_id": "P1", "field_index": {"order": {"status": "状态"}},
               "valid_paths": [{"nodes": ["schema" * 100]}], "warnings": ["需核实条件"]}
    messages = batch("semantic_retrieval", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    assert compact_reusable_history(messages, 0) == messages
    view = compact_reusable_history(messages, 0, {"P1"})
    result = json.loads(view[-1]["content"])
    assert result == {**payload, "valid_paths": []}


@pytest.mark.parametrize("content", ["调用失败：" + "x" * 300 + "未知字段 customer_id",
                                     '{"data": [1, 2', "写入结果未知"])
def test_failure_and_incomplete_results_are_never_summarized(content):
    messages = batch(content=content)
    assert compact_reusable_history(messages, 0) == messages


def test_recent_and_unpaired_batches_are_untouched():
    messages = batch()
    assert compact_reusable_history(messages, 2) == messages
    messages[-1]["tool_call_id"] = "different"
    assert compact_reusable_history(messages, 0) == messages


def test_emergency_only_updates_projection_and_warns_if_still_large(lifecycle, monkeypatch):
    world = lifecycle()
    monkeypatch.setattr("core.agent.turn_runner.get_llm_config", lambda: {
        "context_compaction": {"context_window_tokens": 2000,
                               "output_reserve_tokens": 100, "safety_margin_tokens": 100,
                               "keep_recent_rounds": 0}})
    world.agent.messages += batch(content=json.dumps({"data": ["x" * 20000]}, indent=8))
    before = deepcopy(world.agent.messages)
    world.agent._compact_turn_history(0, "task", world.events.append)
    assert world.agent.messages == before
    assert any(e["type"] == "context_compacted" for e in world.events)
    assert any(e["type"] == "context_capacity_warning" for e in world.events)
    world.agent.messages.append({"role": "assistant", "content": "任务完成"})
    assert world.agent._context_messages()[-1]["content"] == "任务完成"
