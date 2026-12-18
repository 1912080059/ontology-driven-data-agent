from __future__ import annotations

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from contextvars import Context
from typing import Any

import pytest

from core.runtime.exceptions import AgentError
from core.runtime.execution import (
    ExecutionControl,
    ExecutionStopped,
    activate,
    checkpoint,
    get_execution_control,
    tool_operation,
)


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.value = initial
        self.lock = threading.Lock()

    def __call__(self) -> float:
        with self.lock:
            return self.value

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.value += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("REQUEST_CANCELLED", "cancelled"),
        ("DEADLINE_EXCEEDED", "deadline_exceeded"),
        ("TOOL_BUDGET_EXCEEDED", "tool_budget_exceeded"),
    ],
)
def test_stop_is_agent_error_with_stable_code_and_status(code: str, status: str) -> None:
    error = ExecutionStopped(code, "first reason", {"phase": "dispatch"})
    assert isinstance(error, AgentError)
    assert error.code == code
    assert error.status == status
    assert str(error) == error.reason == "first reason"
    assert error.to_event()["detail"] == {"phase": "dispatch"}
    assert ExecutionStopped(code).status == status


def test_unknown_stop_code_is_rejected() -> None:
    with pytest.raises(ValueError):
        ExecutionStopped("HARD_TIMEOUT")


@pytest.mark.parametrize(
    "timeout", [0, -1, float("nan"), float("inf"), -float("inf"), True, False, "10", None, 10**400]
)
def test_invalid_timeout_is_rejected(timeout: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        ExecutionControl(timeout_seconds=timeout)


@pytest.mark.parametrize("limit", [-1, 1.5, 1.0, True, False, "3", None, float("inf"), float("nan")])
def test_invalid_tool_limit_is_rejected(limit: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        ExecutionControl(max_tool_calls=limit)


@pytest.mark.parametrize("timeout", [0.001, 1, 120.5, 1e308])
def test_positive_finite_timeouts_have_json_safe_snapshots(timeout: float) -> None:
    control = ExecutionControl(timeout_seconds=timeout)
    json.dumps(control.snapshot(), allow_nan=False)


@pytest.mark.parametrize("value", [None, "clock", 1])
def test_invalid_clock_is_rejected(value: Any) -> None:
    with pytest.raises(TypeError):
        ExecutionControl(clock=value)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True, "100"])
