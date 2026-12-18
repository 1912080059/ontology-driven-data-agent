"""会话创建/执行/删除竞态：Event 建立先后关系，不用 sleep 猜测时序。"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

os.environ["REDIS_ENABLED"] = "false"

import api
from core.runtime.execution import ExecutionControl


WAIT = 5
HEADERS = {"X-API-Key": "session-races-test"}


class Store:
    available = True

    def __init__(self):
        self.rows = {}
        self.saved = []
        self.deleted = []

    def load(self, sid):
        return self.rows.get(sid)

    def refresh_ttl(self, sid):
        return True

    def save(self, sid, messages, summary, meta):
        self.saved.append(sid)
        self.rows[sid] = {"messages": list(messages), "summary": summary, "meta": meta}

    def delete(self, sid):
        self.deleted.append(sid)
        self.rows.pop(sid, None)

    def list_all(self):
        return [{"session_id": sid, **row["meta"]} for sid, row in self.rows.items()]


class Agent:
    def __init__(self):
        self.messages = [{"role": "system", "content": "system"}]
        self.memory = SimpleNamespace(_summary="")
        self.calls = []

    def load_runtime_meta(self, meta):
        pass

    def runtime_meta(self):
        return {}

    def run(self, message, event_callback, **kwargs):
        self.calls.append(message)
        self.messages.append({"role": "user", "content": message})
        return "answer"


@pytest.fixture(autouse=True)
def state(monkeypatch):
    store = Store()
    finished = defaultdict(threading.Event)
    monkeypatch.setattr(api, "AGENT_API_KEY", HEADERS["X-API-Key"])
    monkeypatch.setattr(api, "_session_store", store)
    monkeypatch.setattr(api, "AgentLoop", Agent)
    for name in ("_sessions", "_session_meta", "_session_run_locks",
                 "_session_init_locks", "_session_leases", "_request_controls"):
        monkeypatch.setattr(api, name, {})
    remove = api._remove_request_control

    def observed_remove(request_id, control):
        remove(request_id, control)
        finished[request_id].set()

    monkeypatch.setattr(api, "_remove_request_control", observed_remove)
    yield SimpleNamespace(store=store, finished=finished)
    assert not api._session_leases, "request leaked its session lease"
    assert not api._request_controls, "worker did not finish"


def chat(sid="shared", message="hello"):
    return api.chat(api.ChatRequest(session_id=sid, message=message))


def assert_busy(sid="shared"):
    with pytest.raises(HTTPException) as error:
        api.delete_session(sid)
    assert error.value.status_code == 409


async def wait_event(event):
    assert await asyncio.to_thread(event.wait, WAIT), "synchronization timed out"


async def next_event(response):
    frame = await asyncio.wait_for(anext(response.body_iterator), WAIT)
    return json.loads(frame.removeprefix("data: ").strip())


async def drain(response):
    async def collect():
        return [json.loads(frame.removeprefix("data: ").strip())
                async for frame in response.body_iterator]

    return await asyncio.wait_for(collect(), WAIT)


@pytest.mark.asyncio
async def test_delete_rejects_request_before_worker_start_and_preserves_lock(state):
    response = chat()
    lock = api._get_session_run_lock("shared")
    assert not lock.locked()
    assert not api._request_controls  # 还没有启动流，但已经有 lease。
    assert_busy()
    assert not state.store.deleted
    events = await drain(response)
    assert events[-1]["type"] == "done"
    assert api.delete_session("shared")["deleted"] is True
    assert api._get_session_run_lock("shared") is lock
    assert "shared" not in api._sessions
    assert "shared" not in state.store.rows
    assert api.delete_session("shared")["deleted"] is False


@pytest.mark.asyncio
async def test_running_and_queued_disconnect_remain_busy_until_worker_exits(state, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    class BlockingAgent(Agent):
        def run(self, message, event_callback, **kwargs):
            self.calls.append(message)
            entered.set()
            assert release.wait(WAIT)
            return "answer"

    monkeypatch.setattr(api, "AgentLoop", BlockingAgent)
    first = chat(message="first")
    second = None
    try:
        await next_event(first)
        await wait_event(entered)
        second = chat(message="second")
        await next_event(second)
        assert (await next_event(second))["type"] == "queued"
        assert_busy()
        assert api._session_leases["shared"] == 2
        api.cancel_request(second.headers["X-Request-ID"])
        assert (await drain(second))[-1]["type"] == "done"
        assert api._sessions["shared"].calls == ["first"]
        await first.body_iterator.aclose()
        assert_busy()  # 断开 SSE 不能释放仍处在 I/O 中的 worker 的 lease。
        assert api._get_session_run_lock("shared").locked()
        assert not state.store.deleted
    finally:
        release.set()
        await first.body_iterator.aclose()
        await wait_event(state.finished[first.headers["X-Request-ID"]])
        if second is not None:
            await second.body_iterator.aclose()
            await wait_event(state.finished[second.headers["X-Request-ID"]])
    assert api.delete_session("shared")["deleted"] is True
    assert "shared" not in state.store.rows
    assert "shared" not in api._sessions
    assert state.store.saved == ["shared"]  # 排队取消不保存，删除后没有旧 worker 复活。


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_save", [False, True])
async def test_lease_covers_save_and_is_released_on_save_failure(state, monkeypatch, fail_save):
    saving, release = threading.Event(), threading.Event()
    save = state.store.save

    def blocked_save(*args):
        saving.set()
        assert release.wait(WAIT)
        if fail_save:
            raise RuntimeError("save failed")
        save(*args)

    monkeypatch.setattr(state.store, "save", blocked_save)
    response = chat()
    try:
        await next_event(response)
        await wait_event(saving)
        assert_busy()
        release.set()
        events = await drain(response)
        assert events[-1]["type"] == "done"
        receipt = next(e for e in events if e["type"] == "session_persistence")
        assert receipt["status"] == "unconfirmed"
        assert receipt["reason"] == ("save_exception" if fail_save else "missing_save_receipt")
        assert not any(e.get("code") == "SESSION_SAVE_FAILED" for e in events)
    finally:
        release.set()
        await response.body_iterator.aclose()
        await wait_event(state.finished[response.headers["X-Request-ID"]])
    assert api.delete_session("shared")["deleted"] is True


@pytest.mark.parametrize("phase", ["construct", "load", "ttl"])
def test_initialization_failure_releases_lease(state, monkeypatch, phase):
    def fail(*args):
        raise RuntimeError("initialization failed")

    if phase == "construct":
        monkeypatch.setattr(api, "AgentLoop", fail)
    else:
        monkeypatch.setattr(state.store, "load" if phase == "load" else "refresh_ttl", fail)
    response = chat()
    assert response.status_code == 500
    assert not api._session_leases
    assert not api._session_init_locks["shared"].locked()


@pytest.mark.asyncio
async def test_worker_start_failure_releases_chat_lease(state, monkeypatch):
    class UnstartableThread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            raise RuntimeError("cannot start worker")

    response = chat()
    monkeypatch.setattr(api, "threading", SimpleNamespace(
        Thread=UnstartableThread, Event=threading.Event, Lock=threading.Lock,
    ))
    with pytest.raises(RuntimeError, match="cannot start worker"):
        await anext(response.body_iterator)
    assert not api._session_leases
    assert api.delete_session("shared")["deleted"] is True


@pytest.mark.asyncio
async def test_response_header_failure_releases_unstarted_lease(state):
    response = chat()

    async def send(message):
        assert message["type"] == "http.response.start"
        raise OSError("client left before headers")

    async def receive():
        raise AssertionError("ASGI 2.4 should not listen for disconnect")

    with pytest.raises(Exception):
        await response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
    assert not state.store.saved
    assert not api._session_leases
    assert api.delete_session("shared")["deleted"] is True


@pytest.mark.asyncio
async def test_same_session_initializes_once_and_waiting_initializer_is_busy(state, monkeypatch):
    entered, release, second_lease = (threading.Event() for _ in range(3))
    constructed = []
    original_lease = api._SessionLease

    class ObservedLease(original_lease):
        def __init__(self, sid):
            super().__init__(sid)
            with api._sessions_lock:
                if api._session_leases[sid] == 2:
                    second_lease.set()

    def construct():
        constructed.append(Agent())
        entered.set()
        assert release.wait(WAIT)
        return constructed[-1]

    monkeypatch.setattr(api, "_SessionLease", ObservedLease)
    monkeypatch.setattr(api, "AgentLoop", construct)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(chat)
        try:
            await wait_event(entered)
            second = pool.submit(chat)
            await wait_event(second_lease)
            assert_busy()
            assert not second.done()
        finally:
            release.set()
        responses = [first.result(WAIT), second.result(WAIT)]
    assert len(constructed) == 1
    for response in responses:
        await drain(response)
    assert constructed[0].calls == ["hello", "hello"]


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["construct", "load", "ttl"])
async def test_different_sessions_initialize_in_parallel(state, monkeypatch, phase):
    both_entered, release = threading.Event(), threading.Event()
    counter_lock = threading.Lock()
    count = 0

    def blocked(*args):
        nonlocal count
        with counter_lock:
            count += 1
            if count == 2:
                both_entered.set()
        assert release.wait(WAIT)
        return Agent() if phase == "construct" else None

    if phase == "construct":
        monkeypatch.setattr(api, "AgentLoop", blocked)
    else:
        monkeypatch.setattr(state.store, "load" if phase == "load" else "refresh_ttl", blocked)
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(chat, sid) for sid in ("a", "b")]
        try:
            await wait_event(both_entered)  # 不释放任何一个，两个都必须进入慢 I/O。
            assert_busy("a")
            assert_busy("b")
        finally:
            release.set()
        responses = [request.result(WAIT) for request in requests]
    for response in responses:
        await drain(response)


@pytest.mark.asyncio
async def test_creation_waits_for_idle_delete_before_restoring_redis(state, monkeypatch):
    deleting, release, requested = (threading.Event() for _ in range(3))
    old_agent = Agent()
    api._sessions["shared"] = old_agent
    state.store.save("shared", [{"role": "system"}, {"role": "user", "content": "old"}], "", {})
    run_lock = api._get_session_run_lock("shared")
    delete = state.store.delete
    original_lease = api._SessionLease

    class ObservedLease(original_lease):
        def __init__(self, sid):
            super().__init__(sid)
            requested.set()

    def blocked_delete(sid):
        deleting.set()
        assert release.wait(WAIT)
        delete(sid)

    monkeypatch.setattr(api, "_SessionLease", ObservedLease)
    monkeypatch.setattr(state.store, "delete", blocked_delete)
    with ThreadPoolExecutor(max_workers=2) as pool:
        deletion = pool.submit(api.delete_session, "shared")
        try:
            await wait_event(deleting)
            creation = pool.submit(chat)
            await wait_event(requested)
            assert not creation.done()
        finally:
            release.set()
        assert deletion.result(WAIT)["deleted"] is True
        response = creation.result(WAIT)
    assert api._sessions["shared"] is not old_agent
    assert len(api._sessions["shared"].messages) == 1
    assert api._get_session_run_lock("shared") is run_lock
    await drain(response)


def test_list_uses_sessions_and_metadata_snapshot_during_delete(state, monkeypatch):
    snapshot_ready, deleted = threading.Event(), threading.Event()
    metadata_read = threading.Event()
    real_lock = threading.Lock()
    listing_thread = None

    class Metadata(dict):
        def get(self, key, default=None):
            value = super().get(key, default)
            if threading.get_ident() == listing_thread:
                metadata_read.set()
                if not real_lock.locked():
                    # 旧实现：已通过 sid in _sessions，尚未 _sessions[sid]。
                    snapshot_ready.set()
                    assert deleted.wait(WAIT)
            return value

    class SnapshotLock:
        def __enter__(self):
            real_lock.acquire()

        def __exit__(self, *args):
            real_lock.release()
            if threading.get_ident() == listing_thread and metadata_read.is_set():
                # 新实现：session/meta 均已复制，先解锁再允许另一个线程删除。
                snapshot_ready.set()
                assert deleted.wait(WAIT)

    api._sessions["shared"] = Agent()
    monkeypatch.setattr(api, "_session_meta", Metadata({
        "shared": {"title": "original", "created_at": "2026-09-08"},
    }))
    monkeypatch.setattr(api, "_sessions_lock", SnapshotLock())

    def listing():
        nonlocal listing_thread
        listing_thread = threading.get_ident()
        return api.list_sessions()

    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(listing)
        try:
            assert snapshot_ready.wait(WAIT)
            assert api.delete_session("shared")["deleted"] is True
        finally:
            deleted.set()
        items = result.result(WAIT)["sessions"]
    assert len(items) == 1
    assert items[0]["title"] == "original"
    assert items[0]["source"] == "memory"
    assert "shared" not in api._sessions


@pytest.mark.asyncio
async def test_cancel_route_remains_responsive_during_slow_chat_initialization(state, monkeypatch):
    entered, release, exited = (threading.Event() for _ in range(3))
    control = ExecutionControl(request_id="active-request")
    api._request_controls["active-request"] = control

    def blocked_construct():
        entered.set()
        try:
            assert release.wait(WAIT)
            return Agent()
        finally:
            exited.set()

    monkeypatch.setattr(api, "AgentLoop", blocked_construct)
    transport = httpx.ASGITransport(app=api.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=HEADERS) as client:
        request = asyncio.create_task(client.post("/api/chat", json={"message": "hello", "session_id": "slow"}))
        try:
            await wait_event(entered)
            # 同一个 ASGI 事件循环上的真实路由，必须在慢初始化返回前响应。
            cancelled = await asyncio.wait_for(client.post("/api/requests/active-request/cancel"), WAIT)
            assert cancelled.status_code == 202
            assert cancelled.json()["accepted"] is True
            assert not exited.is_set(), "slow chat initialization blocked the ASGI event loop"
            busy = await asyncio.wait_for(client.delete("/api/session/slow"), WAIT)
            assert busy.status_code == 409
            assert not exited.is_set()
        finally:
            release.set()
            response = await asyncio.wait_for(request, WAIT)
            api._remove_request_control("active-request", control)
        assert response.status_code == 200