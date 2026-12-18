"""Real executor/Agent contracts; only HTTP and SDK boundaries are scripted."""
from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from core.agent.llm_io import LLMClientMixin
from core.tools.tool_executor import execute_tool, format_tool_result
from skills.registry import SKILL_REGISTRY
from test_execution_lifecycle import lifecycle, completion, run, tool_call


FAILURES = [
    {"success": False, "error": "business failed", "error_code": "BUSINESS_DENIED", "hint": "check input"},
    {"code": 500, "error": "business failed"},
    {"success": True, "error": "business failed"},
    {"success": True, "code": 500, "message": "business failed"},
    {"success": True, "data": {"success": False, "error": "business failed"}},
    {"code": 200, "data": {"code": 500, "error": "business failed"}},
    {"success": True, "data": {"data": {"success": False, "error": "business failed"}}},
    {"success": True, "data": {"error": "business failed"}},
]


@pytest.mark.parametrize("payload", FAILURES, ids=[
    "business-false", "backend-code", "flag-error-conflict", "flag-code-conflict",
    "nested-false", "http-success-business-failure", "deep-envelope", "error-only-envelope",
])
def test_failure_is_preserved_by_real_executor(monkeypatch, payload):
    original = deepcopy(payload)
    monkeypatch.setitem(SKILL_REGISTRY, "contract_test", {"run": lambda params: payload})
    events = []
    result = execute_tool("contract_test", {}, emit=events.append)
    assert result["success"] is False
    assert result["error"] == "business failed"
    assert result["error_code"] == payload.get("error_code", "TOOL_BUSINESS_ERROR")
    assert result["data"] == original
    assert payload == original
    if "hint" in payload:
        assert result["hint"] == payload["hint"]
    assert result["duration_ms"] >= 0
    end = events[-1]
    assert end["type"] == "skill_end" and end["success"] is False
    assert end["error_msg"] == "business failed"
    assert end["error_code"] == result["error_code"]
    assert "business failed" in format_tool_result("contract_test", result)


@pytest.mark.parametrize("payload", FAILURES)
def test_agent_success_check_rejects_conflicting_or_nested_flags(payload):
    assert LLMClientMixin._tool_result_success(payload) is False


@pytest.mark.parametrize("payload", [
    {}, {"sql": "SELECT 1"}, [],
    {"success": True, "data": []},
    {"code": 200, "data": []},
    {"data": [{"success": False, "error": "row value", "code": 500}]},
    {"success": True, "data": {"id": "row-1", "success": False, "error": "row value", "code": 500}},
    {"success": True, "data": {"success": False}},
    {"success": True, "data": {"group": {"success": False, "error": "row value"}}},
])
def test_ordinary_results_and_status_columns_are_not_failures(monkeypatch, payload):
    original = deepcopy(payload)
    monkeypatch.setitem(SKILL_REGISTRY, "contract_test", {"run": lambda params: payload})
    result = execute_tool("contract_test", {})
    assert result["success"] is True
    assert result["data"] == original
    assert LLMClientMixin._tool_result_success(result) is True
    assert payload == original


def test_real_handle_data_business_failure_and_nested_range_failure():
    for params in (
        {"handle_type": "invalid", "attributes": [], "list": []},
        {"handle_type": "range", "attributes": ["stock"], "list": [{"stock": 10}]},
    ):
        result = execute_tool("handle_data", params)
        assert result["success"] is False
        assert result["error"]


def test_nested_failure_keeps_structured_error_metadata(monkeypatch):
    error = {"field": "stock", "reason": "invalid"}
    payload = {"code": 200, "data": {
        "success": False, "error": error, "error_code": "INVALID_STOCK", "hint": "check stock",
    }}
    monkeypatch.setitem(SKILL_REGISTRY, "contract_test", {"run": lambda params: payload})
    result = execute_tool("contract_test", {})
    assert result["success"] is False
    assert result["error"] == error
    assert result["error_code"] == "INVALID_STOCK"
    assert result["hint"] == "check stock"
    assert "invalid" in format_tool_result("contract_test", result)


def test_failure_without_message_is_still_formattable(monkeypatch):
    monkeypatch.setitem(SKILL_REGISTRY, "contract_test", {"run": lambda params: {"success": False}})
    result = execute_tool("contract_test", {})
    assert result["success"] is False
    assert result["error"]
    assert "调用失败" in format_tool_result("contract_test", result)


