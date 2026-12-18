"""MCP 生命周期回归：只用假模块、协程和同步事件，不启动 MCP 服务。"""
from __future__ import annotations

import asyncio
import inspect
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from contextvars import ContextVar
from types import ModuleType, SimpleNamespace

import pytest

from core.runtime.execution import (
    ExecutionControl,
    ExecutionStopped,
    activate,
    get_execution_control,
    tool_operation,
)
from core.tools import mcp_client as client


@pytest.fixture
def pool(monkeypatch):
    # 仅关闭本测试拥有的线程池，绝不 shutdown 产品的共享 executor。
    with ThreadPoolExecutor(max_workers=1) as executor:
        monkeypatch.setattr(client, "_executor", executor)
        yield executor


@pytest.fixture
def fake_mcp(monkeypatch):
    state = SimpleNamespace(events=[], hooks={}, result={"structuredContent": {"written": True}})

    async def phase(name):
        state.events.append(name)
        hook = state.hooks.get(name)
        if hook is not None:
            await hook()

    @asynccontextmanager
    async def transport(params):
        state.params = params
        try:
            await phase("transport.enter")
            yield object(), object()
        finally:
            await phase("transport.cleanup")
            # 真实异步清理，不只是同步 finally 标记。
            loop = asyncio.get_running_loop()
            done = loop.create_future()
            loop.call_soon(done.set_result, None)
            await done
            state.events.append("transport.closed")

    class Session:
        def __init__(self, read, write):
            pass

        async def __aenter__(self):
            await phase("session.enter")
            return self

        async def __aexit__(self, *exc):
            await phase("session.cleanup")
            loop = asyncio.get_running_loop()
            done = loop.create_future()
            loop.call_soon(done.set_result, None)
            await done
            state.events.append("session.closed")

        async def initialize(self):
            await phase("initialize")

        async def list_tools(self):
            await phase("list")
            return {"tools": [{"name": "example", "inputSchema": {"type": "object"}}]}

        async def call_tool(self, name, params):
            state.call = (name, params)
            await phase("call")
            return state.result

    # 覆盖整个导入链：即使环境没装 mcp，也无需网络/服务/子进程。
    mcp = ModuleType("mcp")
    stdio = ModuleType("mcp.client.stdio")
    monkeypatch.setattr(mcp, "ClientSession", Session, raising=False)
    monkeypatch.setattr(mcp, "StdioServerParameters", SimpleNamespace, raising=False)
    monkeypatch.setattr(stdio, "stdio_client", transport, raising=False)
    monkeypatch.setitem(sys.modules, "mcp", mcp)
    monkeypatch.setitem(sys.modules, "mcp.client", ModuleType("mcp.client"))
    monkeypatch.setitem(sys.modules, "mcp.client.stdio", stdio)
    monkeypatch.setattr(client, "get_llm_config", lambda: {"mcp": {"timeout": 30}})
    return state


def invoke(kind):
    if kind == "list":
        return client.get_mcp_tools_list()
    return client.call_mcp_tool("func_execute", {"id": 7})


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), -float("inf"), 10**400])
def test_timeout_rejects_non_positive_or_non_finite(monkeypatch, value):
    monkeypatch.setattr(client, "get_llm_config", lambda: {"mcp": {"timeout": value}})
    with pytest.raises(ValueError, match="positive finite"):
        client._get_mcp_cfg()


@pytest.mark.parametrize("value", [True, False, None, "30", "bad", [], {}])
def test_timeout_requires_a_number(monkeypatch, value):
    monkeypatch.setattr(client, "get_llm_config", lambda: {"mcp": {"timeout": value}})
    with pytest.raises(TypeError, match="positive finite"):
        client._get_mcp_cfg()


@pytest.mark.parametrize("value", [0.001, 1, 30.5, 1e308])
def test_timeout_preserves_positive_fractions(monkeypatch, value):
    monkeypatch.setattr(client, "get_llm_config", lambda: {"mcp": {"timeout": value}})
    assert client._get_mcp_cfg()["timeout_sec"] == value


def test_default_config_and_disabled_backend_remain_compatible(monkeypatch):
    monkeypatch.setattr(client, "get_llm_config", lambda: {})
    assert client._get_mcp_cfg() == {
        "command": "python", "args": [], "env": None, "timeout_sec": 30.0,
    }
    assert not client.is_mcp_enabled()


