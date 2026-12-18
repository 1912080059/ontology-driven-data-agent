from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.agent.result_handles import ResultHandleMixin
from core.agent.tool_calls import ToolCallMixin
from core.agent.grounding import GroundingMixin


class ToolCallHarness(GroundingMixin, ToolCallMixin, ResultHandleMixin):
    def __init__(self) -> None:
        self._handle_seq = 0
        self._result_cache: dict[str, object] = {}
        self._last_sql = ""
        self.semantic_cache = Mock()
        self.semantic_cache.clear_session.return_value = 0
        self.plan_cache = Mock()

    @staticmethod
    def _tool_result_success(result: dict) -> bool:
        if "success" in result:
            return bool(result["success"])
        if isinstance(result.get("code"), int) and result["code"] >= 400:
            return False
        return not bool(result.get("error"))

    def _get_llm_config(self) -> dict:
        return {
            "handle_passing": {"enabled": True, "ttl_seconds": 30},
            "context_compaction": {"tool_result_preview_rows": 2},
        }


@pytest.fixture
def harness() -> ToolCallHarness:
    return ToolCallHarness()


def run_tool(
    harness: ToolCallHarness,
    *,
    func_name: str,
    params: dict,
    handle_error: str | None = None,
    is_duplicate: bool = False,
    call_results: dict[str, dict] | None = None,
    emitted: list[dict] | None = None,
):
    dedup_key = f"{func_name}::key"
    results = call_results if call_results is not None else {}
    events = emitted if emitted is not None else []
    outcome = harness._run_tool_call(
        func_name=func_name,
        params=params,
        handle_error=handle_error,
        is_duplicate=is_duplicate,
        dedup_key=dedup_key,
        call_results=results,
        request_id="request-1",
        emit=events.append,
    )
    return outcome, results, events, dedup_key


def test_handle_error_short_circuits_without_executing(
    monkeypatch, harness: ToolCallHarness
) -> None:
    monkeypatch.setattr(
        "core.agent.tool_calls.execute_tool",
        lambda *args, **kwargs: pytest.fail("tool must not execute"),
    )

    (result, duration, success, duplicate), results, events, _ = run_tool(
        harness,
        func_name="query_data",
        params={},
        handle_error="path expired",
    )

    assert result["error_code"] == "HANDLE_MISS"
    assert (duration, success, duplicate) == (0, False, False)
    assert results == {}
    assert events == []


def test_duplicate_read_reuses_existing_result_without_executing(
    monkeypatch, harness: ToolCallHarness
) -> None:
    cached = {"success": True, "data": {"items": [1]}}
    results = {"list_entities::key": cached}
    monkeypatch.setattr(
        "core.agent.tool_calls.execute_tool",
        lambda *args, **kwargs: pytest.fail("duplicate tool must not execute"),
    )

    outcome, _, events, _ = run_tool(
        harness,
        func_name="list_entities",
        params={},
        is_duplicate=True,
        call_results=results,
    )

    assert outcome == (cached, 0, True, True)
    assert events == [{"type": "duplicate_call", "tool": "list_entities"}]


def test_successful_read_is_cached_for_deduplication(
    monkeypatch, harness: ToolCallHarness
) -> None:
    calls: list[tuple] = []

    def fake_execute_tool(func_name: str, params: dict, **kwargs) -> dict:
        calls.append((func_name, params))
        return {"success": True, "duration_ms": 5, "data": ["企业"]}

    monkeypatch.setattr("core.agent.tool_calls.execute_tool", fake_execute_tool)

    outcome, results, events, dedup_key = run_tool(
        harness,
        func_name="list_entities",
        params={"limit": 10},
    )

    assert outcome[1:] == (5, True, False)
    assert calls == [("list_entities", {"limit": 10})]
    assert results[dedup_key] == outcome[0]
    assert events == []


def test_semantic_no_path_is_failed_cached_and_emitted_without_success(
    monkeypatch, harness: ToolCallHarness
) -> None:
    calls = 0

    def fake_execute_tool(*args, **kwargs) -> dict:
        nonlocal calls
        calls += 1
        return {
            "success": True,
            "duration_ms": 7,
            "data": {
                "code": 200,
                "data": {
                    "valid_paths": [],
                    "total_found": 0,
                    "decomposition_required": True,
                    "suggested_pairs": [["产品", "库存"], ["产品", "应收账款"]],
                    "note": "无法用一条连续路径连通所有节点",
                },
            },
        }

    monkeypatch.setattr("core.agent.tool_calls.execute_tool", fake_execute_tool)
    call_results: dict[str, dict] = {}
    emitted: list[dict] = []

    first, call_results, emitted, dedup_key = run_tool(
        harness,
        func_name="semantic_retrieval",
        params={"entities": ["产品", "库存", "应收账款"]},
        call_results=call_results,
        emitted=emitted,
    )
    second, _, emitted, _ = run_tool(
        harness,
        func_name="semantic_retrieval",
        params={"entities": ["产品", "库存", "应收账款"]},
        is_duplicate=True,
        call_results=call_results,
        emitted=emitted,
    )

    result, duration, success, duplicate = first
    assert (duration, success, duplicate) == (7, False, False)
    assert result["error_code"] == "SEMANTIC_NO_PATH"
    assert "suggested_pairs" in result["hint"]
    assert call_results[dedup_key] == result
    assert second == (result, 0, False, True)
    assert calls == 1
    assert emitted[0]["type"] == "skill_end"
    assert emitted[0]["success"] is False
    assert emitted[-1] == {"type": "duplicate_call", "tool": "semantic_retrieval"}