def test_non_finite_or_non_numeric_clock_result_is_rejected(value: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        ExecutionControl(clock=lambda: value)


def test_request_id_must_be_a_string() -> None:
    with pytest.raises(TypeError):
        ExecutionControl(request_id=None)  # type: ignore[arg-type]


def test_defaults_and_initial_snapshot(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    assert control.request_id == ""
    assert control.timeout_seconds == 120
    assert control.max_tool_calls == 24
    assert control.snapshot() == {
        "request_id": "",
        "revision": 0,
        "elapsed_ms": 0,
        "remaining_ms": 120_000,
        "timeout_ms": 120_000,
        "max_tool_calls": 24,
        "tool_calls": 0,
        "stop_reason": None,
        "stop_code": None,
        "cancellation_requested": False,
        "in_flight": None,
        "queue_wait_ms": None,
        "state": "queued",
        "status": None,
        "cooperative": True,
    }


def test_queue_wait_and_deadline_include_queue_time(clock: FakeClock) -> None:
    control = ExecutionControl("request-a", timeout_seconds=10, clock=clock)
    clock.advance(2)
    control.mark_running()
    clock.advance(1)
    control.mark_running()
    snapshot = control.snapshot()
    assert snapshot["queue_wait_ms"] == 2000
    assert snapshot["elapsed_ms"] == 3000
    assert snapshot["remaining_ms"] == 7000
    assert snapshot["state"] == "running"
    clock.advance(7)
    with pytest.raises(ExecutionStopped) as caught:
        control.checkpoint("after_queue")
    assert caught.value.code == "DEADLINE_EXCEEDED"
    assert caught.value.detail == {"request_id": "request-a", "phase": "after_queue"}


def test_deadline_exact_boundary_and_read_only_snapshot(clock: FakeClock) -> None:
    control = ExecutionControl(timeout_seconds=1, clock=clock)
    clock.advance(0.5)
    control.checkpoint()
    clock.advance(0.5)
    assert control.snapshot()["remaining_ms"] == 0
    assert control.snapshot()["stop_code"] is None
    with pytest.raises(ExecutionStopped) as caught:
        control.checkpoint("boundary")
    assert caught.value.status == "deadline_exceeded"
    clock.advance(100)
    assert control.snapshot()["remaining_ms"] == 0


def test_expired_request_cannot_start_running(clock: FakeClock) -> None:
    control = ExecutionControl(timeout_seconds=1, clock=clock)
    clock.advance(1)
    with pytest.raises(ExecutionStopped):
        control.mark_running()
    assert control.snapshot()["queue_wait_ms"] is None
    assert control.snapshot()["state"] == "stopping"


def test_cancel_is_idempotent_and_preserves_first_reason(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    assert control.cancel("first") is True
    assert control.cancel("second") is False
    assert control.cancel() is False
    for _ in range(2):
        with pytest.raises(ExecutionStopped) as caught:
            control.checkpoint()
        assert caught.value.code == "REQUEST_CANCELLED"
        assert caught.value.reason == "first"
    assert control.snapshot()["cancellation_requested"] is True
    assert control.snapshot()["state"] == "stopping"


def test_default_cancellation_reason() -> None:
    control = ExecutionControl()
    assert control.cancel()
    assert control.snapshot()["stop_reason"] == "user_cancelled"


def test_cancel_before_deadline_remains_first_reason(clock: FakeClock) -> None:
    control = ExecutionControl(timeout_seconds=1, clock=clock)
    control.cancel("user_left")
    clock.advance(2)
    with pytest.raises(ExecutionStopped) as caught:
        control.checkpoint()
    assert caught.value.code == "REQUEST_CANCELLED"
    assert caught.value.reason == "user_left"
    control.finish()
    assert control.snapshot()["status"] == "cancelled"


@pytest.mark.parametrize("observe_first", [False, True])
def test_elapsed_deadline_wins_over_late_cancel(clock: FakeClock, observe_first: bool) -> None:
    control = ExecutionControl(timeout_seconds=1, clock=clock)
    clock.advance(1)
    if observe_first:
        with pytest.raises(ExecutionStopped):
            control.checkpoint()
    assert control.cancel("too_late") is False
    with pytest.raises(ExecutionStopped) as caught:
        control.checkpoint()
    assert caught.value.code == "DEADLINE_EXCEEDED"
    assert control.snapshot()["stop_reason"] == "deadline_exceeded"
    assert control.snapshot()["cancellation_requested"] is True


def test_zero_tool_budget_blocks_dispatch_but_not_llm(clock: FakeClock) -> None:
    control = ExecutionControl(max_tool_calls=0, clock=clock)
    with control.operation("model", kind="llm"):
        assert control.snapshot()["tool_calls"] == 0
    with pytest.raises(ExecutionStopped) as caught:
        with control.operation("forbidden-write", is_write=True):
            pytest.fail("An over-budget tool must never dispatch")
    assert caught.value.code == "TOOL_BUDGET_EXCEEDED"
    assert control.snapshot()["tool_calls"] == 0
    assert control.snapshot()["in_flight"] is None
    with pytest.raises(ExecutionStopped):
        with control.operation("model-after-stop", kind="llm"):
            pytest.fail("All admission must stop after budget exhaustion")


def test_tool_budget_charges_admission_not_exit(clock: FakeClock) -> None:
    control = ExecutionControl(max_tool_calls=2, clock=clock)
    for index in range(2):
        with control.operation("query"):
            assert control.snapshot()["tool_calls"] == index + 1
        control.checkpoint()
    with control.operation("llm-after-last-allowed-tool", kind="llm"):
        assert control.snapshot()["tool_calls"] == 2
    with pytest.raises(ExecutionStopped) as caught:
        with control.operation("third"):
            pytest.fail("Third dispatch must be denied")
    assert caught.value.status == "tool_budget_exceeded"
    assert control.snapshot()["tool_calls"] == 2


def test_budget_stop_survives_cancel_deadline_and_finish(clock: FakeClock) -> None:
    control = ExecutionControl(timeout_seconds=1, max_tool_calls=0, clock=clock)
    with pytest.raises(ExecutionStopped):
        with control.operation("denied"):
            pytest.fail("No budget")
    clock.advance(2)
    assert control.cancel("later") is False
    control.finish("success")
    snapshot = control.snapshot()
    assert snapshot["stop_code"] == "TOOL_BUDGET_EXCEEDED"
    assert snapshot["stop_reason"] == "tool_budget_exceeded"
    assert snapshot["state"] == snapshot["status"] == "tool_budget_exceeded"


@pytest.mark.parametrize("cause", ["cancel", "deadline"])
def test_stopped_request_never_dispatches_or_charges(clock: FakeClock, cause: str) -> None:
    control = ExecutionControl(timeout_seconds=1, max_tool_calls=0, clock=clock)
    if cause == "cancel":
        control.cancel()
    else:
        clock.advance(1)
    with pytest.raises(ExecutionStopped) as caught:
        with control.operation("denied"):
            pytest.fail("Stopped request dispatched")
    assert caught.value.code == ("REQUEST_CANCELLED" if cause == "cancel" else "DEADLINE_EXCEEDED")
    assert control.snapshot()["tool_calls"] == 0
    assert control.snapshot()["in_flight"] is None


def test_nested_operations_preserve_outer_registration(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    clock.advance(1)
    with control.operation("outer", is_write=True):
        outer = control.snapshot()["in_flight"]
        assert outer["name"] == "outer"
        assert outer["is_write"] is True
        assert outer["active_count"] == 1
        assert control.snapshot()["queue_wait_ms"] == 1000
        with control.operation("inner", kind="llm"):
            inner = control.snapshot()["in_flight"]
            assert inner["name"] == "inner"
            assert inner["kind"] == "llm"
            assert inner["active_count"] == 2
            assert inner["id"] != outer["id"]
            assert [item["name"] for item in inner["operations"]] == ["outer", "inner"]
        assert control.snapshot()["in_flight"]["id"] == outer["id"]
    assert control.snapshot()["in_flight"] is None
    assert control.snapshot()["tool_calls"] == 1


@pytest.mark.parametrize("failure", [ValueError("tool failed"), KeyboardInterrupt(), SystemExit(1)])
def test_exception_cleanup_preserves_exception_and_consumed_budget(failure: BaseException) -> None:
    control = ExecutionControl()
    with pytest.raises(type(failure)) as caught:
        with control.operation("failing"):
            raise failure
    assert caught.value is failure
    assert control.snapshot()["in_flight"] is None
    assert control.snapshot()["tool_calls"] == 1
    control.checkpoint()


@pytest.mark.parametrize("cause", ["cancel", "deadline"])
def test_result_is_persisted_before_post_operation_checkpoint(clock: FakeClock, cause: str) -> None:
    control = ExecutionControl(timeout_seconds=1, clock=clock)
    side_effects = []
    persisted_results = []
    with control.operation("write", is_write=True):
        side_effects.append("committed")
        if cause == "cancel":
            control.cancel()
        else:
            clock.advance(2)
        result = {"rows_updated": 1}
        assert control.snapshot()["in_flight"]["is_write"] is True
    # No synthetic timeout/cancellation may prevent saving this real result.
    persisted_results.append(result)
    assert side_effects == ["committed"]
    assert persisted_results == [{"rows_updated": 1}]
    assert control.snapshot()["in_flight"] is None
    with pytest.raises(ExecutionStopped):
        control.checkpoint("result_persisted")


def test_tool_exception_is_not_replaced_by_a_stop(clock: FakeClock) -> None:
    control = ExecutionControl(timeout_seconds=1, clock=clock)
    failure = OSError("real network failure")
    with pytest.raises(OSError) as caught:
        with control.operation("network"):
            control.cancel()
            clock.advance(2)
            raise failure
    assert caught.value is failure
    assert control.snapshot()["in_flight"] is None


@pytest.mark.parametrize("limit", [0, 1, 4])
def test_concurrent_admission_allows_exactly_n_calls(limit: int, clock: FakeClock) -> None:
    control = ExecutionControl(max_tool_calls=limit, clock=clock)
    workers = 16
    start = threading.Barrier(workers)
    counts_lock = threading.Lock()
    dispatched = []

    def attempt(index: int) -> str:
        start.wait(timeout=5)
        try:
            with control.operation(f"tool-{index}"):
                with counts_lock:
                    dispatched.append(index)
            return "dispatched"
        except ExecutionStopped as error:
            return error.code

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(attempt, range(workers)))
    assert len(dispatched) == results.count("dispatched") == limit
    assert results.count("TOOL_BUDGET_EXCEEDED") == workers - limit
    assert control.snapshot()["tool_calls"] == limit
    assert control.snapshot()["in_flight"] is None


def test_concurrent_cancellations_have_one_winner(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    workers = 12
    start = threading.Barrier(workers)

    def cancel(index: int) -> tuple[str, bool]:
        start.wait(timeout=5)
        reason = f"reason-{index}"
        return reason, control.cancel(reason)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(cancel, range(workers)))
    winners = [reason for reason, accepted in results if accepted]
    assert winners == [control.snapshot()["stop_reason"]]


def test_concurrent_operations_cleanup_out_of_order(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    entered = threading.Event()
    release = threading.Event()

    def first() -> None:
        with control.operation("same-name"):
            entered.set()
            assert release.wait(timeout=5)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(first)
        try:
            assert entered.wait(timeout=5)
            first_id = control.snapshot()["in_flight"]["id"]
            with control.operation("same-name", is_write=True):
                active = control.snapshot()["in_flight"]
                assert active["active_count"] == 2
                second_id = active["id"]
                assert second_id != first_id
                release.set()
                future.result(timeout=5)
                snapshot = control.snapshot()["in_flight"]
                assert snapshot["active_count"] == 1
                assert snapshot["id"] == second_id
        finally:
            release.set()
    assert control.snapshot()["in_flight"] is None


def test_cancellation_does_not_interrupt_in_flight_synchronous_work(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    entered = threading.Event()
    release = threading.Event()

    def write() -> str:
        with control.operation("write", is_write=True):
            entered.set()
            assert release.wait(timeout=5)
        return "real-result"

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(write)
        try:
            assert entered.wait(timeout=5)
            assert control.cancel()
            assert not future.done()
            assert control.snapshot()["in_flight"]["name"] == "write"
            release.set()
            assert future.result(timeout=5) == "real-result"
        finally:
            release.set()
    with pytest.raises(ExecutionStopped):
        control.checkpoint()


def test_callback_is_outside_lock_and_events_cover_lifecycle(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    events = []
    lock_observations = []

    def callback(event: dict[str, Any]) -> None:
        # Nonblocking inspection makes a lock-regression fail instead of hanging.
        acquired = control._lock.acquire(blocking=False)
        lock_observations.append(acquired)
        if acquired:
            control._lock.release()
            assert control.snapshot()["request_id"] == ""
        events.append(event)

    control.set_event_callback(callback)
    control.mark_running()
    with control.operation("tool"):
        pass
    control.cancel()
    control.finish()
    assert len(events) == 6
    assert all(lock_observations)
    assert all(event["type"] == "execution_status" for event in events)
    assert events[0]["execution"]["state"] == "queued"
    assert events[2]["execution"]["in_flight"]["name"] == "tool"
    assert events[3]["execution"]["in_flight"] is None
    assert events[-1]["execution"]["state"] == "cancelled"
    assert [event["execution"]["revision"] for event in events] == list(range(1, 7))
    assert control.snapshot() == events[-1]["execution"]
    json.dumps(events, allow_nan=False)


@pytest.mark.parametrize("cause", ["deadline", "budget"])
def test_stop_transitions_emit_status_events(clock: FakeClock, cause: str) -> None:
    control = ExecutionControl(timeout_seconds=1, max_tool_calls=0, clock=clock)
    events = []
    control.set_event_callback(events.append)
    with pytest.raises(ExecutionStopped):
        if cause == "deadline":
            clock.advance(1)
            control.checkpoint()
        else:
            with control.operation("denied"):
                pytest.fail("No budget")
    assert events[-1]["execution"]["stop_code"] == (
        "DEADLINE_EXCEEDED" if cause == "deadline" else "TOOL_BUDGET_EXCEEDED"
    )
    assert len(events) == 2
    assert events[1]["execution"]["revision"] > events[0]["execution"]["revision"]
    assert control.snapshot() == events[-1]["execution"]


def test_revision_reads_are_pure_but_timing_remains_live(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    initial = control.snapshot()
    clock.advance(1)
    control.checkpoint()
    later = control.snapshot()
    assert initial["revision"] == later["revision"] == 0
    assert later["elapsed_ms"] == 1000
    assert later["state"] == initial["state"] == "queued"
    control.mark_running()
    running = control.snapshot()
    control.mark_running()
    control.checkpoint()
    assert running["revision"] == 1
    assert control.snapshot() == running


@pytest.mark.parametrize("cause", ["cancel", "deadline", "budget"])
def test_unobserved_mutations_advance_revision_and_registration_is_current(
    clock: FakeClock, cause: str
) -> None:
    control = ExecutionControl(timeout_seconds=1, max_tool_calls=1, clock=clock)
    snapshots = [control.snapshot()]
    control.mark_running()
    snapshots.append(control.snapshot())
    with control.operation("only-tool"):
        snapshots.append(control.snapshot())
    snapshots.append(control.snapshot())
    if cause == "cancel":
        assert control.cancel("first")
    elif cause == "deadline":
        clock.advance(1)
        with pytest.raises(ExecutionStopped):
            control.checkpoint()
    else:
        with pytest.raises(ExecutionStopped):
            with control.operation("over-budget"):
                pytest.fail("No budget")
    snapshots.append(control.snapshot())
    if cause != "cancel":
        assert control.cancel("later") is False
        snapshots.append(control.snapshot())
        assert snapshots[-1]["cancellation_requested"] is True
        assert snapshots[-1]["stop_reason"] == snapshots[-2]["stop_reason"]
    control.finish()
    snapshots.append(control.snapshot())
    assert [snapshot["revision"] for snapshot in snapshots] == list(range(len(snapshots)))
    events = []
    control.set_event_callback(events.append)
    registered = control.snapshot()
    assert registered == events[0]["execution"]
    assert registered == {**snapshots[-1], "revision": snapshots[-1]["revision"] + 1}
    control.finish("ignored")
    assert control.cancel("ignored") is False
    assert control.snapshot() == registered


def test_blocked_initial_callback_arrives_after_cancel_and_final_summary(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    entered = threading.Event()
    release = threading.Event()
    released_in_time = []
    events = []

    def callback(event: dict[str, Any]) -> None:
        if event["execution"]["state"] == "queued":
            entered.set()
            released_in_time.append(release.wait(timeout=5))
        events.append(event)

    with ThreadPoolExecutor(max_workers=1) as pool:
        registration = pool.submit(control.set_event_callback, callback)
        try:
            assert entered.wait(timeout=5)
            assert control.cancel("first")
            cancelled = control.snapshot()
            control.finish()
            summary = control.snapshot()
            assert events[-1]["execution"] == summary
        finally:
            release.set()
        registration.result(timeout=5)

    assert released_in_time == [True]
    assert [event["execution"]["revision"] for event in events] == [2, 3, 1]
    assert cancelled["revision"] < summary["revision"]
    assert events[-1]["execution"]["state"] == "queued"
    assert control.snapshot() == summary
    # Model a revision-aware consumer, including a last-summary snapshot.
    latest = cancelled
    for snapshot in [summary, *(event["execution"] for event in events)]:
        if snapshot["revision"] == latest["revision"]:
            assert snapshot == latest
        if snapshot["revision"] > latest["revision"]:
            latest = snapshot
    assert latest == summary
    assert latest["state"] == "cancelled"


@pytest.mark.parametrize("first", ["cancel", "deadline", "budget", "finish"])
def test_first_stop_and_finish_are_latched_before_blocked_callback_returns(
    clock: FakeClock, first: str
) -> None:
    control = ExecutionControl(timeout_seconds=1, max_tool_calls=0, clock=clock)
    entered = threading.Event()
    release = threading.Event()
    released_in_time = []
    events = []

    def callback(event: dict[str, Any]) -> None:
        if event["execution"]["revision"] == 2:
            entered.set()
            released_in_time.append(release.wait(timeout=5))
        events.append(event)

    def first_transition() -> None:
        if first == "cancel":
            assert control.cancel("first-reason")
        elif first == "finish":
            control.finish("success")
        else:
            with pytest.raises(ExecutionStopped):
                if first == "deadline":
                    clock.advance(1)
                    control.checkpoint()
                else:
                    with control.operation("denied"):
                        pytest.fail("No budget")

    control.set_event_callback(callback)
    with ThreadPoolExecutor(max_workers=1) as pool:
        transition = pool.submit(first_transition)
        try:
            assert entered.wait(timeout=5)
            latched = control.snapshot()
            clock.advance(2)
            assert control.cancel("second-reason") is False
            control.finish("ignored")
            final = control.snapshot()
            assert final["stop_reason"] == latched["stop_reason"]
            assert final["stop_code"] == latched["stop_code"]
            assert final["status"] == {
                "cancel": "cancelled", "deadline": "deadline_exceeded",
                "budget": "tool_budget_exceeded", "finish": "success",
            }[first]
            if first == "finish":
                assert final == latched
                assert final["cancellation_requested"] is False
            else:
                assert final["revision"] > latched["revision"]
        finally:
            release.set()
        transition.result(timeout=5)
    assert released_in_time == [True]
    assert events[-1]["execution"] == latched
    assert all(event["execution"]["revision"] <= final["revision"] for event in events)
    assert control.snapshot() == final


def test_callback_failures_do_not_affect_dispatch_or_cleanup(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)

    def broken_callback(event: dict[str, Any]) -> None:
        raise RuntimeError("observer failed")

    control.set_event_callback(broken_callback)
    control.mark_running()
    with control.operation("tool"):
        result = "real result"
    assert result == "real result"
    assert control.snapshot()["in_flight"] is None
    assert control.cancel()
    with pytest.raises(ExecutionStopped):
        control.checkpoint()
    control.finish()
    assert control.snapshot()["state"] == "cancelled"


def test_callback_can_be_removed(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    events = []
    control.set_event_callback(events.append)
    control.set_event_callback(None)
    control.mark_running()
    assert len(events) == 1


def test_snapshot_and_event_mutations_do_not_change_internal_state(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    events = []
    control.set_event_callback(events.append)
    with control.operation("original"):
        snapshot = control.snapshot()
        original_revision = snapshot["revision"]
        snapshot["revision"] = 999
        snapshot["tool_calls"] = 999
        snapshot["in_flight"]["name"] = "changed"
        snapshot["in_flight"]["operations"][0]["name"] = "changed"
        events[-1]["execution"]["in_flight"]["operations"].clear()
        real = control.snapshot()
        assert real["revision"] == original_revision
        assert real["tool_calls"] == 1
        assert real["in_flight"]["name"] == "original"
        assert real["in_flight"]["operations"][0]["name"] == "original"


def test_callback_cannot_rewrite_snapshots_or_revision(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    with control.operation("original"):
        saved = control.snapshot()
        callback_snapshots = []

        def corrupt(event: dict[str, Any]) -> None:
            snapshot = event["execution"]
            snapshot["revision"] = -1
            snapshot["state"] = "corrupted"
            snapshot["in_flight"]["name"] = "corrupted"
            snapshot["in_flight"]["operations"][0]["name"] = "corrupted"
            snapshot["in_flight"]["operations"].clear()
            event.clear()
            callback_snapshots.append(control.snapshot())

        control.set_event_callback(corrupt)
        current = control.snapshot()
        assert current == {**saved, "revision": saved["revision"] + 1}
        assert callback_snapshots == [current]
        events = []
        control.set_event_callback(events.append)
        assert events[-1]["execution"] == control.snapshot()
        assert events[-1]["execution"]["revision"] > current["revision"]


@pytest.mark.parametrize("status", ["success", "error", "failed"])
def test_finish_is_terminal_idempotent_and_freezes_elapsed(clock: FakeClock, status: str) -> None:
    control = ExecutionControl(timeout_seconds=10, clock=clock)
    control.mark_running()
    clock.advance(2)
    control.finish(status)
    final = control.snapshot()
    assert final["state"] == "completed"
    assert final["status"] == status
    clock.advance(20)
    control.finish("other-status")
    assert control.cancel() is False
    with pytest.raises(RuntimeError, match="finished"):
        control.mark_running()
    with pytest.raises(RuntimeError, match="finished"):
        control.checkpoint()
    with pytest.raises(RuntimeError, match="finished"):
        with control.operation("restart"):
            pytest.fail("Finished request restarted")
    assert control.snapshot() == final


def test_finish_after_deadline_cannot_report_success(clock: FakeClock) -> None:
    control = ExecutionControl(timeout_seconds=1, clock=clock)
    clock.advance(1)
    control.finish()
    assert control.snapshot()["state"] == "deadline_exceeded"
    assert control.snapshot()["status"] == "deadline_exceeded"
    with pytest.raises(ExecutionStopped) as caught:
        control.checkpoint()
    assert caught.value.code == "DEADLINE_EXCEEDED"
    with pytest.raises(RuntimeError, match="finished"):
        control.mark_running()


@pytest.mark.parametrize("cancelled", [False, True])
def test_finish_keeps_active_work_visible_until_it_returns(clock: FakeClock, cancelled: bool) -> None:
    control = ExecutionControl(clock=clock)
    with control.operation("already-dispatched"):
        if cancelled:
            control.cancel("original-stop")
        control.finish()
        finishing = control.snapshot()
        assert control.snapshot()["state"] == "stopping"
        assert control.snapshot()["in_flight"]["name"] == "already-dispatched"
        with pytest.raises(RuntimeError):
            control.mark_running()
        clock.advance(1)
    snapshot = control.snapshot()
    assert snapshot["revision"] > finishing["revision"]
    assert snapshot["state"] == ("cancelled" if cancelled else "completed")
    assert snapshot["stop_reason"] == ("original-stop" if cancelled else None)
    assert snapshot["in_flight"] is None
    assert snapshot["elapsed_ms"] == 1000


def test_helpers_without_control_are_noops_and_preserve_body_errors() -> None:
    def isolated() -> None:
        assert get_execution_control() is None
        checkpoint("legacy")
        with tool_operation("legacy", is_write=True):
            pass
        with pytest.raises(ValueError, match="body"):
            with tool_operation("legacy"):
                raise ValueError("body")

    Context().run(isolated)


def test_nested_activation_restores_previous_control_after_exception(clock: FakeClock) -> None:
    previous = get_execution_control()
    outer = ExecutionControl("outer", clock=clock)
    inner = ExecutionControl("inner", clock=clock)
    with activate(outer) as active:
        assert active is outer
        with pytest.raises(ValueError):
            with activate(inner):
                assert get_execution_control() is inner
                raise ValueError("restore scope")
        assert get_execution_control() is outer
    assert get_execution_control() is previous


def test_helpers_delegate_to_active_control(clock: FakeClock) -> None:
    control = ExecutionControl(clock=clock)
    with activate(control):
        with tool_operation("write", is_write=True):
            assert control.snapshot()["in_flight"]["is_write"] is True
        control.cancel()
        with pytest.raises(ExecutionStopped) as caught:
            checkpoint("delegated")
        assert caught.value.detail["phase"] == "delegated"
        with pytest.raises(ExecutionStopped):
            with tool_operation("denied"):
                pytest.fail("Wrapper ignored active cancellation")
    assert control.snapshot()["tool_calls"] == 1


def test_contexts_are_isolated(clock: FakeClock) -> None:
    first, second = Context(), Context()
    a = ExecutionControl("a", clock=clock)
    b = ExecutionControl("b", clock=clock)

    def check() -> None:
        with activate(a):
            assert get_execution_control() is a
            assert second.run(get_execution_control) is None

            def in_second() -> None:
                with activate(b):
                    assert get_execution_control() is b

            second.run(in_second)
            assert get_execution_control() is a

    first.run(check)
    assert first.run(get_execution_control) is None
    assert second.run(get_execution_control) is None


def test_thread_scope_does_not_leak(clock: FakeClock) -> None:
    parent = ExecutionControl("parent", clock=clock)
    child = ExecutionControl("child", clock=clock)

    def worker() -> None:
        assert get_execution_control() is None
        with activate(child):
            with tool_operation("child-tool"):
                assert get_execution_control() is child
        assert get_execution_control() is None

    with activate(parent):
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(worker).result(timeout=5)
            pool.submit(worker).result(timeout=5)
        assert get_execution_control() is parent
    assert parent.snapshot()["tool_calls"] == 0
    assert child.snapshot()["tool_calls"] == 2


def test_async_task_scope_isolation_and_restoration(clock: FakeClock) -> None:
    async def run() -> None:
        parent = ExecutionControl("parent", clock=clock)
        a = ExecutionControl("a", clock=clock)
        b = ExecutionControl("b", clock=clock)
        both_entered = asyncio.Event()
        entered = []

        async def worker(control: ExecutionControl) -> None:
            assert get_execution_control() is parent
            with activate(control):
                entered.append(control.request_id)
                if len(entered) == 2:
                    both_entered.set()
                await both_entered.wait()
                assert get_execution_control() is control
                with tool_operation("task-tool"):
                    pass
            assert get_execution_control() is parent

        with activate(parent):
            await asyncio.wait_for(asyncio.gather(worker(a), worker(b)), timeout=5)
            assert get_execution_control() is parent
        assert a.snapshot()["tool_calls"] == b.snapshot()["tool_calls"] == 1
        assert parent.snapshot()["tool_calls"] == 0

    asyncio.run(run())