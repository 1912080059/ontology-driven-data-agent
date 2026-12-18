"""Bounded SSE transport and worker ownership regressions; no live services."""

from __future__ import annotations

import asyncio
import json
import threading
from collections import deque
from types import SimpleNamespace
from typing import Any

import pytest

from core.runtime.event_buffer import EventBuffer
from core.runtime.execution import ExecutionControl, ExecutionStopped


WAIT = 5


class HoldingLoop:
    """Deterministically hold callbacks as if the event loop/client were slow."""

    def __init__(self):
        self.callbacks = deque()
        self.calls = 0
        self.high_water = 0
        self.closed = False
        self.lock = threading.Lock()

    def call_soon_threadsafe(self, callback):
        with self.lock:
            self.calls += 1
            if self.closed:
                raise RuntimeError("Event loop is closed")
            self.callbacks.append(callback)
            self.high_water = max(self.high_water, len(self.callbacks))

    def flush(self):
        with self.lock:
            callbacks = list(self.callbacks)
            self.callbacks.clear()
        for callback in callbacks:
            callback()


def make_buffer(loop: Any = None, on_stop=None):
    loop = loop if loop is not None else HoldingLoop()
    reasons = []
    buffer = EventBuffer(loop, on_stop if on_stop is not None else reasons.append)
    return buffer, loop, reasons


def assert_bounded(buffer):
    with buffer._lock:
        assert len(buffer._items) <= 256
        assert 0 <= buffer._bytes <= 1024 * 1024
        assert buffer._bytes == sum(size for _, size in buffer._items)
        assert all(size <= 256 * 1024 for _, size in buffer._items)


async def drain(buffer):
    events = []
    while (payload := await buffer.get()) is not None:
        events.append(json.loads(payload))
    return events


def run_thread(action):
    errors = []

    def run():
        try:
            action()
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(WAIT)
    assert not thread.is_alive(), "emit/control callback deadlocked"
    assert not errors


def test_burst_10000_is_bounded_and_has_only_one_pending_callback():
    buffer, loop, reasons = make_buffer()

    def burst():
        for index in range(10_000):
            buffer.put({"type": "token", "index": index})
            assert_bounded(buffer)

    run_thread(burst)
    assert len(loop.callbacks) == loop.high_water == loop.calls == 1
    assert reasons == ["slow_consumer"]
    assert len(buffer._items) == 2
    assert buffer.failed


def test_normal_events_are_ordered_and_sentinel_follows_answer():
    buffer, loop, reasons = make_buffer()
    expected = [{"type": name} for name in ("skill_start", "skill_end", "answer")]
    for event in expected:
        assert buffer.put(event)
    buffer.finish()
    loop.flush()
    assert asyncio.run(drain(buffer)) == expected
    assert not reasons
    assert not buffer.failed
    assert buffer._bytes == 0


def test_finish_has_reserved_slot_at_capacity():
    buffer, _, reasons = make_buffer()
    for index in range(255):
        assert buffer.put({"index": index})
    buffer.finish()
    assert len(buffer._items) == 256
    assert len(asyncio.run(drain(buffer))) == 255
    assert not reasons
    assert_bounded(buffer)


def test_error_survives_normal_finish():
    buffer, _, _ = make_buffer()
    event = {"type": "error", "code": "SESSION_SAVE_FAILED"}
    buffer.put(event)
    buffer.finish()
    assert asyncio.run(drain(buffer)) == [event]


def test_overflow_error_and_sentinel_cannot_be_replaced_by_late_events():
    buffer, _, reasons = make_buffer()
    for index in range(256):
        buffer.put({"index": index})
    for kind in ("skill_end", "answer", "execution_status", "error"):
        assert not buffer.put({"type": kind})
    buffer.finish()
    buffer.finish()
    events = asyncio.run(drain(buffer))
    assert len(events) == 1
    assert events[0]["code"] == "STREAM_BACKPRESSURE"
    assert events[0]["detail"] == {"events_lost": True, "in_flight_may_complete": True}
    assert "不代表写入已回滚" in events[0]["message"]
    assert reasons == ["slow_consumer"]


def test_single_oversized_payload_fails_closed():
    buffer, _, reasons = make_buffer()
    assert not buffer.put({"text": "x" * (256 * 1024)})
    assert asyncio.run(drain(buffer))[0]["code"] == "STREAM_BACKPRESSURE"
    assert reasons == ["slow_consumer"]
    assert_bounded(buffer)