@pytest.mark.parametrize("kind", ["list", "call"])
@pytest.mark.parametrize("phase", ["transport.enter", "session.enter", "initialize", "dispatch"])
def test_configured_timeout_covers_connection_initialize_and_dispatch(
    monkeypatch, pool, fake_mcp, kind, phase,
):
    monkeypatch.setattr(client, "get_llm_config", lambda: {"mcp": {"timeout": 0.125}})
    real_timeout = asyncio.timeout
    scopes = []

    def controlled_timeout(delay):
        assert delay == 0.125  # 验证配置真正传入，而非写死 30/120 或 int 截断。
        scope = real_timeout(delay)
        scopes.append(scope)
        return scope

    async def expire():
        # 用事件循环的 deadline 驱动真实 asyncio.timeout，无需 sleep/竞态计时。
        scopes[-1].reschedule(asyncio.get_running_loop().time())
        await asyncio.get_running_loop().create_future()

    monkeypatch.setattr(client.asyncio, "timeout", controlled_timeout)
    fake_mcp.hooks[kind if phase == "dispatch" else phase] = expire
    with pytest.raises(TimeoutError):
        invoke(kind)
    assert len(scopes) == 1
    assert scopes[0].expired()
    assert fake_mcp.events[-1] == "transport.closed"
    if phase in ("initialize", "dispatch"):
        assert fake_mcp.events[-4:] == [
            "session.cleanup", "session.closed", "transport.cleanup", "transport.closed",
        ]
    assert fake_mcp.events.count(kind) == (1 if phase == "dispatch" else 0)
    assert pool.submit(lambda: "still usable").result(timeout=5) == "still usable"


def test_timeout_waits_for_cleanup_before_releasing_in_flight(monkeypatch, pool, fake_mcp):
    monkeypatch.setattr(client, "get_llm_config", lambda: {"mcp": {"timeout": 0.01}})
    cleanup_started = threading.Event()
    gate = {}
    control = ExecutionControl(timeout_seconds=60)

    async def blocked_call():
        await asyncio.get_running_loop().create_future()

    async def blocked_cleanup():
        gate["loop"] = asyncio.get_running_loop()
        gate["future"] = gate["loop"].create_future()
        cleanup_started.set()
        await gate["future"]

    def caller():
        with activate(control), tool_operation("func_execute", is_write=True):
            return invoke("call")

    fake_mcp.hooks["call"] = blocked_call
    fake_mcp.hooks["transport.cleanup"] = blocked_cleanup
    with ThreadPoolExecutor(max_workers=1) as callers:
        result = callers.submit(caller)
        try:
            assert cleanup_started.wait(5)
            control.cancel()
            assert not result.done()
            assert control.snapshot()["in_flight"]["is_write"] is True
        finally:
            if cleanup_started.is_set():
                gate["loop"].call_soon_threadsafe(gate["future"].set_result, None)
        with pytest.raises(TimeoutError):
            result.result(timeout=5)
    assert control.snapshot()["in_flight"] is None
    assert fake_mcp.events[-1] == "transport.closed"
    assert fake_mcp.events.count("call") == 1  # 未知写入绝不能自动重试。


def test_future_wait_has_no_outer_timeout(monkeypatch, pool):
    class JoinedFuture:
        def __init__(self, future):
            self.future = future

        def result(self, *args, **kwargs):
            assert args == () and kwargs == {}
            return self.future.result()

    class Executor:
        def submit(self, fn, *args):
            return JoinedFuture(pool.submit(fn, *args))

    monkeypatch.setattr(client, "_executor", Executor())

    async def answer():
        return 42

    assert client._run_async(answer()) == 42


def test_context_propagates_and_does_not_leak_between_worker_calls(pool):
    marker = ContextVar("mcp_test_marker", default="unset")
    control = ExecutionControl(timeout_seconds=60)
    caller_thread = threading.get_ident()

    async def observe():
        result = (marker.get(), get_execution_control(), threading.get_ident())
        marker.set("worker-only")
        return result

    token = marker.set("request")
    try:
        with activate(control):
            value, actual_control, worker_thread = client._run_async(observe())
        assert (value, actual_control) == ("request", control)
        assert worker_thread != caller_thread
        assert marker.get() == "request"
    finally:
        marker.reset(token)
    value, actual_control, _ = client._run_async(observe())
    assert (value, actual_control) == ("unset", None)


@pytest.mark.parametrize("kind", ["list", "call"])
def test_cancelled_queue_never_dispatches(monkeypatch, pool, fake_mcp, kind):
    release = threading.Event()
    occupied = threading.Event()
    submitted = threading.Event()
    control = ExecutionControl(timeout_seconds=60)

    def occupy():
        occupied.set()
        assert release.wait(5)

    blocker = pool.submit(occupy)
    original_submit = pool.submit

    def submit(*args, **kwargs):
        future = original_submit(*args, **kwargs)
        submitted.set()
        return future

    monkeypatch.setattr(pool, "submit", submit)

    def caller():
        with activate(control):
            return invoke(kind)

    with ThreadPoolExecutor(max_workers=1) as callers:
        try:
            assert occupied.wait(5)
            result = callers.submit(caller)
            assert submitted.wait(5)
            control.cancel()
        finally:
            release.set()
        with pytest.raises(ExecutionStopped) as caught:
            result.result(timeout=5)
    blocker.result(timeout=5)
    assert caught.value.code == "REQUEST_CANCELLED"
    assert fake_mcp.events == []


