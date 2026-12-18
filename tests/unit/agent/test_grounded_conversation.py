"""Real-loop scripted long-session tests; no claim about real model accuracy."""
from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from core.agent.loop import AgentLoop
from core.runtime.evidence import EvidenceMemory
from core.runtime.execution import ExecutionControl, ExecutionStopped
from core.runtime.memory import ConversationMemory
from test_execution_lifecycle import lifecycle, completion, tool_call


def ask(world, question, number, **kwargs):
    return world.agent.run(question, request_id=f"memory-{number}", session_id="memory-session", **kwargs)


def read_result(count):
    return {"success": True, "data": {"sql": "SELECT stock FROM inventory", "data": [{"id": "ORDER-007", "stock": count}]}}


def test_fifty_turns_requery_dynamic_data_and_keep_bounded_memory(lifecycle):
    world = lifecycle()
    world.agent.memory = ConversationMemory({"compress_threshold": 12, "keep_recent_turns": 2, "summary_max_chars": 300})
    world.agent.evidence = EvidenceMemory(max_entries=8)
    stock = {"value": 0}
    phases = {"value": 0}
    sent = []

    def model(**kwargs):
        if "tools" not in kwargs:  # Dedicated summary call, not an agent decision.
            return completion("历史库存只是快照，ORDER-007 需重新查询。")
        messages = deepcopy(kwargs["messages"])
        sent.append(messages)
        assert sum(m.get("name") == "tool_evidence_memory" for m in messages) == 1
        assert "历史对话摘要" not in messages[0]["content"]
        phases["value"] += 1
        if phases["value"] % 2:
            return completion(None, [tool_call(f"read-{stock['value']}", "query_data", {"sql": "SELECT stock FROM inventory"})])
        return completion(f"当前库存 {stock['value']}")

    world.complete.side_effect = model
    world.execute.side_effect = lambda *a, **kw: read_result(stock["value"])
    for index in range(50):
        stock["value"] = index
        assert ask(world, "查询库存", index) == f"当前库存 {index}"
        assert len(world.agent.memory._summary) <= 300
        assert len(world.agent.evidence.records) <= 8
        assert sum(m.get("name") == "conversation_memory" for m in world.agent.messages) <= 1
        assert not any(m.get("name") == "tool_evidence_memory" for m in world.agent.messages)
        # Compression runs before the turn; allow this turn's tool+answer tail.
        assert len(world.agent._context_messages()) <= 16
        assert sum(m.get("role") == "user" for m in world.agent.messages) == index + 1
    assert world.execute.call_count == 50
    assert len(sent) == 100
    current = [r for r in world.agent.evidence.records if r["reusable"]]
    assert len(current) == 1 and current[0]["request_id"] == "memory-49"


def test_read_write_read_same_request_does_not_deduplicate_old_snapshot(lifecycle):
    world = lifecycle()
    calls = [tool_call("r1", "query_data", {"sql": "SELECT stock FROM inventory"}),
             tool_call("w", "func_execute", {"action_id": "__auto__", "FuncParams": {"__action_type__": "add", "id": "ORDER-007"}}),
             tool_call("r2", "query_data", {"sql": "SELECT stock FROM inventory"})]
    world.complete.side_effect = [completion(None, calls), completion("已重新查询")]
    world.execute.side_effect = [read_result(100), {"success": True, "data": {"inserted": 1}}, read_result(99)]
    ask(world, "查询库存并新增后再查询", 1)
    assert world.execute.call_count == 3
    evidence = world.agent.evidence.records
    assert evidence[0]["stale"] and not evidence[0]["reusable"]
    assert evidence[1]["is_write"] and evidence[1]["status"] == "success"
    assert evidence[2]["reusable"]
    assert world.agent._cache_get(evidence[0]["result_id"]) is None
    assert world.agent._cache_get(evidence[2]["result_id"])[0]["stock"] == 99


def test_read_request_cannot_be_turned_into_write_by_model(lifecycle):
    world = lifecycle()
    params = {
        "action_id": "__auto__",
        "FuncParams": {"__action_type__": "add", "__object_type_name__": "企业", "name": "A"},
    }
    world.complete.side_effect = [
        completion(None, [tool_call("write", "func_execute", params)]),
        completion("写操作已被后端拒绝。"),
    ]

    assert ask(world, "查询企业", 1, event_callback=world.events.append) == "写操作已被后端拒绝。"
    world.execute.assert_not_called()
    assert any(event.get("type") == "write_denied" for event in world.events)


