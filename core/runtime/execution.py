"""Thread-safe, cooperative request cancellation, deadlines and tool admission.

Admission is the dispatch boundary, not a promise that synchronous I/O can be
interrupted. Already dispatched side effects CANNOT be rolled back by this
controller. There are no watchdog threads, thread kills or hard-timeout claims.
Persist a real tool result after ``operation`` exits, then call ``checkpoint``:
the context manager deliberately never checks for cancellation on exit.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from core.runtime.exceptions import AgentError


_STOP_STATUSES = {
    "REQUEST_CANCELLED": "cancelled",
    "DEADLINE_EXCEEDED": "deadline_exceeded",
    "TOOL_BUDGET_EXCEEDED": "tool_budget_exceeded",
}
EventCallback = Callable[[dict[str, Any]], None]
_Notification = tuple[EventCallback, dict[str, Any]] | None


class ExecutionStopped(AgentError):
    """A latched cooperative stop, with a stable error code and public status."""

    def __init__(
        self, code: str, reason: str = "", detail: dict[str, Any] | None = None
    ) -> None:
        if code not in _STOP_STATUSES:
            raise ValueError(f"Unknown execution stop code: {code}")
        self.reason = reason or _STOP_STATUSES[code]
        super().__init__(self.reason, code=code, detail=detail)

    @property
    def status(self) -> str:
        return _STOP_STATUSES[self.code]


def _finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a finite number")
    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be finite") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _milliseconds(seconds: float) -> int:
    # Split before multiplication so even a very large finite timeout stays
    # JSON-safe (no float infinity). Milliseconds are rounded to integers.
    whole = int(seconds)
    return whole * 1000 + round((seconds - whole) * 1000)


class ExecutionControl:
    """One request's lifecycle; all mutable state is protected by one lock.

    The deadline includes time queued. The first stop observed under the lock
    wins; an already elapsed deadline takes precedence over a new cancellation.
    ``cancel`` returns True only when it establishes REQUEST_CANCELLED.
    Snapshots are read-only observations, not implicit checkpoints.

    ``revision`` orders notification observations under the lock, even without
    an observer. It is not a strict state version: observer registration also
    advances it, while snapshot reads do not (their timing fields remain live).
    Events with the same revision describe the same state; delivery can reorder.

    Concurrent/nested operations are tracked separately. ``in_flight`` exposes
    the newest active operation plus ``active_count`` and an ``operations`` list
    of every active operation, or None. Finishing closes admission permanently;
    if I/O is still active, state remains stopping until its scopes unwind.
    """

    def __init__(
        self,
        request_id: str = "",
        timeout_seconds: float = 120,
        max_tool_calls: int = 24,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not isinstance(request_id, str):
            raise TypeError("request_id must be a string")
        timeout = _finite_number(timeout_seconds, "timeout_seconds")
        if timeout <= 0:
            raise ValueError("timeout_seconds must be positive")
        if isinstance(max_tool_calls, bool) or not isinstance(max_tool_calls, int):
            raise TypeError("max_tool_calls must be an integer")
        if max_tool_calls < 0:
            raise ValueError("max_tool_calls must be non-negative")
        if not callable(clock):
            raise TypeError("clock must be callable")
        self._request_id = request_id
        self._timeout_seconds = timeout
        self._max_tool_calls = max_tool_calls
        self._clock = clock
        self._created_at = self._now()
        self._lock = threading.Lock()
        self._tool_calls = 0
        self._next_operation_id = 0
        self._active: dict[int, dict[str, Any]] = {}
        self._stop_reason: str | None = None
        self._stop_code: str | None = None
        self._cancellation_requested = False
        self._queue_wait_ms: int | None = None
        self._state = "queued"
        self._status: str | None = None
        self._finished = False
        self._finished_at: float | None = None
        self._callback: EventCallback | None = None
        self._revision = 0

    @property
    def request_id(self) -> str:
        return self._request_id

    @property
    def timeout_seconds(self) -> float:
        return self._timeout_seconds

    @property
    def max_tool_calls(self) -> int:
        return self._max_tool_calls

    def _now(self) -> float:
        return _finite_number(self._clock(), "clock result")

    def _elapsed(self, now: float) -> float:
        return max(0.0, now - self._created_at)

    def _stop_locked(self, code: str, reason: str) -> bool:
        if self._stop_code is not None or self._finished:
            return False
        self._stop_code = code
        self._stop_reason = reason
        self._state = "stopping"
        return True

    def _observe_deadline_locked(self, now: float) -> bool:
        if self._elapsed(now) >= self._timeout_seconds:
            return self._stop_locked("DEADLINE_EXCEEDED", "deadline_exceeded")
        return False

    def _guard_locked(self, now: float, phase: str) -> tuple[Exception | None, bool]:
        changed = self._observe_deadline_locked(now)
        if self._stop_code is not None:
            return ExecutionStopped(
                self._stop_code,
                self._stop_reason or "",
                {"request_id": self._request_id, "phase": phase},
            ), changed
        if self._finished:
            return RuntimeError("Execution has already finished"), changed
        return None, changed

    def _mark_running_locked(self, now: float) -> bool:
        if self._state != "queued":
            return False
        self._queue_wait_ms = _milliseconds(self._elapsed(now))
        self._state = "running"
        return True

    def _snapshot_locked(self, now: float) -> dict[str, Any]:
        elapsed = self._elapsed(self._finished_at if self._finished_at is not None else now)
        operations = [dict(operation) for operation in self._active.values()]
        in_flight = None
        if operations:
            in_flight = {
                **operations[-1],
                "active_count": len(operations),
                "operations": operations,
            }
        return {
            "request_id": self._request_id,
            "revision": self._revision,
            "elapsed_ms": _milliseconds(elapsed),
            "remaining_ms": _milliseconds(max(0.0, self._timeout_seconds - elapsed)),
            "timeout_ms": _milliseconds(self._timeout_seconds),
            "max_tool_calls": self._max_tool_calls,
            "tool_calls": self._tool_calls,
            "stop_reason": self._stop_reason,
            "stop_code": self._stop_code,
            "cancellation_requested": self._cancellation_requested,
            "in_flight": in_flight,
            "queue_wait_ms": self._queue_wait_ms,
            "state": self._state,
            "status": self._status,
            "cooperative": True,
        }

    def _notification_locked(self, now: float) -> _Notification:
        # Advance before checking the observer so unobserved mutations cannot
        # share an older event's revision in a later snapshot/summary.
        self._revision += 1
        if self._callback is None:
            return None
        return self._callback, {
            "type": "execution_status",
            "execution": self._snapshot_locked(now),
        }

    @staticmethod
    def _emit(notification: _Notification) -> None:
        # Never invoke application code while holding the execution-state lock.
        # Each event is detached; observers cannot mutate controller internals.
        if notification is not None:
            callback, event = notification
            try:
                callback(event)
            except Exception:
                # Telemetry is best effort and must not change execution results.
                pass

    def set_event_callback(self, callback: EventCallback | None) -> None:
        """Replace/clear the observer, emitting an initial snapshot when set.

        Callbacks may run concurrently; consumers should ignore older revisions
        rather than relying on delivery order.
        """
        if callback is not None and not callable(callback):
            raise TypeError("callback must be callable or None")
        with self._lock:
            self._callback = callback
            notification = self._notification_locked(self._now())
        self._emit(notification)

    def cancel(self, reason: str = "user_cancelled") -> bool:
        if not isinstance(reason, str):
            raise TypeError("reason must be a string")
        with self._lock:
            if self._finished:
                return False
            now = self._now()
            changed = not self._cancellation_requested
            self._cancellation_requested = True
            changed = self._observe_deadline_locked(now) or changed
            accepted = self._stop_locked("REQUEST_CANCELLED", reason or "user_cancelled")
            notification = self._notification_locked(now) if changed or accepted else None
        self._emit(notification)
        return accepted

    def checkpoint(self, phase: str = "") -> None:
        with self._lock:
            now = self._now()
            error, changed = self._guard_locked(now, phase)
            notification = self._notification_locked(now) if changed else None
        self._emit(notification)
        if error is not None:
            raise error

    def mark_running(self) -> None:
        with self._lock:
            now = self._now()
            if self._finished:
                raise RuntimeError("Execution has already finished")
            error, changed = self._guard_locked(now, "mark_running")
            if error is None:
                changed = self._mark_running_locked(now) or changed
            notification = self._notification_locked(now) if changed else None
        self._emit(notification)
        if error is not None:
            raise error

    @contextmanager
    def operation(
        self, name: str, kind: str = "tool", is_write: bool = False
    ) -> Iterator[None]:
        """Atomically check, charge and register admission, cleaning up on exit.

        Cancellation after admission cannot recall a dispatched write or abort
        blocking synchronous I/O. In particular, exit never raises a *new* stop:
        the caller must first persist the real result and then checkpoint.
        """
        if not isinstance(name, str) or not isinstance(kind, str):
            raise TypeError("operation name and kind must be strings")
        if not isinstance(is_write, bool):
            raise TypeError("is_write must be a boolean")
        operation_id = None
        with self._lock:
            now = self._now()
            error, changed = self._guard_locked(now, name)
            if error is None and kind == "tool" and self._tool_calls >= self._max_tool_calls:
                changed = self._stop_locked("TOOL_BUDGET_EXCEEDED", "tool_budget_exceeded")
                error, _ = self._guard_locked(now, name)
            if error is None:
                self._mark_running_locked(now)
                if kind == "tool":
                    self._tool_calls += 1
                self._next_operation_id += 1
                operation_id = self._next_operation_id
                self._active[operation_id] = {
                    "id": operation_id,
                    "name": name,
                    "kind": kind,
                    "is_write": is_write,
                    "started_elapsed_ms": _milliseconds(self._elapsed(now)),
                }
                changed = True
            notification = self._notification_locked(now) if changed else None
        if error is not None:
            self._emit(notification)
            raise error
        assert operation_id is not None
        try:
            self._emit(notification)
            yield
        finally:
            with self._lock:
                del self._active[operation_id]
                now = self._now()
                if self._finished and not self._active:
                    self._finished_at = now
                    self._state = _STOP_STATUSES[self._stop_code] if self._stop_code else "completed"
                notification = self._notification_locked(now)
            self._emit(notification)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked(self._now())

    def finish(self, status: str = "success") -> None:
        """Permanently close admission; the latched stop overrides final status.

        Repeated calls are no-ops. Active operations remain visible until they
        return; finish does not join, kill, roll back, or pretend to stop them.
        """
        if not isinstance(status, str) or not status:
            raise ValueError("status must be a non-empty string")
        with self._lock:
            if self._finished:
                return
            now = self._now()
            self._observe_deadline_locked(now)
            self._finished = True
            self._status = _STOP_STATUSES[self._stop_code] if self._stop_code else status
            if self._active:
                self._state = "stopping"
            else:
                self._finished_at = now
                self._state = _STOP_STATUSES[self._stop_code] if self._stop_code else "completed"
            notification = self._notification_locked(now)
        self._emit(notification)


_execution_control: ContextVar[ExecutionControl | None] = ContextVar(
    "execution_control", default=None
)


@contextmanager
def activate(control: ExecutionControl) -> Iterator[ExecutionControl]:
    """Bind to this context (including async task context), restoring on exit.

    New OS threads do not automatically inherit ContextVars; explicitly pass a
    control or use copy_context when dispatching work to a thread pool.
    """
    token = _execution_control.set(control)
    try:
        yield control
    finally:
        _execution_control.reset(token)


def get_execution_control() -> ExecutionControl | None:
    return _execution_control.get()


def checkpoint(phase: str = "") -> None:
    control = get_execution_control()
    if control is not None:
        control.checkpoint(phase)


@contextmanager
def tool_operation(name: str, is_write: bool = False) -> Iterator[None]:
    control = get_execution_control()
    if control is None:
        yield
    else:
        with control.operation(name, is_write=is_write):
            yield