@pytest.mark.parametrize("kind", ["list", "call"])
@pytest.mark.parametrize("phase", ["transport.enter", "session.enter", "initialize"])
def test_checkpoint_prevents_next_dispatch_after_cancellation(pool, fake_mcp, kind, phase):
    control = ExecutionControl(timeout_seconds=60)

    async def cancel():
        control.cancel()

    fake_mcp.hooks[phase] = cancel
    with activate(control), pytest.raises(ExecutionStopped):
        invoke(kind)
    assert kind not in fake_mcp.events
    if phase != "initialize":
        assert "initialize" not in fake_mcp.events
    assert fake_mcp.events[-1] == "transport.closed"


def test_call_entry_checks_before_coroutine_creation_or_submission(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("cancelled call must not create a coroutine or submit work")

    monkeypatch.setattr(client, "_call_tool_async", forbidden)
    monkeypatch.setattr(client, "_run_async", forbidden)
    control = ExecutionControl()
    control.cancel()
    with activate(control), pytest.raises(ExecutionStopped):
        client.call_mcp_tool("func_execute", {})


def test_rejected_worker_closes_unawaited_coroutine(pool):
    async def forbidden():
        pytest.fail("worker checkpoint must precede coroutine execution")

    coro = forbidden()
    control = ExecutionControl()
    control.cancel()
    with activate(control), pytest.raises(ExecutionStopped):
        client._run_async(coro)
    assert inspect.getcoroutinestate(coro) == inspect.CORO_CLOSED


@pytest.mark.parametrize("phase", ["call", "session.cleanup", "transport.cleanup"])
def test_real_write_result_survives_late_request_cancellation(pool, fake_mcp, phase):
    control = ExecutionControl(timeout_seconds=60)

    async def cancel():
        control.cancel()

    fake_mcp.hooks[phase] = cancel
    with activate(control):
        assert invoke("call") == {"written": True}
    assert control.snapshot()["stop_code"] == "REQUEST_CANCELLED"
    assert fake_mcp.events.count("call") == 1
    assert fake_mcp.events[-1] == "transport.closed"


@pytest.mark.parametrize("kind", ["list", "call"])
def test_async_cancellation_unwinds_both_contexts(pool, fake_mcp, kind):
    async def cancel_task():
        task = asyncio.current_task()
        assert task is not None
        task.cancel()
        await asyncio.get_running_loop().create_future()

    fake_mcp.hooks[kind] = cancel_task
    with pytest.raises(asyncio.CancelledError):
        invoke(kind)
    assert fake_mcp.events[-4:] == [
        "session.cleanup", "session.closed", "transport.cleanup", "transport.closed",
    ]


def test_asyncio_run_finalizes_pending_tasks_generators_and_loop(pool):
    state = {}
    events = []

    async def generator():
        try:
            yield 1
        finally:
            loop = asyncio.get_running_loop()
            done = loop.create_future()
            loop.call_soon(done.set_result, None)
            await done
            events.append("generator.closed")

    async def pending(started):
        started.set()
        try:
            await asyncio.get_running_loop().create_future()
        finally:
            events.append("task.closed")

    async def main():
        state["loop"] = asyncio.get_running_loop()
        state["generator"] = generator()  # 保持引用直到 asyncio.run 的 shutdown_asyncgens。
        assert await anext(state["generator"]) == 1
        started = asyncio.Event()
        state["task"] = asyncio.create_task(pending(started))
        await started.wait()
        raise RuntimeError("original failure")

    with pytest.raises(RuntimeError, match="original failure"):
        client._run_async(main())
    assert events == ["task.closed", "generator.closed"]
    assert state["loop"].is_closed()


def test_public_result_and_error_shapes_remain_compatible(pool, fake_mcp):
    assert invoke("list") == [{
        "type": "function",
        "function": {"name": "example", "description": "", "parameters": {"type": "object"}},
    }]
    fake_mcp.result = {"content": [{"type": "text", "text": '{"result": "{\\"id\\": 7}"}'}]}
    assert client.call_mcp_tool("example", {}) == {"id": 7}
    assert fake_mcp.call == ("example", {})
    fake_mcp.result = {"isError": True, "structuredContent": {"reason": "rejected"}}
    with pytest.raises(RuntimeError, match="MCP tool 调用失败: example"):
        client.call_mcp_tool("example", {})
    assert fake_mcp.events[-1] == "transport.closed"