def test_write_exception_is_unknown_and_survives_restore_without_replay(lifecycle):
    world = lifecycle()
    world.agent._cache_put("R1", [{"stock": 100}])
    world.agent._cache_put("P1", [{"nodes": []}])
    world.agent._evidence_memory().record("query_data", {}, read_result(100), "previous")
    world.complete.side_effect = [completion(None, [tool_call("write", "func_execute", {"action_id": "__auto__", "FuncParams": {"__action_type__": "add"}})])]
    world.execute.side_effect = TimeoutError("no acknowledgement")
    with pytest.raises(TimeoutError):
        ask(world, "新增订单", 1)
    assert world.agent.evidence.records[-1]["status"] == "unknown"
    assert world.agent._cache_get("R1") is None
    assert world.agent._cache_get("P1") is not None
    restored = AgentLoop()
    restored.messages = deepcopy(world.agent.messages)
    restored.load_runtime_meta(json.loads(json.dumps(world.agent.runtime_meta())))
    restored._begin_grounded_request("刚才成功了吗", "restored", "memory-session")
    context = restored._messages_with_evidence()
    notice = next(m["content"] for m in context if m.get("name") == "tool_evidence_memory")
    assert "不能自动重试" in notice and '"status":"unknown"' in notice
    assert not any(r["reusable"] for r in restored.evidence.records)
    assert world.execute.call_count == 1


def test_successful_write_result_is_recorded_before_cancel(lifecycle):
    world = lifecycle()
    control = ExecutionControl(request_id="memory-1")
    world.complete.side_effect = [completion(None, [tool_call("write", "func_execute", {"action_id": "__auto__", "FuncParams": {"__action_type__": "add"}})])]

    def write(*a, **kw):
        control.cancel("cancel-at-return")
        return {"success": True, "data": {"id": "ORDER-007"}}

    world.execute.side_effect = write
    with pytest.raises(ExecutionStopped):
        ask(world, "新增订单", 1, execution_control=control)
    assert world.agent.evidence.records[-1]["status"] == "success"
    assert "ORDER-007" in world.agent.evidence.records[-1]["preview"]


def test_stale_handle_cannot_be_bypassed_by_inline_list(lifecycle):
    world = lifecycle()
    world.agent._cache_put("R1", [{"id": "ORDER-007"}])
    world.agent._begin_grounded_request("现在这些呢", "memory-1", "memory-session")
    _, error = world.agent._expand_handles("handle_data", {"result_id": "R1", "list": [{"id": "guessed"}]})
    assert error and "不要" in error


@pytest.mark.parametrize("question", ["确认，但改成订单8", "不要执行", "确认后再删除其他订单"])
def test_confirmation_correction_does_not_execute_old_plan(lifecycle, question):
    world = lifecycle()
    world.agent.pending_action = {"token": "pending", "expires_at": 9999999999,
                                  "func_name": "func_execute", "params": {"id": "ORDER-007"},
                                  "question": "修改订单", "plan": "修改ORDER-007"}
    world.complete.side_effect = [completion("请重新确认对象与参数")]
    ask(world, question, 1, confirm_token="pending")
    world.execute.assert_not_called()
    assert world.agent.pending_action is None


def test_plan_shortcut_does_not_match_ambiguous_reference(lifecycle):
    world = lifecycle(plan_enabled=True)
    world.agent.plan_cache.get = Mock(side_effect=AssertionError("ambiguous plan lookup"))
    assert world.agent._plan_cache_short_circuit("s", "刚才那个订单现在呢", [1.0], lambda e: None, Mock()) is None


def test_handle_cache_has_count_bound_and_prunes_expired(lifecycle):
    world = lifecycle()
    for index in range(300):
        world.agent._cache_put(f"P{index}", [index])
    assert len(world.agent._result_cache) == len(world.agent._handle_expiry) == 128
    for key in world.agent._handle_expiry:
        world.agent._handle_expiry[key] = 0
    world.agent._cache_put("P300", [300])
    assert world.agent._result_cache == {"P300": [300]}


def test_unknown_write_blocks_automatic_retry_and_persists_latch(lifecycle):
    world = lifecycle()
    params = {"action_id": "__auto__", "FuncParams": {"__action_type__": "add", "id": "ORDER-007"}}
    world.complete.side_effect = [
        completion(None, [tool_call("w1", "func_execute", params)]),
        completion(None, [tool_call("w2", "func_execute", params)]),
    ]
    world.execute.side_effect = [{"success": False, "error": "timeout"}]
    with pytest.raises(RuntimeError, match="WRITE_OUTCOME_UNKNOWN"):
        ask(world, "新增订单", 1)
    assert world.execute.call_count == 1
    restored = AgentLoop()
    restored.load_runtime_meta(world.agent.runtime_meta())
    with pytest.raises(RuntimeError, match="WRITE_OUTCOME_UNKNOWN"):
        restored._before_grounded_write()
    # Read tools are still usable for external verification; they do not unlock.
    restored._begin_grounded_request("核实订单", "verify", "memory-session")
    restored._record_tool_evidence("query_data", {}, read_result(1))
    assert restored._write_outcome_unknown is True


def test_handle_sequence_survives_restore_without_restoring_rows(lifecycle):
    world = lifecycle()
    registered = world.agent._register_sql_result(read_result(100))
    old_id = registered["data"]["result_id"]
    restored = AgentLoop()
    restored.load_runtime_meta(world.agent.runtime_meta())
    new_id = restored._register_sql_result(read_result(99))["data"]["result_id"]
    assert new_id != old_id
    assert restored._cache_get(old_id) is None


def test_legacy_session_handles_do_not_restart_at_one(lifecycle):
    world = lifecycle()
    world.agent.load_runtime_meta({})
    assert world.agent._next_handle("R") != "R1"