def test_exact_single_event_byte_limit_is_allowed():
    buffer, _, _ = make_buffer()
    overhead = len(json.dumps({"text": ""}).encode("utf-8"))
    assert buffer.put({"text": "x" * (buffer.MAX_EVENT_BYTES - overhead)})
    assert buffer._bytes == buffer.MAX_EVENT_BYTES
    assert_bounded(buffer)


def test_total_byte_limit_is_enforced_before_event_count_limit():
    buffer, _, reasons = make_buffer()
    overhead = len(json.dumps({"text": ""}).encode("utf-8"))
    event = {"text": "x" * (buffer.MAX_EVENT_BYTES - overhead)}
    for _ in range(4):
        assert buffer.put(event)
    assert buffer._bytes == buffer.MAX_BYTES
    assert not buffer.put({"text": "one more"})
    assert reasons == ["slow_consumer"]
    assert_bounded(buffer)


def test_multibyte_payload_uses_utf8_bytes_not_character_count():
    buffer, _, _ = make_buffer()
    assert not buffer.put({"text": "汉" * 100_000})
    assert buffer.failed
    assert_bounded(buffer)


def test_serializes_once_and_detaches_mutable_payload(monkeypatch):
    import core.runtime.event_buffer as module

    buffer, _, _ = make_buffer()
    original = json.dumps
    calls = []

    def dumps(event, **kwargs):
        calls.append(1)
        return original(event, **kwargs)

    monkeypatch.setattr(module.json, "dumps", dumps)
    event = {"nested": [1]}
    buffer.put(event)
    event["nested"].append(2)
    buffer.finish()
    assert asyncio.run(drain(buffer)) == [{"nested": [1]}]
    assert len(calls) == 1


@pytest.mark.parametrize("bad", [object(), "\ud800", float("nan")])
def test_bad_or_unusual_payload_never_raises_into_worker(bad):
    buffer, _, _ = make_buffer()
    # NaN keeps the pre-existing json.dumps behavior; unsupported objects and
    # unpaired surrogates fail closed rather than poisoning tool return handling.
    buffer.put({"value": bad})
    buffer.finish()
    events = asyncio.run(drain(buffer))
    assert len(events) == 1
    if not isinstance(bad, float):
        assert events[0]["code"] == "STREAM_SERIALIZATION_FAILED"


def test_circular_payload_fails_closed_without_throwing():
    buffer, _, _ = make_buffer()
    event = {}
    event["cycle"] = event
    assert not buffer.put(event)
    assert asyncio.run(drain(buffer))[0]["code"] == "STREAM_SERIALIZATION_FAILED"


def test_runtime_serialization_failure_cannot_discard_tool_return():
    class ChangingPayload(dict):
        def items(self):
            raise RuntimeError("dictionary changed size during iteration")

    buffer, _, _ = make_buffer()
    assert not buffer.put({"result": ChangingPayload(value=1)})
    assert asyncio.run(drain(buffer))[0]["code"] == "STREAM_SERIALIZATION_FAILED"


def test_reentrant_control_cancel_does_not_deadlock_or_hide_write_result():
    control = ExecutionControl()
    buffer, _, _ = make_buffer(on_stop=control.cancel)
    control.set_event_callback(buffer.put)
    saved_results = []

    def write():
        with control.operation("write", is_write=True):
            result = {"rows_updated": 1}
            for _ in range(10_000):
                buffer.put({"type": "token"})
            assert control.snapshot()["in_flight"]["is_write"]
        # A stop must not be raised from emit or operation.__exit__ before this.
        buffer.put({"type": "skill_end", "result": result})
        saved_results.append(result)
        with pytest.raises(ExecutionStopped):
            control.checkpoint("result_saved")

    run_thread(write)
    assert saved_results == [{"rows_updated": 1}]
    assert control.snapshot()["stop_reason"] == "slow_consumer"


def test_throwing_stop_observer_cannot_interrupt_emit():
    def broken(reason):
        raise RuntimeError("observer failed")

    buffer, _, _ = make_buffer(on_stop=broken)
    run_thread(lambda: buffer.put({"text": "x" * buffer.MAX_EVENT_BYTES}))
    assert buffer.failed


