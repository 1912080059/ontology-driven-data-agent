"""Plan-cache regressions: real loop/memory/evidence, scripted SDK/tool I/O only."""
from copy import deepcopy
from unittest.mock import Mock

import pytest

from core.storage.plan_cache import build_plan_entry
from core.runtime.execution import ExecutionStopped
from test_execution_lifecycle import completion, lifecycle, tool_call


QUESTION = "查询华为订单"
EAST_SQL = "SELECT * FROM orders WHERE buyer='华为' AND region='华东'"


def seed(agent):
    entry = build_plan_entry(QUESTION, [1.0, 0.0], [], EAST_SQL, ["华为"], agent._ontology_signature())
    assert entry is not None
    agent.plan_cache.set("scope-test", entry)


@pytest.mark.parametrize("history", [
    [{"role": "user", "content": "只看华东"}],
    [{"role": "user", "content": "只看华东"},
     {"role": "user", "content": QUESTION},
     {"role": "assistant", "content": "华东订单"},
     {"role": "user", "content": "改成只看华南"}],
    [{"role": "user", "name": "conversation_memory", "content": "只看华南"}],
    [{"role": "system", "content": "=== 历史对话摘要 ===\n只看华南\n=== 摘要结束 ==="}],
], ids=["prior-filter", "updated-filter-same-question", "named-summary", "legacy-summary"])
def test_history_blocks_both_hit_and_sink(lifecycle, history):
    world = lifecycle(plan_enabled=True)
    agent = world.agent
    agent.messages.extend(deepcopy(history))
    agent.messages.append({"role": "user", "content": QUESTION})
    seed(agent)
    trace = Mock()
    world.execute.side_effect = None
    world.execute.return_value = {"success": True, "data": {"data": []}}
    assert agent._plan_cache_short_circuit("scope-test", QUESTION, [1.0, 0.0], world.events.append, trace) is None
    world.execute.assert_not_called()
    agent._last_sql, agent._last_valid_paths = EAST_SQL, []
    agent._sink_plan("scope-test", QUESTION, [1.0, 0.0])
    assert agent.plan_cache.stats()["size"] == 1


def test_restored_summary_without_message_blocks_hit_and_sink(lifecycle):
    world = lifecycle(plan_enabled=True)
    agent = world.agent
    agent.memory._summary = "华东限制已改为华南"
    agent.messages.append({"role": "user", "content": QUESTION})
    seed(agent)
    assert agent._plan_cache_short_circuit("scope-test", QUESTION, [1.0, 0.0], world.events.append, Mock()) is None
    agent._last_sql, agent._last_valid_paths = EAST_SQL, []
    agent._sink_plan("scope-test", QUESTION, [1.0, 0.0])
    assert agent.plan_cache.stats()["size"] == 1
    world.execute.assert_not_called()


def test_real_loop_updated_region_goes_to_full_flow(lifecycle):
    world = lifecycle(plan_enabled=True)
    agent = world.agent
    seed(agent)
    agent.messages.extend([
        {"role": "user", "content": "后续只看华东"},
        {"role": "assistant", "content": "好的"},
        {"role": "user", "content": QUESTION},
        {"role": "assistant", "content": "华东历史订单"},
        {"role": "user", "content": "后续改成只看华南"},
        {"role": "assistant", "content": "好的"},
    ])
    south_sql = EAST_SQL.replace("华东", "华南")
    world.complete.side_effect = [completion(None, [tool_call("south", "query_data", {"sql": south_sql})]), completion("华南订单")]
    world.execute.side_effect = [{"success": True, "data": {"data": [{"region": "华南"}], "sql": south_sql}}]
    answer = agent.run(QUESTION, session_id="scope-test", event_callback=world.events.append)
    assert answer == "华南订单"
    world.execute.assert_called_once()
    assert world.execute.call_args.args[:2] == ("query_data", {"sql": south_sql})
    assert not any(event["type"] == "answer_cached" for event in world.events)


