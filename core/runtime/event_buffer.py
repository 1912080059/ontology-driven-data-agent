"""Bounded worker-to-SSE transport, not a tool-result or persistence queue.

Overflow discards undelivered telemetry and closes with an explicit error. It
never raises a cancellation at an emit site: dispatched writes must still return
their real results to the agent and be saved while the worker owns its lock.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections import deque
from collections.abc import Callable


class EventBuffer:
    """Single async consumer, thread-safe producers; no waiting for the client.

    Limits include the terminal sentinel (one slot is reserved for normal
    finish). Byte accounting is UTF-8 JSON, excluding SSE framing/Python object
    overhead. Serialization is once per accepted candidate, under the lock, so
    concurrent producers cannot accumulate serialized copies. An oversized
    candidate can temporarily allocate more than the limit during json.dumps;
    it is never retained in the queue. Input payloads remain caller-owned.
    """

    MAX_EVENTS = 256
    MAX_BYTES = 1024 * 1024
    MAX_EVENT_BYTES = 256 * 1024

    def __init__(
        self, loop: asyncio.AbstractEventLoop, on_stop: Callable[[str], object]
    ) -> None:
        self._loop = loop
        self._on_stop = on_stop
        self._lock = threading.Lock()
        self._ready = asyncio.Event()
        self._items: deque[tuple[str | None, int]] = deque()
        self._bytes = 0
        self._pending = False
        self._ended = False
        self._closed = False
        self._failed = False

    @property
    def failed(self) -> bool:
        with self._lock:
            return self._failed

    def _stop(self, reason: str) -> None:
        # cancel() may synchronously emit another event. Never hold our lock or
        # let an observer exception replace the actual result of a tool write.
        try:
            self._on_stop(reason)
        except Exception:
            pass

    def _fail_locked(self, code: str) -> None:
        error = json.dumps({
            "type": "error", "code": code,
            "message": "事件流已中止；在途操作仍可能完成，不代表写入已回滚。",
            "detail": {"events_lost": True, "in_flight_may_complete": True},
        }, ensure_ascii=False)
        size = len(error.encode("utf-8"))
        self._items.clear()
        self._items.extend(((error, size), (None, 0)))
        self._bytes = size
        self._ended = self._failed = True

    def put(self, event: dict) -> bool:
        """Accept telemetry, or latch fail-closed; False never means rollback."""
        reason = ""
        with self._lock:
            if self._ended or self._closed:
                return False
            try:
                payload = json.dumps(event, ensure_ascii=False)
                size = len(payload.encode("utf-8"))
            except Exception:  # Telemetry must not replace a real tool result.
                self._fail_locked("STREAM_SERIALIZATION_FAILED")
                reason = "stream_serialization_failed"
            else:
                if (len(self._items) >= self.MAX_EVENTS - 1
                        or size > self.MAX_EVENT_BYTES
                        or self._bytes + size > self.MAX_BYTES):
                    self._fail_locked("STREAM_BACKPRESSURE")
                    reason = "slow_consumer"
                else:
                    self._items.append((payload, size))
                    self._bytes += size
        self._notify()
        if reason:
            self._stop(reason)
        return not reason

    def finish(self) -> None:
        """Append a reserved sentinel, without evicting an answer/error."""
        with self._lock:
            if self._ended or self._closed:
                return
            self._ended = True
            self._items.append((None, 0))
        self._notify()

    def close(self) -> None:
        """Consumer abandoned the stream; late emits and finish are no-ops."""
        with self._lock:
            self._closed = True
            self._items.clear()
            self._bytes = 0
        # Consumer-side cleanup; no new loop callbacks after disconnect.

    def _notify(self) -> None:
        with self._lock:
            if self._pending or self._closed:
                return
            self._pending = True
        # Registration is outside both buffer/control locks. The reservation
        # covers the gap before registration and all concurrent producers.
        try:
            self._loop.call_soon_threadsafe(self._wake)
        except RuntimeError:
            with self._lock:
                self._pending = False
                self._closed = True
                self._items.clear()
                self._bytes = 0
            self._stop("client_disconnected")

    def _wake(self) -> None:
        with self._lock:
            self._pending = False
            self._ready.set()

    async def get(self) -> str | None:
        """Return pre-serialized JSON or terminal sentinel, without lost wakes."""
        while True:
            with self._lock:
                if self._items:
                    payload, size = self._items.popleft()
                    self._bytes -= size
                    return payload
                if self._closed or self._ended:
                    return None
                self._ready.clear()
            await self._ready.wait()