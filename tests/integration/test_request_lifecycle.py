"""请求生命周期回归；直接驱动生成器，不把 ASGITransport 当作断连模拟器。"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from collections import defaultdict
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

os.environ["REDIS_ENABLED"] = "false"

import api
from core.runtime.execution import ExecutionControl, ExecutionStopped


WAIT = 5
HEADERS = {"X-API-Key": "lifecycle-test-key"}


class Store:
    available = False

    def __init__(self):
        self.saved = []
        self.fail_save = False

    def save(self, *args):
        if self.fail_save:
            raise RuntimeError("save failed")
        self.saved.append(args)

    def refresh_ttl(self, session_id):
        return False


class LegacyAgent:
    def __init__(self):
        self.messages = [{"role": "system", "content": "system"}]
        self.memory = SimpleNamespace(_summary="")
        self.last_run_status = "ok"
        self.calls = 0

    def runtime_meta(self):
        return {}

    def run(self, message, event_callback, request_id, session_id, confirm_token):
        self.calls += 1
        event_callback({"type": "skill_start"})
        event_callback({"type": "skill_end"})
        return "answer"


class BlockingAgent(LegacyAgent):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.control = None
        self.callback = None

    def run(self, message, event_callback, request_id, session_id, confirm_token,
            execution_control=None):
        self.calls += 1
        self.control = execution_control
        self.callback = event_callback
        self.entered.set()
        assert self.release.wait(WAIT), "test did not release in-flight I/O"
        event_callback({"type": "io_returned"})
        execution_control.checkpoint("after_test_io")
        return "answer"


class ObservedControl(ExecutionControl):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.cancel_reasons = []

    def cancel(self, reason="user_cancelled"):
        self.cancel_reasons.append(reason)
        return super().cancel(reason)


@pytest.fixture(autouse=True)
def state(monkeypatch):
    store = Store()
    finished = defaultdict(threading.Event)
    monkeypatch.setattr(api, "AGENT_API_KEY", "lifecycle-test-key")
    monkeypatch.setattr(api, "AgentLoop", LegacyAgent)
    monkeypatch.setattr(api, "_session_store", store)
    for name in ("_sessions", "_session_meta", "_session_run_locks", "_request_controls"):
        monkeypatch.setattr(api, name, {})
    remove = api._remove_request_control

    def observed_remove(request_id, control):
        remove(request_id, control)
        # 在锁释放、finish 和 registry 清理之后通知测试，无需轮询/sleep。
        finished[request_id].set()

    monkeypatch.setattr(api, "_remove_request_control", observed_remove)
    return SimpleNamespace(store=store, finished=finished)


@pytest.fixture
def client():
    with TestClient(api.app) as value:
        yield value


def decode(frame):
    return json.loads(frame.removeprefix("data: ").strip())


async def wait_event(event):
    assert await asyncio.to_thread(event.wait, WAIT), "worker synchronization timed out"


async def drain(generator):
    async def collect():
        return [decode(frame) async for frame in generator]

    return await asyncio.wait_for(collect(), WAIT)


async def next_event(generator):
    return decode(await asyncio.wait_for(anext(generator), WAIT))


def assert_done(events):
    assert [event["type"] for event in events].count("done") == 1
    assert events[-1]["type"] == "done"


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_cancel_requires_api_key(client, headers):
    response = client.post("/api/requests/missing/cancel", headers=headers)
    assert response.status_code == 401


def test_cancel_unknown_request_returns_404(client):
    response = client.post("/api/requests/missing/cancel", headers=HEADERS)
    assert response.status_code == 404


@pytest.mark.parametrize("field,value", [
    ("timeout_seconds", 0), ("timeout_seconds", -1),
    ("timeout_seconds", 300.01), ("timeout_seconds", "Infinity"),
    ("timeout_seconds", "NaN"), ("timeout_seconds", None),
    ("max_tool_calls", 0), ("max_tool_calls", -1),
    ("max_tool_calls", 65), ("max_tool_calls", 1.5),
    ("max_tool_calls", "Infinity"), ("max_tool_calls", None),
])
def test_chat_rejects_unbounded_or_invalid_limits(client, state, field, value):
    response = client.post("/api/chat", headers=HEADERS,
                           json={"message": "hello", field: value})
    assert response.status_code == 422
    assert not api._sessions
    assert not api._request_controls
    assert not state.store.saved


def test_model_rejects_nonfinite_timeout():
    for value in (float("inf"), float("-inf"), float("nan")):
        with pytest.raises(ValidationError):
            api.ChatRequest(message="hello", timeout_seconds=value)


@pytest.mark.parametrize("limits,expected", [
    ({}, (120, 24)),
    ({"timeout_seconds": 0.5, "max_tool_calls": 1}, (0.5, 1)),
    ({"timeout_seconds": 300, "max_tool_calls": 64}, (300, 64)),
])
def test_chat_forwards_limits_and_preserves_legacy_event_order(
    client, state, monkeypatch, limits, expected,
):
    created = []

    def make_control(**kwargs):
        created.append(kwargs)
        return ExecutionControl(**kwargs)

    monkeypatch.setattr(api, "ExecutionControl", make_control)
    response = client.post("/api/chat", headers=HEADERS,
                           json={"message": "hello", **limits})
    assert response.status_code == 200
    events = [decode(frame) for frame in response.text.split("\n\n") if frame.strip()]
    assert [e["type"] for e in events] == [
        "session", "skill_start", "skill_end", "answer", "session_persistence", "done",
    ]
    assert (created[0]["timeout_seconds"], created[0]["max_tool_calls"]) == expected
    assert created[0]["request_id"] == response.headers["X-Request-ID"]
    assert len({e["request_id"] for e in events}) == 1
    assert len({e["session_id"] for e in events}) == 1
    assert len(state.store.saved) == 1
    assert not api._request_controls


@pytest.mark.asyncio
async def test_queued_cancel_never_touches_agent_saves_or_releases_owner_lock(client, state):
    class UntouchableAgent:
        def __getattribute__(self, name):
            raise AssertionError(f"queued request touched agent.{name}")

    owner_lock = api._get_session_run_lock("shared")
    owner_lock.acquire()
    control = ExecutionControl(request_id="queued")
    generator = api._event_generator(UntouchableAgent(), "hello", "shared", "queued",
                                     execution_control=control)
    try:
        assert (await next_event(generator))["type"] == "session"
        assert (await next_event(generator))["type"] == "queued"
        response = client.post("/api/requests/queued/cancel", headers=HEADERS)
        assert response.status_code == 202
        body = response.json()
        assert set(body) == {"request_id", "accepted", "execution"}
        assert body["request_id"] == "queued"
        assert body["accepted"] is True
        assert isinstance(body["execution"], dict)
        events = await drain(generator)
        assert_done(events)
        assert "answer" not in [e["type"] for e in events]
        assert owner_lock.locked(), "cancelled waiter released someone else's lock"
        assert not state.store.saved
        assert "queued" not in api._request_controls
        assert client.post("/api/requests/queued/cancel", headers=HEADERS).status_code == 404
    finally:
        await generator.aclose()
        if owner_lock.locked():
            owner_lock.release()
        await wait_event(state.finished["queued"])


@pytest.mark.asyncio
async def test_queue_rechecks_deadline_without_entering_agent(state):
    class ExpireOnQueueRetry(ExecutionControl):
        """在确定的排队检查点触发真实 deadline，而不是依赖 sleep 的时序。"""

        def __init__(self):
            super().__init__(request_id="deadline")
            self.queue_checks = 0
            self.deadline_error = None

        def checkpoint(self, phase=""):
            if phase == "queued":
                self.queue_checks += 1
                if self.queue_checks == 3:
                    # 用注入时钟确定性地构造已过期的控制。
                    # 不能靠 timeout_seconds=1e-12：Windows 上 time.monotonic 走
                    # GetTickCount64，分辨率约 15.6ms，同一刻度内 elapsed 恒为 0，
                    # 过期永不触发，用例会变成平台相关的假失败。
                    ticks = [0.0]
                    expired = ExecutionControl(request_id="deadline", timeout_seconds=1.0,
                                               clock=lambda: ticks[0])
                    ticks[0] = 2.0
                    try:
                        expired.checkpoint(phase)
                    except ExecutionStopped as exc:
                        self.deadline_error = exc
                        raise
                    raise AssertionError("expired control did not stop at checkpoint")
            return super().checkpoint(phase)

    lock = api._get_session_run_lock("deadline-session")
    lock.acquire()
    agent = LegacyAgent()
    control = ExpireOnQueueRetry()
    generator = api._event_generator(agent, "hello", "deadline-session", "deadline",
                                     execution_control=control)
    try:
        events = await drain(generator)
        assert events[0]["type"] == "session"
        assert "queued" in [e["type"] for e in events]
        assert any(e["type"] == "error" for e in events)
        assert_done(events)
        assert control.queue_checks == 3
        assert control.deadline_error is not None
        assert any(e.get("code") == control.deadline_error.code for e in events)
        assert agent.calls == 0
        assert not state.store.saved
        assert lock.locked()
        assert not api._request_controls
    finally:
        await generator.aclose()
        if lock.locked():
            lock.release()
        await wait_event(state.finished["deadline"])


@pytest.mark.asyncio
async def test_running_cancel_keeps_lock_and_registry_until_io_returns(client, state):
    agent = BlockingAgent()
    control = ExecutionControl(request_id="running")
    generator = api._event_generator(agent, "hello", "session", "running",
                                     execution_control=control)
    try:
        assert (await next_event(generator))["type"] == "session"
        await wait_event(agent.entered)
        assert agent.control is control
        response = client.post("/api/requests/running/cancel", headers=HEADERS)
        assert response.status_code == 202
        assert response.json()["accepted"] is True
        assert api._get_session_run_lock("session").locked()
        assert api._request_controls["running"] is control
        assert not state.store.saved
        agent.release.set()
        events = await drain(generator)
        assert_done(events)
        assert any(e["type"] == "error" for e in events)
        assert "answer" not in [e["type"] for e in events]
        assert agent.calls == 1
        assert len(state.store.saved) == 1
        assert not api._get_session_run_lock("session").locked()
        assert not api._request_controls
    finally:
        agent.release.set()
        await generator.aclose()
        await wait_event(state.finished["running"])


@pytest.mark.asyncio
async def test_different_sessions_execute_in_parallel(state):
    agents = [BlockingAgent(), BlockingAgent()]
    generators = [api._event_generator(agent, "hello", f"s-{i}", f"r-{i}")
                  for i, agent in enumerate(agents)]
    try:
        for generator in generators:
            assert (await next_event(generator))["type"] == "session"
        # 必须在释放任一请求前两个都进入 run，证明没有全局执行锁。
        await asyncio.gather(*(wait_event(agent.entered) for agent in agents))
        assert all(api._get_session_run_lock(f"s-{i}").locked() for i in range(2))
        for agent in agents:
            agent.release.set()
        results = await asyncio.gather(*(drain(generator) for generator in generators))
        for events in results:
            assert_done(events)
            assert "queued" not in [e["type"] for e in events]
        assert len(state.store.saved) == 2
    finally:
        for i, (agent, generator) in enumerate(zip(agents, generators)):
            agent.release.set()
            await generator.aclose()
            if agent.entered.is_set():
                await wait_event(state.finished[f"r-{i}"])


@pytest.mark.asyncio
async def test_save_failure_still_releases_lock_cleans_registry_and_sends_done(state):
    state.store.fail_save = True
    events = await drain(api._event_generator(LegacyAgent(), "hello", "s", "save-fail"))
    assert_done(events)
    assert any(e["type"] == "session_persistence" and e["status"] == "unconfirmed" for e in events)
    assert not any(e.get("code") == "SESSION_SAVE_FAILED" for e in events)
    lock = api._get_session_run_lock("s")
    assert lock.acquire(blocking=False)
    lock.release()
    assert not api._request_controls
    # 不仅观察 locked()：后继请求必须可以实际运行。
    state.store.fail_save = False
    next_agent = LegacyAgent()
    following = await drain(api._event_generator(next_agent, "next", "s", "after-save"))
    assert_done(following)
    assert next_agent.calls == 1
    assert "queued" not in [e["type"] for e in following]


@pytest.mark.asyncio
async def test_kwargs_only_agent_is_not_passed_control_or_retried_on_typeerror(state):
    class TypeErrorAgent(LegacyAgent):
        def run(self, message, event_callback, **kwargs):
            self.calls += 1
            assert "execution_control" not in kwargs
            raise TypeError("raised inside run, not a signature mismatch")

    agent = TypeErrorAgent()
    events = await drain(api._event_generator(agent, "hello", "s", "type-error"))
    assert [e["type"] for e in events] == ["session", "error", "session_persistence", "done"]
    assert events[1]["code"] == "UNKNOWN"
    assert "raised inside run" in events[1]["message"]
    assert agent.calls == 1
    assert not api._get_session_run_lock("s").locked()


@pytest.mark.asyncio
async def test_generator_owns_the_only_done_frame():
    class DuplicateDoneAgent(LegacyAgent):
        def run(self, message, event_callback, **kwargs):
            event_callback({"type": "done"})
            event_callback({"type": "session"})
            event_callback({"type": "session_persistence", "status": "saved"})
            return "answer"

    events = await drain(api._event_generator(DuplicateDoneAgent(), "hello", "s", "done"))
    assert [e["type"] for e in events] == ["session", "answer", "session_persistence", "done"]
    assert events[-2]["status"] == "unconfirmed"


@pytest.mark.asyncio
async def test_unconsumed_generator_does_not_leak_registry(state):
    generator = api._event_generator(LegacyAgent(), "hello", "s", "unconsumed")
    await generator.aclose()
    assert not api._request_controls
    assert not state.store.saved


@pytest.mark.asyncio
async def test_worker_start_failure_cleans_registry_and_cancels_control(state, monkeypatch):
    class UnstartableThread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            raise RuntimeError("cannot start worker")

    monkeypatch.setattr(api, "threading", SimpleNamespace(
        Thread=UnstartableThread, Event=threading.Event, Lock=threading.Lock,
    ))
    control = ObservedControl(request_id="start-fail")
    generator = api._event_generator(LegacyAgent(), "hello", "s", "start-fail",
                                     execution_control=control)
    with pytest.raises(RuntimeError, match="cannot start worker"):
        await anext(generator)
    assert "client_disconnected" in control.cancel_reasons
    assert not api._request_controls
    assert not state.store.saved


@pytest.mark.asyncio
@pytest.mark.parametrize("close_mode", ["aclose", "cancel_task"])
async def test_disconnect_cancels_but_preserves_inflight_state_and_drops_events(
    state, monkeypatch, client, close_mode,
):
    loop = asyncio.get_running_loop()
    scheduled = []

    def schedule(callback, *args):
        scheduled.append(args)
        return loop.call_soon_threadsafe(callback, *args)

    # 只代理 api 的 asyncio 引用，不修改测试循环自身的线程封送函数。
    monkeypatch.setattr(api, "asyncio", SimpleNamespace(
        Queue=asyncio.Queue,
        get_running_loop=lambda: SimpleNamespace(call_soon_threadsafe=schedule),
    ))
    agent = BlockingAgent()
    control = ObservedControl(request_id="disconnect")
    generator = api._event_generator(agent, "hello", "s", "disconnect", execution_control=control)
    consumer = None
    try:
        assert (await next_event(generator))["type"] == "session"
        await wait_event(agent.entered)
        if close_mode == "aclose":
            await generator.aclose()
        else:
            consuming = asyncio.Event()

            async def consume():
                consuming.set()
                async for _ in generator:
                    pass

            consumer = asyncio.create_task(consume())
            await consuming.wait()
            consumer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await consumer
        assert "client_disconnected" in control.cancel_reasons
        assert api._get_session_run_lock("s").locked()
        assert api._request_controls["disconnect"] is control
        assert not state.store.saved
        # 断连后仍能找到 in-flight 请求（接受与否由 control 的幂等语义决定）。
        assert client.post("/api/requests/disconnect/cancel", headers=HEADERS).status_code == 202
        count = len(scheduled)
        agent.release.set()
        await wait_event(state.finished["disconnect"])
        assert len(scheduled) == count, "worker scheduled an event after disconnect"
        assert not api._get_session_run_lock("s").locked()
        assert not api._request_controls
    finally:
        agent.release.set()
        if consumer is not None and not consumer.done():
            consumer.cancel()
            await asyncio.gather(consumer, return_exceptions=True)
        await generator.aclose()
        await wait_event(state.finished["disconnect"])


@pytest.mark.asyncio
async def test_closed_loop_does_not_leak_runtimeerror_from_worker(state, monkeypatch):
    loop = asyncio.get_running_loop()
    closed = threading.Event()
    rejected = []
    uncaught = []

    def schedule(callback, *args):
        if closed.is_set():
            rejected.append(args)
            raise RuntimeError("Event loop is closed")
        return loop.call_soon_threadsafe(callback, *args)

    monkeypatch.setattr(api, "asyncio", SimpleNamespace(
        Queue=asyncio.Queue,
        get_running_loop=lambda: SimpleNamespace(call_soon_threadsafe=schedule),
    ))
    monkeypatch.setattr(threading, "excepthook", uncaught.append)
    agent = BlockingAgent()
    generator = api._event_generator(agent, "hello", "s", "closed-loop")
    try:
        assert (await next_event(generator))["type"] == "session"
        await wait_event(agent.entered)
        # The bounded transport coalesces wakeups. Drain the initial registration
        # before simulating loop closure so the next emit exercises registration.
        drained = loop.create_future()
        loop.call_soon(drained.set_result, None)
        await drained
        closed.set()
        agent.release.set()
        await wait_event(state.finished["closed-loop"])
        assert len(rejected) == 1, "events should be dropped after the first loop-close failure"
        assert not uncaught
        assert not api._get_session_run_lock("s").locked()
        assert not api._request_controls
    finally:
        agent.release.set()
        await generator.aclose()
        await wait_event(state.finished["closed-loop"])