def test_single_user_turn_can_sink_and_replay_named_slots(lifecycle):
    world = lifecycle(plan_enabled=True)
    agent = world.agent
    question = "华为向中兴采购"
    sql = "SELECT * FROM orders WHERE supplier='中兴' AND buyer='华为'"
    agent.messages.extend([{"role": "user", "content": question}, {"role": "assistant", "content": "完成"}])
    agent._last_sql, agent._last_valid_paths = sql, [{"nodes": []}]
    agent._sink_plan("scope-test", question, [1.0, 0.0])
    plan = agent.plan_cache.get("scope-test", [1.0, 0.0], agent._ontology_signature(), question)
    assert plan is not None and plan.sql == sql


BAD_RESULTS = [
    {"success": True, "data": {"code": 500, "error": "sql failed"}},
    {"success": True, "data": {"success": False, "data": []}},
    {"success": True, "data": {"code": 500, "data": [{"id": 1}]}},
    {"success": True, "data": {"error": "bad query", "data": []}},
    {"success": True, "error": "outer failure", "data": {"data": []}},
    {"success": False, "error": "transport failure"},
    {"success": "false", "data": {"data": []}},
    {"success": True, "data": {}},
    {"success": True, "data": {"data": None}},
    {"success": True, "data": {"data": "not rows"}},
    {"success": True, "data": {"data": {"id": 1}}},
    {"success": True, "data": {"data": [None]}},
    {"success": True, "data": []},
    None,
    [],
]


@pytest.mark.parametrize("result", BAD_RESULTS, ids=[
    "inner-code-error", "inner-false", "inner-error-with-rows", "inner-error",
    "outer-error", "outer-false", "nonbool-success", "missing-rows", "null-rows",
    "string-rows", "dict-rows", "invalid-row", "flat-data", "null-result", "list-result",
])
def test_failure_or_invalid_shape_falls_back_and_records_failure(lifecycle, result):
    world = lifecycle(plan_enabled=True)
    agent = world.agent
    seed(agent)
    original = deepcopy(result)
    world.execute.side_effect = [result]
    world.complete.side_effect = [completion("查询未完成，需重新核实")]
    answer = agent.run(QUESTION, session_id="scope-test", event_callback=world.events.append)
    assert answer == "查询未完成，需重新核实"
    assert result == original
    world.execute.assert_called_once()
    assert world.execute.call_args.args[0] == "query_data"
    world.complete.assert_called_once()
    assert not any(event["type"] == "answer_cached" for event in world.events)
    summary = next(event for event in world.events if event["type"] == "request_summary")
    assert summary["tool_calls"] == 1
    assert summary["error_count"] == 1
    ends = [event for event in world.events if event["type"] == "skill_end"]
    assert len(ends) == 1 and ends[0]["success"] is False
    assert world.execute.call_args.kwargs["defer_skill_end"] is True
    records = agent.evidence.records
    assert len(records) == 1 and records[0]["status"] == "failed"
    assert not any(key.startswith("R") for key in agent._result_cache)


@pytest.mark.parametrize("rows", [[], [{"id": i} for i in range(35)]], ids=["real-zero-rows", "full-rows-not-preview"])
def test_success_preserves_full_rows_and_records_success(lifecycle, rows):
    world = lifecycle(plan_enabled=True)
    agent = world.agent
    seed(agent)
    world.execute.side_effect = [{"success": True, "data": {"code": 200, "data": deepcopy(rows)}}]
    answer = agent.run(QUESTION, session_id="scope-test", event_callback=world.events.append)
    world.complete.assert_not_called()
    assert ("查询结果为空" if not rows else "共 35 条结果") in answer
    assert agent.evidence.records[0]["status"] == "success"
    if rows:
        handles = [value for key, value in agent._result_cache.items() if key.startswith("R")]
        assert handles == [rows]


def test_default_disabled_does_not_use_cached_plan(lifecycle):
    world = lifecycle()
    world.complete.side_effect = [completion("走完整流程")]
    assert world.agent.run(QUESTION, session_id="scope-test") == "走完整流程"
    assert world.agent.plan_cache.enabled is False
    world.execute.assert_not_called()


