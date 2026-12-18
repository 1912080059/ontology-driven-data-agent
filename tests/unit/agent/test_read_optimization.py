"""Token-saving paths preserve current evidence, table rows and tool protocol."""
from copy import deepcopy
import json
from unittest.mock import Mock

from core.agent.compaction import compact_tool_history
from core.runtime.memory import ConversationMemory
from core.storage.session_store import visible_session_messages
from test_execution_lifecycle import lifecycle, completion, tool_call


def test_full_table_survives_ui_restore_but_not_model_context(lifecycle):
    world = lifecycle()
    cfg = deepcopy(world.agent._get_llm_config())
    cfg["query_presentation"] = {"enabled": True}
    cfg["context_compaction"]["tool_result_preview_rows"] = 5
    world.agent._get_llm_config = lambda: cfg
    rows = [{"id": f"SO-{i:03d}", "amount": i} for i in range(24)]
    world.execute.return_value = {"success": True, "data": {"data": rows, "sql": "SELECT * FROM orders"}}
    world.execute.side_effect = None
    world.complete.side_effect = [
        completion(None, [tool_call("q", "query_data", {"limit": 100, "where": []})]),
        completion("本次返回 24 条订单，请查看表格。"),
    ]
    world.agent.run("查询销售订单", event_callback=world.events.append, request_id="table", session_id="s")
    tables = [e["table"] for e in world.events if e["type"] == "query_result"]
    assert len(tables) == 1 and tables[0]["rows"] == rows
    assert tables[0]["possibly_more"] is False
    sent = world.complete.call_args_list[-1].kwargs["messages"]
    tool = next(m for m in sent if m["role"] == "tool")
    assert 'SO-004' in tool["content"] and 'SO-005' not in tool["content"]
    assert 'table_presented' in tool["content"]
    assert 'SELECT *' not in tool["content"]
    assert all("_query_results" not in m for m in world.agent._messages_with_evidence())
    restored = visible_session_messages(world.agent.messages)
    assert restored[-1]["queryResults"][0]["rows"] == rows
    assert world.execute.call_count == 1


def test_history_projection_preserves_transcript_without_hidden_model_call(lifecycle):
    world = lifecycle()
    world.agent.memory = ConversationMemory({"summary_mode": "extractive", "keep_recent_turns": 1})
    world.agent.messages += [
        {"role": "user", "content": "只查询已完成订单，金额用人民币"},
        {"role": "assistant", "content": "旧回答" * 10000},
        {"role": "user", "content": "查询张伟所在企业的销售订单"},
    ]
    before = deepcopy(world.agent.messages)
    world.agent._prepare_read_context("查询张伟所在企业的销售订单")
    world.agent._compress_initial_history("project", world.events.append)
    projected = world.agent._messages_with_evidence()
    assert world.agent.messages == before
    assert len(json.dumps(projected, ensure_ascii=False)) < 5000
    assert "只查询已完成订单" in str(projected)
    assert projected[-1]["content"] == "查询张伟所在企业的销售订单"
    world.complete.assert_not_called()
    world.agent.messages.append({"role": "assistant", "content": "新增回复"})
    assert world.agent._messages_with_evidence()[-1]["content"] == "新增回复"


def test_fresh_history_projection_never_duplicates_new_tool_messages(lifecycle):
    world = lifecycle()
    agent = world.agent
    agent.memory = ConversationMemory({"summary_mode": "extractive", "keep_recent_turns": 1})
    agent.messages.append({"role": "user", "content": "查询销售订单"})
    agent._compress_initial_history("fresh", world.events.append)
    assert agent._model_history_prefix is not agent.messages
    agent.messages.extend([
        {"role": "assistant", "tool_calls": [{"id": "tool-1", "function": {"name": "query_data", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "tool-1", "content": '{"data":[]}'},
    ])
    sent = agent._messages_with_evidence()
    assert len([m for m in sent if m.get("tool_calls")]) == 1
    assert len([m for m in sent if m.get("tool_call_id") == "tool-1"]) == 1


def test_continue_keeps_original_read_and_live_schema_but_refreshes_rows(lifecycle, monkeypatch):
    world = lifecycle()
    agent = world.agent
    agent._prepare_read_context("查询张伟所在企业的销售订单")
    paths = [{"nodes": [{"name": "销售订单", "properties": [{"field": "id"}]}]}]
    result = agent._register_semantic_paths({"success": True, "data": {"valid_paths": paths}})
    path_id = result["data"]["path_id"]
    old = agent._register_sql_result({"success": True, "data": {"data": [{"id": "old"}]}})
    agent._prepare_read_context("继续查")
    agent._begin_grounded_request("继续查", "resume", "s")
    context = agent._read_context_message()["content"]
    assert "查询张伟所在企业的销售订单" in context and path_id in context
    assert agent._cache_get(old["data"]["result_id"]) is None
    assert agent._cache_get(path_id) == paths
    agent._handle_expiry[path_id] = 0
    assert '"available_paths":[]' in agent._read_context_message()["content"]
    agent._prepare_read_context("删除销售订单")
    agent._prepare_read_context("继续查")
    assert agent._read_context_message() is None


def test_retrieval_compacts_only_with_live_handle_and_preserves_fields():
    messages = [
        {"role": "assistant", "tool_calls": [{"id": "a", "function": {"name": "semantic_retrieval", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "a", "content": json.dumps({"path_id": "P1", "field_index": {"销售订单": {"status": "状态"}}})},
    ]
    assert compact_tool_history(messages, 0) == messages
    compacted = compact_tool_history(messages, 0, {"P1"})
    assert len(compacted) == 1 and compacted[0]["name"] == "tool_history_summary"
    assert "field_index" in compacted[0]["content"] and "status" in compacted[0]["content"]
    assert not compacted[0].get("tool_calls")


def test_preflight_includes_new_tool_payload_even_when_previous_prompt_small(lifecycle, monkeypatch):
    world = lifecycle()
    monkeypatch.setattr("core.agent.turn_runner.get_llm_config", lambda: {
        "context_compaction": {"enabled": True, "context_window_tokens": 2000,
                               "output_reserve_tokens": 100, "safety_margin_tokens": 100,
                               "keep_recent_rounds": 0}})
    world.agent.messages += [
        {"role": "assistant", "tool_calls": [{"id": "q", "function": {"name": "query_data", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "q", "content": json.dumps({"data": list(range(1000))}, indent=8)},
    ]
    world.agent._compact_turn_history(10, "preflight", world.events.append)
    assert any(e["type"] == "context_compacted" for e in world.events)
    world.agent.budget.total_tokens = world.agent.budget.soft_limit
    world.agent.reflector.reflect = Mock(side_effect=AssertionError("hidden model call"))
    trace = Mock()
    world.agent._check_turn_budget("查询销售订单", world.events.append, trace)
    world.agent.reflector.reflect.assert_not_called()


def test_pagination_warning_counts_returned_rows_not_preview(lifecycle):
    agent = lifecycle().agent
    agent._present_query_results = True
    rows = [{"id": i} for i in range(30)]
    result = agent._register_sql_result({"success": True, "data": {"data": rows}})
    events = []
    agent._publish_query_table(result, {"limit": 30}, events.append)
    assert events[0]["table"]["possibly_more"] is True
    assert len(events[0]["table"]["rows"]) == 30