def test_semantic_no_path_skips_reflection_and_failure_counter() -> None:
    class EmptySemanticHarness(ToolCallHarness):
        def __init__(self) -> None:
            super().__init__()
            self.messages: list[dict] = []
            self.tool_results: list[str] = []

        @staticmethod
        def _build_global_reflection_prompt(turn: int) -> str:
            return ""

        @staticmethod
        def _parse_arguments(arguments: str) -> dict:
            return json.loads(arguments)

        @staticmethod
        def _tool_call_fingerprint(func_name: str, params: dict) -> str:
            return f"{func_name}::{json.dumps(params, sort_keys=True)}"

        @staticmethod
        def _expand_tool_handles(func_name, params, request_id):
            return params, None

        @staticmethod
        def _suspend_dangerous_write(*args, **kwargs):
            return None

        @staticmethod
        def _run_tool_call(*args, **kwargs):
            return (
                {
                    "success": False,
                    "error_code": "SEMANTIC_NO_PATH",
                    "error": "无法连通",
                    "hint": "请按 suggested_pairs 分别检索",
                    "expected_empty": True,
                },
                4,
                False,
                False,
            )

        @staticmethod
        def _after_tool_call(*args, **kwargs) -> None:
            return None

        @staticmethod
        def _reflect_tool_error(*args, **kwargs) -> None:
            pytest.fail("expected semantic empty result must not trigger reflection")

        @staticmethod
        def _build_tool_result_message(
            func_name: str,
            result: dict,
            extra_hint: str | None = None,
            global_reflection: str = "",
        ) -> str:
            return f"{result['error']}\n{result['hint']}"

        def _append_tool_result(
            self, tool_call_id: str, func_name: str, content: str
        ) -> None:
            self.tool_results.append(content)

    call = SimpleNamespace(
        id="call-1",
        function=SimpleNamespace(
            name="semantic_retrieval",
            arguments='{"entities": ["产品", "库存", "应收账款"]}',
        ),
    )
    harness = EmptySemanticHarness()
    error_history = {
        'semantic_retrieval::{"entities": ["产品", "库存", "应收账款"]}': 1
    }

    answer = harness._execute_tool_calls(
        tool_calls=[call],
        display_turn=1,
        user_question="综合分析",
        session_id="session-1",
        request_id="request-1",
        call_results={},
        error_history=error_history,
        emit=lambda event: None,
        emit_summary=lambda *args, **kwargs: None,
        trace=SimpleNamespace(),
    )

    assert answer is None
    assert error_history == {}
    assert harness.messages == []
    assert harness.tool_results == ["无法连通\n请按 suggested_pairs 分别检索"]


def test_successful_write_is_never_added_to_deduplication_cache(
    monkeypatch, harness: ToolCallHarness
) -> None:
    monkeypatch.setattr(
        "core.agent.tool_calls.execute_tool",
        lambda *args, **kwargs: {"success": True, "duration_ms": 6},
    )

    outcome, results, _, _ = run_tool(
        harness,
        func_name="func_execute",
        params={"FuncParams": {"__action_type__": "add"}},
    )

    assert outcome[1:] == (6, True, False)
    assert results == {}


def test_query_data_registers_full_result_and_emits_deferred_end(
    monkeypatch, harness: ToolCallHarness
) -> None:
    rows = [{"id": 1}, {"id": 2}, {"id": 3}]
    sql = "SELECT * FROM enterprise"
    monkeypatch.setattr(
        "core.agent.tool_calls.execute_tool",
        lambda *args, **kwargs: {
            "success": True,
            "duration_ms": 8,
            "data": {"data": rows, "sql": sql},
        },
    )

    (result, duration, success, duplicate), results, events, dedup_key = run_tool(
        harness,
        func_name="query_data",
        params={"path_id": "P1", "output": ["企业.name"]},
    )

    assert (duration, success, duplicate) == (8, True, False)
    assert result["data"]["data"] == rows[:2]
    assert result["data"]["total_count"] == 3
    assert harness._cache_get(result["data"]["result_id"]) == rows
    assert harness._last_sql == sql
    assert results[dedup_key] == result
    assert events[-1]["type"] == "skill_end"
    assert events[-1]["success"] is True