@pytest.mark.parametrize("result", [
    b"not JSON", {"success": True, "data": {"data": [{"id": 1}], "total_count": 30}},
    {"success": True, "data": {"data": [], "truncated": True}},
], ids=["non-json-shape", "upstream-preview", "truncated-empty"])
def test_non_json_or_partial_payload_is_not_a_complete_answer(lifecycle, result):
    world = lifecycle(plan_enabled=True)
    seed(world.agent)
    world.execute.side_effect = [result]
    world.complete.side_effect = [completion("需重新查询")]
    assert world.agent.run(QUESTION, session_id="scope-test", event_callback=world.events.append) == "需重新查询"
    assert world.agent.evidence.records[0]["status"] == "failed"
    ends = [event for event in world.events if event["type"] == "skill_end"]
    assert len(ends) == 1 and ends[0]["success"] is False


def test_valid_ok_status_is_recorded_as_success(lifecycle):
    world = lifecycle(plan_enabled=True)
    seed(world.agent)
    world.execute.side_effect = [{"success": True, "status": "ok", "data": {"data": []}}]
    assert "查询结果为空" in world.agent.run(QUESTION, session_id="scope-test")
    assert world.agent.evidence.records[0]["status"] == "success"


def test_optional_llm_does_not_present_preview_as_full_result(lifecycle, monkeypatch):
    world = lifecycle(plan_enabled=True)
    seed(world.agent)
    monkeypatch.setattr("core.agent.plan_cache.get_plan_cache_config", lambda: {"answer_llm": True})
    rows = [{"id": index} for index in range(35)]
    world.execute.side_effect = [{"success": True, "data": {"data": rows}}]
    answer = world.agent.run(QUESTION, session_id="scope-test")
    assert "共 35 条结果" in answer
    world.complete.assert_not_called()


def test_actual_compaction_keeps_history_out_of_plan_scope(lifecycle):
    world = lifecycle(plan_enabled=True)
    agent = world.agent
    agent.memory.compress_threshold = 1
    agent.memory.keep_recent_turns = 0
    agent.messages.extend([
        {"role": "user", "content": "只看华南"},
        {"role": "assistant", "content": "好的"},
    ])
    seed(agent)
    world.complete.side_effect = [completion("限制为华南"), completion("按华南范围处理")]
    assert agent.run(QUESTION, session_id="scope-test") == "按华南范围处理"
    assert agent.memory.has_summary
    assert any(message.get("name") == "conversation_memory" for message in agent._context_messages())
    assert any(message.get("content") == "只看华南" for message in agent.messages)
    world.execute.assert_not_called()
    agent._last_sql, agent._last_valid_paths = EAST_SQL, []
    agent._sink_plan("scope-test", QUESTION, [1.0, 0.0])
    assert agent.plan_cache.stats()["size"] == 1


@pytest.mark.parametrize("mode", ["budget", "cancel", "exception"])
def test_plan_dispatch_retains_runtime_guards(lifecycle, mode):
    world = lifecycle(plan_enabled=True, max_tool_calls=0 if mode == "budget" else 4)
    seed(world.agent)
    def execute(*args, **kwargs):
        if mode == "cancel":
            world.control.cancel("cancel cached read")
        if mode == "exception":
            raise OSError("scripted transport error")
        return {"success": True, "data": {"data": []}}
    world.execute.side_effect = execute
    if mode == "exception":
        world.complete.side_effect = [completion("只读查询失败")]
        assert world.agent.run(QUESTION, session_id="scope-test", execution_control=world.control) == "只读查询失败"
        assert world.agent.evidence.records[0]["status"] == "failed"
    else:
        with pytest.raises(ExecutionStopped) as caught:
            world.agent.run(QUESTION, session_id="scope-test", execution_control=world.control)
        assert caught.value.code == ("TOOL_BUDGET_EXCEEDED" if mode == "budget" else "REQUEST_CANCELLED")
        if mode == "budget":
            world.execute.assert_not_called()
        else:
            assert world.agent.evidence.records[0]["status"] == "success"
        world.complete.assert_not_called()
