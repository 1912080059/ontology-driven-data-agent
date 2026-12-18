from __future__ import annotations

from copy import deepcopy

import pytest

from core.agent.result_handles import ResultHandleMixin


class ResultHandleHarness(ResultHandleMixin):
    def __init__(self, config: dict | None = None) -> None:
        self._handle_seq = 0
        self._result_cache: dict[str, object] = {}
        self._config = config or {
            "handle_passing": {
                "enabled": True,
                "ttl_seconds": 30,
                "summary_mode": "slim",
            },
            "context_compaction": {"tool_result_preview_rows": 2},
        }

    def _get_llm_config(self) -> dict:
        return self._config


@pytest.fixture
def harness() -> ResultHandleHarness:
    return ResultHandleHarness()


def test_cache_entry_is_removed_after_ttl(monkeypatch, harness: ResultHandleHarness) -> None:
    now = 1_000.0
    monkeypatch.setattr("core.agent.result_handles.time.time", lambda: now)
    harness._cache_put("P1", [{"nodes": []}])

    assert harness._cache_get("P1") == [{"nodes": []}]

    now = 1_031.0
    assert harness._cache_get("P1") is None
    assert "P1" not in harness._result_cache
    assert "P1" not in harness._handle_expiry


def test_query_data_path_handle_expands_without_mutating_input(
    harness: ResultHandleHarness,
) -> None:
    valid_paths = [{"nodes": [{"name": "企业"}]}]
    harness._cache_put("P1", valid_paths)
    params = {"path_id": "P1", "question": "查询企业"}
    original = deepcopy(params)

    expanded, error = harness._expand_handles("query_data", params)

    assert error is None
    assert expanded == {
        "path_id": "P1",
        "question": "查询企业",
        "valid_paths": valid_paths,
    }
    assert params == original


def test_missing_path_handle_returns_actionable_error(
    harness: ResultHandleHarness,
) -> None:
    expanded, error = harness._expand_handles(
        "query_data", {"path_id": "P404"}
    )

    assert expanded == {"path_id": "P404"}
    assert error is not None
    assert 'path_id="P404"' in error
    assert "重新调用 semantic_retrieval" in error


def test_sql_result_keeps_full_rows_in_cache_and_returns_preview(
    harness: ResultHandleHarness,
) -> None:
    rows = [{"id": 1}, {"id": 2}, {"id": 3}]

    result = harness._register_sql_result(
        {"success": True, "data": {"data": rows, "duration_ms": 4}}
    )

    view = result["data"]
    assert view["data"] == rows[:2]
    assert view["total_count"] == 3
    assert view["result_id"] == "R1"
    assert harness._cache_get("R1") == rows
    assert "前 2 行预览" in view["note"]


def test_semantic_paths_build_stable_duplicate_node_references(
    harness: ResultHandleHarness,
) -> None:
    paths = [
        {
            "nodes": [
                {
                    "name": "企业",
                    "properties": [
                        {"field": "id", "comment": "企业ID", "type": "integer"},
                        {"field": "id", "comment": "企业ID", "type": "integer"},
                    ],
                },
                {
                    "name": "企业",
                    "properties": [{"field": "name", "comment": "名称"}],
                },
                "invalid-node",
            ]
        }
    ]

    result = harness._register_semantic_paths(
        {"success": True, "data": {"data": {"valid_paths": paths}}}
    )

    payload = result["data"]["data"]
    assert payload["path_id"] == "P1"
    assert payload["path_count"] == 1
    assert payload["entities"] == ["企业"]
    assert payload["field_index"] == {
        "企业1": {"id": "企业ID"},
        "企业2": {"name": "名称"},
    }
    assert payload["valid_paths"] == []
    assert harness._cache_get("P1") == paths


@pytest.mark.parametrize(
    ("params", "success", "expected"),
    [
        ({"path_id": "P1"}, True, "valid_paths"),
        ({"path_id": "P1", "node": "企业"}, True, "nodes"),
        ({"path_id": "P1", "node": "订单"}, False, "error"),
        ({"path_id": "P404"}, False, "error_code"),
    ],
)
def test_inspect_paths_covers_full_filter_and_missing_branches(
    harness: ResultHandleHarness,
    params: dict,
    success: bool,
    expected: str,
) -> None:
    harness._cache_put(
        "P1",
        [{"nodes": [{"name": "企业", "properties": [{"field": "id"}]}]}],
    )

    result = harness._run_inspect_paths(params)

    assert result["success"] is success
    assert expected in (result.get("data") or result)