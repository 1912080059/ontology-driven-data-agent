from copy import deepcopy
import json

from core.agent.history import HistoryMemoryMixin
from core.agent.messages import MessageBuilderMixin
from test_execution_lifecycle import lifecycle, completion, tool_call


class History(HistoryMemoryMixin, MessageBuilderMixin):
    def __init__(self, messages):
        self.messages = messages


def records():
    return [
        {"role": "system", "content": "private system prompt"},
        {"role": "user", "content": "查询已完成订单，人民币，2025年"},
        {"role": "assistant", "_responses_output": ["private reasoning"], "tool_calls": [
            {"id": "old", "function": {"name": "query_data", "arguments": json.dumps({
                "where": [{"key": "订单.status", "operator": "=", "value": "已完成"}], "path_id": "P1"})}}]},
        {"role": "tool", "tool_call_id": "old", "content": '{"error":"SQL失败"}'},
        {"role": "user", "content": "同样条件，但年份改成2026年"},
    ]


def test_index_keeps_filters_and_error_reference_without_claiming_success():
    history = History(records())
    before = deepcopy(history.messages)
    index = history._history_state_message()
    assert index["role"] == "user"
    assert "已完成" in index["content"] and '"result_ref": "M3"' in index["content"]
    assert "historical_unverified" in index["content"]
    assert "private" not in index["content"]
    assert "SQL失败" in history._run_recall_history({"ref": "M3"})["data"]["text"]
    assert history.messages == before


def test_paginated_history_recovers_exact_long_record_and_rejects_system():
    history = History(records())
    history.messages[1]["content"] = "条件甲" * 3000 + "关键结尾"
    offset, chunks = 0, []
    while True:
        data = history._run_recall_history({"ref": "M1", "offset": offset})["data"]
        assert len(data["text"]) <= 1600
        chunks.append(data["text"])
        offset = data["next_offset"]
        if offset is None:
            break
    assert json.loads("".join(chunks))["content"] == history.messages[1]["content"]
    for ref in ["M0", "M999", "M-1", "M" + "9" * 100]:
        assert history._run_recall_history({"ref": ref})["success"] is False
    assert "private reasoning" not in history._run_recall_history({"ref": "M2"})["data"]["text"]


def test_history_search_and_session_isolation():
    history = History(records())
    assert history._run_recall_history({"query": "人民币"})["data"]["matches"][0]["ref"] == "M1"
    assert History([])._run_recall_history({"query": "人民币"})["data"]["matches"] == []
    restored = History(json.loads(json.dumps(history.messages)))
    assert restored._run_recall_history({"ref": "M3"}) == history._run_recall_history({"ref": "M3"})


def test_reflection_only_collects_current_question_calls():
    history = History(records())
    assert history._recent_tool_names() == []
    history.messages.extend([
        {"role": "assistant", "tool_calls": [{"id": "new", "function": {"name": "semantic_retrieval"}}]},
        {"role": "user", "content": "[实时反思教训] 不要重试"},
    ])
    assert history._recent_tool_names() == ["semantic_retrieval"]


def test_recall_runs_in_agent_without_backend_and_survives_projection(lifecycle):
    world = lifecycle()
    world.agent.messages.extend(records()[1:4])
    world.complete.side_effect = [completion(None, [tool_call("recall-1", "recall_history", {"ref": "M3"})]),
                                  completion("之前 SQL 失败，需修正条件后重新查询")]
    world.agent.run("上次为什么失败？", request_id="history-recall", session_id="history-test", event_callback=world.events.append)
    world.execute.assert_not_called()
    events = [e for e in world.events if e.get("skill") == "recall_history"]
    assert [e["tool_call_id"] for e in events] == ["recall-1", "recall-1"]
    assert "SQL失败" in str(world.complete.call_args.kwargs["messages"])


def test_full_policy_keeps_history_without_index_or_recall_tool(lifecycle):
    world = lifecycle()
    agent = world.agent
    cfg = deepcopy(agent._runtime_cfg)
    cfg["memory"] = {"history_policy": "full", "summary_mode": "extractive", "compress_threshold": 1}
    agent._apply_runtime_config(cfg)
    agent._get_llm_config = lambda: cfg
    agent.messages.extend(records()[1:])
    agent.messages[1]["content"] += "历史正文" * 1000 + "尾部重要条件-7781"
    agent._prepare_read_context("整理历史条件")
    agent._begin_grounded_request("整理历史条件", "full-test", "session")
    agent.messages.append({"role": "user", "content": "整理历史条件"})
    before = deepcopy(agent.messages)
    agent._compress_initial_history("full-test", world.events.append)
    sent = agent._messages_with_evidence()
    assert agent.messages == before
    assert "尾部重要条件-7781" in str(sent)
    assert not any(m.get("name") in {"history_index", "conversation_memory"} for m in sent)
    assert not any(t["function"]["name"] == "recall_history" for t in agent._tools)
    assert not any(e.get("type") == "memory_compressed" for e in world.events)
    world.complete.assert_not_called()