def test_deferred_failure_does_not_emit_premature_end(monkeypatch):
    monkeypatch.setitem(SKILL_REGISTRY, "contract_test", {"run": lambda params: FAILURES[0]})
    events = []
    result = execute_tool("contract_test", {}, emit=events.append, defer_skill_end=True)
    assert result["success"] is False
    assert [e["type"] for e in events] == ["skill_start"]


@pytest.mark.parametrize("body", [
    {"success": False, "error": "query denied"},
    {"code": 200, "data": {"success": False, "error": "query denied"}},
])
def test_agent_real_query_wrapper_never_caches_failure_as_empty(lifecycle, monkeypatch, body):
    world = lifecycle()
    executor = Mock(wraps=execute_tool)
    monkeypatch.setattr("core.agent.tool_calls.execute_tool", executor)
    response = Mock(status_code=200, ok=True)
    response.json.return_value = body
    post = Mock(return_value=response)
    monkeypatch.setattr("skills.execute_sql.execute_sql.requests.post", post)
    params = {"sql": "SELECT stock FROM inventory"}
    world.complete.side_effect = [
        completion(None, [tool_call("q1", "query_data", params), tool_call("q2", "query_data", params)]),
        completion("查询失败，不能判定为空。"),
    ]
    run(world)
    assert executor.call_count == post.call_count == 2
    ends = [e for e in world.events if e["type"] == "skill_end"]
    assert len(ends) == 2 and all(e["success"] is False for e in ends)
    assert all(e["error_msg"] == "query denied" for e in ends)
    assert not any(e["type"] == "duplicate_call" for e in world.events)
    assert not any(k.startswith("R") for k in world.agent._result_cache)
    assert all(e["status"] == "failed" and not e["reusable"] for e in world.agent.evidence.records)
    replies = [m["content"] for m in world.agent.messages if m["role"] == "tool"]
    assert len(replies) == 2
    assert all("调用失败" in text and "query denied" in text for text in replies)
    assert all('"total_count": 0' not in text for text in replies)


def test_agent_real_query_wrapper_accepts_and_deduplicates_empty(lifecycle, monkeypatch):
    world = lifecycle()
    monkeypatch.setattr("core.agent.tool_calls.execute_tool", execute_tool)
    response = Mock(status_code=200, ok=True)
    response.json.return_value = {"code": 200, "data": []}
    post = Mock(return_value=response)
    monkeypatch.setattr("skills.execute_sql.execute_sql.requests.post", post)
    params = {"sql": "SELECT stock FROM inventory"}
    world.complete.side_effect = [
        completion(None, [tool_call("q1", "query_data", params), tool_call("q2", "query_data", params)]),
        completion("结果为空。"),
    ]
    run(world)
    post.assert_called_once()
    assert len([e for e in world.events if e["type"] == "duplicate_call"]) == 1
    ends = [e for e in world.events if e["type"] == "skill_end"]
    assert len(ends) == 1 and ends[0]["success"] is True
    # Existing contract: empty rows succeed but do not allocate a result handle.
    assert not any(k.startswith("R") for k in world.agent._result_cache)
    assert all(e["status"] == "success" for e in world.agent.evidence.records)
    replies = [m["content"] for m in world.agent.messages if m["role"] == "tool"]
    assert all('"data": []' in text and "调用失败" not in text for text in replies)


def test_agent_real_subtraction_dedup_preserves_operand_order(lifecycle, monkeypatch):
    world = lifecycle()
    executor = Mock(wraps=execute_tool)
    monkeypatch.setattr("core.agent.tool_calls.execute_tool", executor)
    params = {"handle_type": "subtract", "attributes": ["stock", "reserved"],
              "list": [{"stock": 10, "reserved": 3}]}
    reversed_params = {**params, "attributes": ["reserved", "stock"]}
    world.complete.side_effect = [
        completion(None, [tool_call("a", "handle_data", params),
                          tool_call("b", "handle_data", reversed_params),
                          tool_call("c", "handle_data", reversed_params)]),
        completion("正向为7，反向为-7。"),
    ]
    run(world)
    assert executor.call_count == 2
    replies = [m["content"] for m in world.agent.messages if m["role"] == "tool"]
    decoder = json.JSONDecoder()
    rows = [decoder.raw_decode(text)[0]["data"][0] for text in replies]
    assert rows[0]["stock_minus_reserved"] == 7
    assert rows[1]["reserved_minus_stock"] == -7
    assert rows[2] == rows[1]
    assert len([e for e in world.events if e["type"] == "duplicate_call"]) == 1