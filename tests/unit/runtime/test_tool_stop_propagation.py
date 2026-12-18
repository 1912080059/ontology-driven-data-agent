import pytest

from core.runtime.execution import ExecutionStopped
from core.tools import tool_executor


@pytest.mark.parametrize("code", [
    "REQUEST_CANCELLED", "DEADLINE_EXCEEDED", "TOOL_BUDGET_EXCEEDED",
])
def test_executor_preserves_request_stop_instead_of_retry_hint(monkeypatch, code):
    stopped = ExecutionStopped(code, detail={"phase": "mcp.before_call"})

    def run(params):
        raise stopped

    monkeypatch.setitem(tool_executor.SKILL_REGISTRY, "offline_stopped", {"run": run})
    monkeypatch.setattr(tool_executor, "get_skill_prompt", lambda name: pytest.fail("stop must not invite retry"))
    events = []
    with pytest.raises(ExecutionStopped) as error:
        tool_executor.execute_tool("offline_stopped", {}, emit=events.append)
    assert error.value is stopped
    assert error.value.code == code
    assert not any(event.get("error_code") == "TOOL_EXECUTION" for event in events)