@pytest.mark.parametrize("result, expected", [
    ({"success": True, "data": {"data": [], "total_count": 0}}, True),
    ({"success": True, "data": {"data": [{"id": 1}], "total_count": 1}}, False),
    ({"success": False, "data": {"data": [], "total_count": 0}}, False),
    ({"success": True, "data": {"truncated": True}}, False),
])
def test_empty_query_result_requires_explicit_successful_zero_rows(
    harness: ToolCallHarness, result: dict, expected: bool
) -> None:
    assert harness._is_empty_query_result(result) is expected


@pytest.mark.parametrize("params, expected", [
    ({"where": [{"key": "法人.name", "operator": "=", "value": "张三"}]}, True),
    ({"where": [{"key": "企业.id", "operator": "eq", "value": "c001"}]}, True),
    ({"where": [{"key": "法人.name", "operator": "like", "value": "%张三%"}]}, False),
    ({"where": [{"key": "销售订单.status", "operator": "=", "value": "已发货"}]}, False),
])
def test_exact_identity_filter_detection(
    harness: ToolCallHarness, params: dict, expected: bool
) -> None:
    assert harness._has_exact_identity_filter(params) is expected


def test_query_data_failure_invalidates_upstream_dedup(
    monkeypatch, harness: ToolCallHarness
) -> None:
    upstream = {"success": True, "data": {"data": {"path_id": "P1"}}}
    unrelated = {"success": True, "data": {"data": {"path_id": "P2"}}}
    results = {
        "semantic_retrieval::a": upstream,
        "semantic_retrieval::b": unrelated,
    }
    monkeypatch.setattr(
        "core.agent.tool_calls.execute_tool",
        lambda *args, **kwargs: {
            "success": False,
            "duration_ms": 3,
            "error": "字段 企业.nmae 不存在",
        },
    )

    run_tool(
        harness,
        func_name="query_data",
        params={"path_id": "P1", "output": ["企业.nmae"]},
        call_results=results,
    )

    assert "semantic_retrieval::a" not in results
    assert "semantic_retrieval::b" in results


def test_repeated_identical_failures_inject_stop_retry_hint() -> None:
    class RepeatedFailureHarness(ToolCallHarness):
        def __init__(self) -> None:
            super().__init__()
            self.messages: list[dict] = []
            self.tool_results: list[str] = []

        @staticmethod
        def _build_global_reflection_prompt(turn: int) -> str:
            return ""

        @staticmethod
        def _parse_arguments(arguments: str) -> dict:
            return json.loads(arguments)

        @staticmethod
        def _tool_call_fingerprint(func_name: str, params: dict) -> str:
            return f"{func_name}::{json.dumps(params, sort_keys=True)}"

        @staticmethod
        def _expand_tool_handles(func_name, params, request_id):
            return params, None

        @staticmethod
        def _suspend_dangerous_write(*args, **kwargs):
            return None

        @staticmethod
        def _run_tool_call(*args, **kwargs):
            return (
                {"success": False, "error": "backend unavailable"},
                4,
                False,
                False,
            )

        @staticmethod
        def _after_tool_call(*args, **kwargs) -> None:
            return None

        @staticmethod
        def _reflect_tool_error(*args, **kwargs) -> None:
            return None

        @staticmethod
        def _build_tool_result_message(
            func_name: str,
            result: dict,
            extra_hint: str | None = None,
            global_reflection: str = "",
        ) -> str:
            return f"{result['error']}{extra_hint or ''}"

        def _append_tool_result(
            self, tool_call_id: str, func_name: str, content: str
        ) -> None:
            self.tool_results.append(content)

    def tool_call(call_id: str):
        return SimpleNamespace(
            id=call_id,
            function=SimpleNamespace(
                name="list_entities",
                arguments='{"limit": 10}',
            ),
        )

    harness = RepeatedFailureHarness()
    error_history: dict[str, int] = {}

    answer = harness._execute_tool_calls(
        tool_calls=[tool_call("call-1"), tool_call("call-2")],
        display_turn=1,
        user_question="查询企业",
        session_id="session-1",
        request_id="request-1",
        call_results={},
        error_history=error_history,
        emit=lambda event: None,
        emit_summary=lambda *args, **kwargs: None,
        trace=SimpleNamespace(),
    )

    assert answer is None
    assert error_history['list_entities::{"limit": 10}'] == 2
    assert len(harness.tool_results) == 2
    assert "连续失败" not in harness.tool_results[0]
    assert "已用相同参数连续失败 2 次" in harness.tool_results[1]
    assert "不要再用相同参数重试" in harness.tool_results[1]
