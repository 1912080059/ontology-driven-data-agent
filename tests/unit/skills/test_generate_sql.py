"""Condition normalization must not silently change the requested predicate."""
from copy import deepcopy
from unittest.mock import Mock

import pytest

from core.tools.tool_executor import execute_tool
from skills.generate_sql.generate_sql import GenerateSqlSkill
from skills.registry import _WHERE_ITEM_SCHEMA


@pytest.mark.parametrize("operator", [">=", "<=", "!=", "in", "between", "", None, "not-an-op"])
def test_unsupported_operator_is_rejected_before_http(monkeypatch, operator):
    post = Mock(side_effect=AssertionError("invalid condition must not reach HTTP"))
    monkeypatch.setattr("skills.generate_sql.generate_sql.requests.post", post)
    params = {"valid_paths": [{"nodes": []}],
              "where": [{"key": "inventory.stock", "operator": operator, "value": 100}]}
    original = deepcopy(params)
    with pytest.raises(ValueError, match="operator"):
        GenerateSqlSkill.run(params)
    post.assert_not_called()
    assert params == original


@pytest.mark.parametrize("operator", _WHERE_ITEM_SCHEMA["properties"]["operator"]["enum"])
def test_registry_supported_operator_preserves_predicate(monkeypatch, operator):
    response = Mock(ok=True)
    response.json.return_value = {"code": 200, "sql": "SELECT stock FROM inventory"}
    post = Mock(return_value=response)
    monkeypatch.setattr("skills.generate_sql.generate_sql.requests.post", post)
    condition = {"key": "inventory.stock", "operator": operator, "value": 100}
    GenerateSqlSkill.run({"valid_paths": [{"nodes": []}], "where": [condition]})
    assert post.call_args.kwargs["json"]["where"] == [condition]


def test_default_and_case_normalization_remain_compatible():
    where = [{"key": "name", "value": "A"}, {"key": "name", "operator": " LIKE ", "value": "A%"}]
    original = deepcopy(where)
    normalized = GenerateSqlSkill._normalize_where(where)
    assert [item["operator"] for item in normalized] == ["=", "like"]
    assert [item["value"] for item in normalized] == ["A", "A%"]
    assert where == original


def test_greater_equal_through_real_query_executor_is_error_not_equality(monkeypatch):
    post = Mock(side_effect=AssertionError("invalid condition must not reach HTTP"))
    monkeypatch.setattr("skills.generate_sql.generate_sql.requests.post", post)
    result = execute_tool("query_data", {
        "valid_paths": [{"nodes": []}],
        "where": [{"key": "inventory.stock", "operator": ">=", "value": 100}],
    })
    assert result["success"] is False
    assert "operator" in result["error"] and ">=" in result["error"]
    assert result["error_code"] == "TOOL_EXECUTION"
    post.assert_not_called()