def test_closed_loop_is_attempted_once_and_does_not_deadlock():
    loop = HoldingLoop()
    loop.closed = True
    control = ExecutionControl()
    buffer, _, _ = make_buffer(loop, control.cancel)
    # Initial callback triggers loop failure; cancellation re-enters put().
    run_thread(lambda: control.set_event_callback(buffer.put))
    for _ in range(10_000):
        assert not buffer.put({"type": "late"})
    buffer.finish()
    assert loop.calls == 1
    assert not buffer._pending
    assert control.snapshot()["stop_reason"] == "client_disconnected"
    assert asyncio.run(buffer.get()) is None
    assert_bounded(buffer)


def test_close_drops_queued_and_late_events_without_new_callbacks():
    buffer, loop, _ = make_buffer()
    buffer.put({"type": "old"})
    buffer.close()
    loop.flush()
    assert not buffer.put({"type": "late"})
    buffer.finish()
    assert loop.calls == 1
    assert asyncio.run(buffer.get()) is None
    assert_bounded(buffer)


def test_callback_registration_is_outside_buffer_lock():
    class ImmediateLoop:
        def call_soon_threadsafe(self, callback):
            # Stress a wake racing registration, not a real asyncio policy.
            callback()

    buffer, _, _ = make_buffer(ImmediateLoop())
    run_thread(lambda: buffer.put({"type": "answer"}))
    buffer.finish()
    assert asyncio.run(drain(buffer)) == [{"type": "answer"}]


def test_pending_reservation_covers_registration_gap():
    entered = threading.Event()
    release = threading.Event()

    class PausedLoop(HoldingLoop):
        def call_soon_threadsafe(self, callback):
            entered.set()
            assert release.wait(WAIT)
            super().call_soon_threadsafe(callback)

    buffer, loop, _ = make_buffer(PausedLoop())
    thread = threading.Thread(target=lambda: buffer.put({"first": True}), daemon=True)
    thread.start()
    try:
        assert entered.wait(WAIT)
        for index in range(100):
            assert buffer.put({"index": index})
        assert loop.calls == 0
    finally:
        release.set()
        thread.join(WAIT)
    assert not thread.is_alive()
    assert loop.calls == loop.high_water == 1


def test_concurrent_producers_still_have_one_pending_callback():
    buffer, loop, reasons = make_buffer()
    threads = [threading.Thread(
        target=lambda: [buffer.put({"type": "token"}) for _ in range(2500)],
        daemon=True,
    ) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT)
        assert not thread.is_alive()
    assert reasons == ["slow_consumer"]
    assert loop.calls == loop.high_water == 1
    assert_bounded(buffer)


@pytest.mark.asyncio
async def test_finish_wakes_a_waiting_consumer():
    buffer, _, _ = make_buffer(asyncio.get_running_loop())
    waiting = asyncio.create_task(buffer.get())
    barrier = asyncio.get_running_loop().create_future()
    asyncio.get_running_loop().call_soon(barrier.set_result, None)
    await barrier
    await asyncio.to_thread(buffer.finish)
    assert await asyncio.wait_for(waiting, WAIT) is None


@pytest.mark.asyncio
async def test_wakeup_rearms_after_each_empty_drain_without_losing_events():
    buffer, _, _ = make_buffer(asyncio.get_running_loop())
    for index in range(30):
        waiting = asyncio.create_task(buffer.get())
        # A loop barrier gives get() a turn to clear the event and suspend.
        barrier = asyncio.get_running_loop().create_future()
        asyncio.get_running_loop().call_soon(barrier.set_result, None)
        await barrier
        await asyncio.to_thread(buffer.put, {"index": index})
        payload = await asyncio.wait_for(waiting, WAIT)
        assert json.loads(payload) == {"index": index}
        assert buffer._bytes == 0
    buffer.finish()
    assert await buffer.get() is None


@pytest.fixture
def api_state(monkeypatch):
    monkeypatch.setenv("REDIS_ENABLED", "false")
    import api

    saved = []
    finished = threading.Event()
    for name in ("_sessions", "_session_meta", "_session_run_locks",
                 "_session_init_locks", "_session_leases", "_request_controls"):
        monkeypatch.setattr(api, name, {})
    monkeypatch.setattr(api, "_session_store", SimpleNamespace(
        save=lambda *args: saved.append(args),
    ))
    original = api._remove_request_control

    def remove(request_id, control):
        original(request_id, control)
        finished.set()

    monkeypatch.setattr(api, "_remove_request_control", remove)
    return SimpleNamespace(api=api, saved=saved, finished=finished)


class LegacyAgent:
    def __init__(self):
        self.messages = [{"role": "system", "content": "system"}]
        self.memory = SimpleNamespace(_summary="")

    def runtime_meta(self):
        return {}

    def run(self, message, event_callback, request_id, session_id, confirm_token):
        event_callback({"type": "skill_start"})
        event_callback({"type": "skill_end"})
        return "answer"


