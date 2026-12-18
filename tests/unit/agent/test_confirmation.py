from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from core.agent.confirmation import ConfirmationMixin
from core.agent.grounding import GroundingMixin


@dataclass
class FakeSemanticCache:
    cleared_sessions: list[str] = field(default_factory=list)

    def clear_session(self, session_id: str) -> int:
        self.cleared_sessions.append(session_id)
        return 2


@dataclass
class FakePlanCache:
    invalidated_scopes: list[str] = field(default_factory=list)

    def invalidate_scope(self, session_id: str) -> int:
        self.invalidated_scopes.append(session_id)
        return 1


@dataclass
class FakeTrace:
    tools: list[dict] = field(default_factory=list)
    user_inputs: int = 0

    def record_tool(self, **kwargs) -> None:
        self.tools.append(kwargs)

    def record_write_denied(self, **kwargs) -> None:
        raise AssertionError("unexpected write denial")

    def record_user_input(self) -> None:
        self.user_inputs += 1


class DisabledReflector:
    def can_reflect(self) -> bool:
        return False


class ConfirmationHarness(GroundingMixin, ConfirmationMixin):
    def __init__(self, expires_at: float = 2_000.0) -> None:
        self.pending_action = {
            "token": "valid-token",
            "func_name": "func_execute",
            "params": {"action_id": "__auto__", "FuncParams": {"__action_type__": "update", "id": 1}},
            "plan": "修改企业",
            "question": "修改企业名称",
            "expires_at": expires_at,
        }
        self.messages: list[dict] = []
        self.semantic_cache = FakeSemanticCache()
        self.plan_cache = FakePlanCache()
        self.reflector = DisabledReflector()
        self.client = None
        self.model = "test-model"

    @staticmethod
    def _tool_result_success(result: dict) -> bool:
        return bool(result.get("success"))

    @staticmethod
    def _build_tool_result_message(func_name: str, result: dict) -> str:
        return f"{func_name}: {result['success']}"


@pytest.fixture
def emitted() -> list[dict]:
    return []


def test_valid_confirmation_executes_once_and_invalidates_caches(
    monkeypatch, emitted: list[dict]
) -> None:
    harness = ConfirmationHarness()
    trace = FakeTrace()
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr("core.agent.confirmation.time.time", lambda: 1_000.0)

    def fake_execute_tool(func_name: str, params: dict, emit) -> dict:
        calls.append((func_name, params))
        return {"success": True, "duration_ms": 7, "data": {"updated": 1}}

    monkeypatch.setattr("core.agent.confirmation.execute_tool", fake_execute_tool)

    resumed = harness._resume_pending_action(
        user_question="确认",
        confirm_token="valid-token",
        session_id="session-1",
        request_id="request-1",
        emit=emitted.append,
        trace=trace,
    )

    assert resumed is True
    assert harness.pending_action is None
    assert len(calls) == 1
    assert calls[0][0] == "func_execute"
    assert harness.semantic_cache.cleared_sessions == ["session-1"]
    assert harness.plan_cache.invalidated_scopes == ["session-1"]
    assert emitted == [
        {"type": "cache_invalidate", "tool": "func_execute", "cleared": 2}
    ]
    assert trace.tools[0]["success"] is True
    assert trace.user_inputs == 1
    assert "用户已确认执行高危写操作" in harness.messages[-1]["content"]


def test_invalid_confirmation_rejects_without_executing(
    monkeypatch, emitted: list[dict]
) -> None:
    harness = ConfirmationHarness()
    trace = FakeTrace()
    monkeypatch.setattr("core.agent.confirmation.time.time", lambda: 1_000.0)
    monkeypatch.setattr(
        "core.agent.confirmation.execute_tool",
        lambda *args, **kwargs: pytest.fail("write tool must not execute"),
    )

    resumed = harness._resume_pending_action(
        user_question="取消",
        confirm_token="wrong-token",
        session_id="session-1",
        request_id="request-1",
        emit=emitted.append,
        trace=trace,
    )

    assert resumed is False
    assert harness.pending_action is None
    assert emitted == [{"type": "confirmation_rejected"}]
    assert harness.semantic_cache.cleared_sessions == []
    assert harness.plan_cache.invalidated_scopes == []
    assert "已取消执行" in harness.messages[-1]["content"]


def test_expired_confirmation_cancels_without_executing(
    monkeypatch, emitted: list[dict]
) -> None:
    harness = ConfirmationHarness(expires_at=999.0)
    trace = FakeTrace()
    monkeypatch.setattr("core.agent.confirmation.time.time", lambda: 1_000.0)
    monkeypatch.setattr(
        "core.agent.confirmation.execute_tool",
        lambda *args, **kwargs: pytest.fail("expired write tool must not execute"),
    )

    resumed = harness._resume_pending_action(
        user_question="确认",
        confirm_token="valid-token",
        session_id="session-1",
        request_id="request-1",
        emit=emitted.append,
        trace=trace,
    )

    assert resumed is False
    assert harness.pending_action is None
    assert emitted == [{"type": "confirmation_expired"}]
    assert "确认已过期" in harness.messages[-1]["content"]


def test_failed_write_invalidates_caches_before_dispatch(
    monkeypatch, emitted: list[dict]
) -> None:
    harness = ConfirmationHarness()
    trace = FakeTrace()
    monkeypatch.setattr("core.agent.confirmation.time.time", lambda: 1_000.0)
    monkeypatch.setattr(
        "core.agent.confirmation.execute_tool",
        lambda *args, **kwargs: {
            "success": False,
            "duration_ms": 3,
            "error_code": "WRITE_FAILED",
            "error": "failed",
        },
    )

    resumed = harness._resume_pending_action(
        user_question="确认",
        confirm_token="valid-token",
        session_id="session-1",
        request_id="request-1",
        emit=emitted.append,
        trace=trace,
    )

    assert resumed is True
    assert harness.semantic_cache.cleared_sessions == ["session-1"]
    assert harness.plan_cache.invalidated_scopes == ["session-1"]
    assert emitted == [{"type": "cache_invalidate", "tool": "func_execute", "cleared": 2}]
    assert harness.evidence.records[-1]["status"] == "unknown"
    assert trace.tools[0]["success"] is False
    assert trace.tools[0]["error_code"] == "WRITE_FAILED"
