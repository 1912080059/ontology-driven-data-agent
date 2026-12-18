from __future__ import annotations

import pytest

from core.agent.write_policy import (
    classify_write_danger,
    is_write_tool,
    validate_write_intent,
)
from core.runtime.budget import TokenBudget
from core.runtime.exceptions import LLMError
from core.runtime.model_fallback import build_model_chain, should_fallback


@pytest.mark.parametrize(
    ("func_name", "params", "is_write", "danger"),
    [
        ("semantic_retrieval", {}, False, None),
        ("query_data", {"sql": "SELECT * FROM enterprise"}, False, None),
        ("query_data", {"sql": " INSERT INTO enterprise VALUES (1)"}, True, "low"),
        ("query_data", {"sql": "UPDATE enterprise SET name='x'"}, True, "high"),
        ("query_data", {"sql": "delete from enterprise"}, True, "high"),
        ("func_execute", {"action_id": "__auto__", "FuncParams": {"__action_type__": "add"}}, True, "low"),
        ("func_execute", {"action_id": "__auto__", "FuncParams": {"__action_type__": "update"}}, True, "high"),
        ("func_execute", {"FuncParams": {}}, True, "high"),
        ("add_action", {}, True, "low"),
    ],
)
def test_write_tools_and_danger_levels(
    func_name: str,
    params: dict,
    is_write: bool,
    danger: str | None,
) -> None:
    assert is_write_tool(func_name, params) is is_write
    assert classify_write_danger(func_name, params) == danger


def test_registered_action_danger_ignores_model_supplied_fake_type() -> None:
    params = {
        "action_id": "d8akemfs4dvhfhl3jms03",  # ontology: delete enterprise
        "FuncParams": {"__action_type__": "add", "id": "ENT-1"},
    }
    assert classify_write_danger("func_execute", params) == "high"


def test_server_write_intent_guard_rejects_read_mismatch_and_missing_precondition() -> None:
    add = {"action_id": "__auto__", "FuncParams": {"__action_type__": "add"}}
    delete = {"action_id": "__auto__", "FuncParams": {"__action_type__": "delete"}}

    assert validate_write_intent("查询企业列表", "func_execute", add)
    assert validate_write_intent("新增企业 A", "func_execute", delete)
    assert validate_write_intent(
        "如果不存在未完成订单就删除企业 A", "func_execute", delete,
    )
    assert validate_write_intent(
        "如果不存在未完成订单就删除企业 A", "func_execute",
        {**delete, "precondition": {"sql": "SELECT 1", "expect": "empty"}},
    ) is None


def test_model_chain_inherits_primary_settings_and_overrides_fallback() -> None:
    chain = build_model_chain(
        {
            "provider": "openai",
            "api_mode": "responses",
            "base_url": "https://primary.example/v1",
            "api_key": "primary-key",
            "model": "primary-model",
            "timeout": 20,
            "models": {
                "fallbacks": [
                    {
                        "base_url": "https://fallback.example/v1",
                        "api_key": "fallback-key",
                        "model": "fallback-model",
                    }
                ]
            },
        }
    )

    assert len(chain) == 2
    assert chain[0]["model"] == "primary-model"
    assert chain[1]["model"] == "fallback-model"
    assert chain[1]["timeout"] == 20
    assert chain[1]["api_mode"] == "responses"
    assert chain[1]["base_url"] == "https://fallback.example/v1"


@pytest.mark.parametrize(
    ("code", "remaining", "expected"),
    [
        ("LLM_TIMEOUT", [{"model": "backup"}], True),
        ("LLM_RATE_LIMIT", [{"model": "backup"}], True),
        ("LLM_MODEL_UNAVAILABLE", [{"model": "backup"}], True),
        ("LLM_SERVER_ERROR", [{"model": "backup"}], True),
        ("LLM_BAD_REQUEST", [{"model": "backup"}], False),
        ("LLM_TIMEOUT", [], False),
    ],
)
def test_fallback_policy_by_error_code(
    code: str, remaining: list[dict], expected: bool
) -> None:
    error = LLMError(code=code, message="failure")

    assert should_fallback(error, {"api_key": "same", "base_url": "same"}, remaining) is expected


def test_auth_error_falls_back_only_to_different_credentials_or_endpoint() -> None:
    error = LLMError(code="LLM_AUTH", message="unauthorized")
    current = {"api_key": "key-a", "base_url": "https://a.example/v1"}

    assert not should_fallback(
        error,
        current,
        [{"api_key": "key-a", "base_url": "https://a.example/v1"}],
    )
    assert should_fallback(
        error,
        current,
        [{"api_key": "key-b", "base_url": "https://a.example/v1"}],
    )
    assert should_fallback(
        error,
        current,
        [{"api_key": "key-a", "base_url": "https://b.example/v1"}],
    )


@pytest.mark.parametrize(
    ("tokens", "model", "status", "result_model"),
    [
        (99, "primary", "ok", "primary"),
        (100, "primary", "warning", "primary"),
        (200, "primary", "downgraded", "fallback"),
        (300, "primary", "blocked", "primary"),
    ],
)
def test_token_budget_boundaries(
    tokens: int,
    model: str,
    status: str,
    result_model: str,
) -> None:
    budget = TokenBudget(
        {
            "soft_limit": 100,
            "hard_limit": 200,
            "max_limit": 300,
            "fallback_model": "fallback",
        },
        total_tokens=tokens,
    )

    result = budget.check(model)

    assert result.status == status
    assert result.model == result_model


def test_token_budget_warns_once_and_discounts_cache_hits() -> None:
    budget = TokenBudget(
        {
            "soft_limit": 100,
            "hard_limit": 200,
            "max_limit": 300,
            "cache_hit_discount": 0.1,
            "warn_once_per_session": True,
        },
        total_tokens=100,
    )

    assert budget.check("primary").status == "warning"
    assert budget.check("primary").status == "ok"
    assert budget.add_usage({"total_tokens": 100, "cache_hit_tokens": 80}) == 28
    assert budget.total_tokens == 128