async def collect_frames(generator):
    return [json.loads(frame.removeprefix("data: ")) async for frame in generator]


@pytest.mark.asyncio
async def test_api_legacy_fakeagent_sequence_includes_unconfirmed_save_receipt(api_state):
    api = api_state.api
    events = await asyncio.wait_for(collect_frames(
        api._event_generator(LegacyAgent(), "hello", "s", "r"),
    ), WAIT)
    assert [event["type"] for event in events] == [
        "session", "skill_start", "skill_end", "answer", "session_persistence", "done",
    ]
    assert events[-2]["status"] == "unconfirmed"  # legacy save returned None
    assert events[-2]["retryable"] is False
    assert all(event["session_id"] == "s" and event["request_id"] == "r" for event in events)
    assert len(api_state.saved) == 1
    assert not api._session_leases
    assert not api._request_controls


@pytest.mark.asyncio
async def test_api_save_error_is_visible_before_done(api_state, monkeypatch):
    api = api_state.api

    def fail_save(*args):
        raise RuntimeError("save failed")

    monkeypatch.setattr(api._session_store, "save", fail_save)
    events = await asyncio.wait_for(collect_frames(
        api._event_generator(LegacyAgent(), "hello", "s", "r"),
    ), WAIT)
    assert events[-2]["type"] == "session_persistence"
    assert events[-2]["status"] == "unconfirmed"
    assert events[-2]["retryable"] is False
    assert any(event["type"] == "answer" for event in events)
    assert events[-1]["type"] == "done"
    assert not api._session_leases


@pytest.mark.asyncio
async def test_api_overflow_disconnect_keeps_worker_lock_lease_and_real_write(api_state, monkeypatch):
    api = api_state.api
    burst_done = threading.Event()
    release_io = threading.Event()
    save_entered = threading.Event()
    release_save = threading.Event()
    control = ExecutionControl(request_id="write")
    reasons = []
    original_cancel = control.cancel

    def cancel(reason="user_cancelled"):
        reasons.append(reason)
        return original_cancel(reason)

    monkeypatch.setattr(control, "cancel", cancel)

    class WritingAgent(LegacyAgent):
        def run(self, message, event_callback, request_id, session_id, confirm_token,
                execution_control=None):
            with execution_control.operation("write", is_write=True):
                for index in range(10_000):
                    event_callback({"type": "token", "index": index})
                burst_done.set()
                assert release_io.wait(WAIT)
                result = {"rows_updated": 1}
            event_callback({"type": "skill_end", "result": result})
            self.messages.append({"role": "tool", "content": json.dumps(result)})
            execution_control.checkpoint("real_result_injected")
            return "unreachable"

    def save(*args):
        save_entered.set()
        assert release_save.wait(WAIT)
        api_state.saved.append(args)

    monkeypatch.setattr(api._session_store, "save", save)
    agent = WritingAgent()
    generator = api._event_generator(agent, "write", "s", "write", execution_control=control)
    try:
        first = json.loads((await anext(generator)).removeprefix("data: "))
        assert first["type"] == "session"
        assert await asyncio.to_thread(burst_done.wait, WAIT)
        events = await asyncio.wait_for(collect_frames(generator), WAIT)
        assert [event["type"] for event in events] == ["error"]
        assert events[0]["code"] == "STREAM_BACKPRESSURE"
        assert reasons[0] == "slow_consumer"
        assert "client_disconnected" in reasons
        assert control.snapshot()["in_flight"]["is_write"]
        assert api._get_session_run_lock("s").locked()
        assert api._session_leases["s"] == 1
        assert api._request_controls["write"] is control
        assert not api_state.saved
        release_io.set()
        assert await asyncio.to_thread(save_entered.wait, WAIT)
        assert api._get_session_run_lock("s").locked()
        assert api._session_leases["s"] == 1
        release_save.set()
        assert await asyncio.to_thread(api_state.finished.wait, WAIT)
        assert json.loads(api_state.saved[0][1][-1]["content"]) == {"rows_updated": 1}
        assert control.snapshot()["status"] == "cancelled"
        assert not api._get_session_run_lock("s").locked()
        assert not api._session_leases
        assert not api._request_controls
    finally:
        release_io.set()
        release_save.set()
        await generator.aclose()
        assert await asyncio.to_thread(api_state.finished.wait, WAIT)