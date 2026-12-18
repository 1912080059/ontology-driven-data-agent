"""真实 SessionStore + 内存 Redis 替身，经 HTTP/SSE 验证保存与业务边界。"""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

os.environ["REDIS_ENABLED"] = "false"

import api
from core.storage.session_store import SessionStore


class FakeRedis:
    def __init__(self, mode="saved"):
        self.mode = mode
        self.data = {}
        self.writes = 0

    def pipeline(self):
        redis = self

        class Pipeline:
            def __init__(self):
                self.commands = []

            def set(self, key, value, ex=None):
                self.commands.append(("set", key, value))

            def get(self, key):
                self.commands.append(("get", key))

            def expire(self, key, ttl):
                self.commands.append(("expire", key))

            def execute(self):
                writing = any(c[0] == "set" for c in self.commands)
                if writing:
                    redis.writes += 1
                    if redis.mode == "execute_error":
                        raise ConnectionError("execute failed")
                results = []
                for command in self.commands:
                    if command[0] == "set":
                        redis.data[command[1]] = command[2]
                        results.append(True)
                    elif command[0] == "get":
                        results.append(redis.data.get(command[1]))
                    else:
                        results.append(True)
                if writing and redis.mode == "written_timeout":
                    raise TimeoutError("written but acknowledgement lost")
                return results

        return Pipeline()

    def scan(self, cursor, match, count):
        return 0, [key for key in self.data if key.startswith("session:meta:")]

    def get(self, key):
        return self.data.get(key)


class BusinessAgent:
    stop = False

    def __init__(self):
        self.messages = [{"role": "system", "content": "system"}]
        self.memory = SimpleNamespace(_summary="summary")
        self.calls = 0
        self.control = None

    def runtime_meta(self):
        return {"handle_seq": 7}

    def load_runtime_meta(self, meta):
        pass

    def run(self, message, event_callback, execution_control, **kwargs):
        self.calls += 1
        self.control = execution_control
        self.messages.extend([
            {"role": "user", "content": message},
            {"role": "user", "name": "conversation_memory", "content": "hidden"},
            {"role": "user", "name": "tool_evidence_memory", "content": "hidden"},
            {"role": "user", "content": "[实时反思教训]hidden"},
            {"role": "assistant", "content": None, "tool_calls": []},
            {"role": "tool", "content": "hidden"},
            {"role": "assistant", "content": "   "},
            {"role": "assistant", "content": "保留业务答案"},
        ])
        if self.stop:
            event_callback({"type": "answer_chunk", "text": "保留部分答案"})
            execution_control.cancel("user_cancelled")
            execution_control.checkpoint("test_stop")
            raise AssertionError("expected ExecutionStopped")
        execution_control.finish(status="success")
        return "保留业务答案"


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setattr(api, "AGENT_API_KEY", "receipt-key")
    monkeypatch.setattr(api, "AgentLoop", BusinessAgent)
    for name in ("_sessions", "_session_meta", "_session_run_locks",
                 "_session_init_locks", "_session_leases", "_request_controls"):
        monkeypatch.setattr(api, name, {})


@pytest.mark.parametrize("mode,expected", [
    ("saved", "saved"), ("disabled", "memory_only"),
    ("execute_error", "unconfirmed"), ("written_timeout", "unconfirmed"),
    ("legacy_none", "unconfirmed"), ("escaped_error", "unconfirmed"),
])
@pytest.mark.parametrize("stopped", [False, True])
def test_save_receipt_does_not_replay_or_change_business(monkeypatch, mode, expected, stopped):
    redis = FakeRedis(mode)
    store = SessionStore(None if mode == "disabled" else redis)
    if mode == "legacy_none":
        monkeypatch.setattr(store, "save", lambda *args: None)
    if mode == "escaped_error":
        def fail(*args):
            raise RuntimeError("legacy store escaped")
        monkeypatch.setattr(store, "save", fail)
    monkeypatch.setattr(api, "_session_store", store)
    monkeypatch.setattr(BusinessAgent, "stop", stopped)
    with TestClient(api.app) as client:
        response = client.post("/api/chat", headers={"X-API-Key": "receipt-key"},
                               json={"session_id": "receipt", "message": "只运行一次"})
    assert response.status_code == 200
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    types = [e["type"] for e in events]
    assert types.count("done") == 1 and types[-1] == "done"
    assert types.count("session_persistence") == 1
    receipt = next(e for e in events if e["type"] == "session_persistence")
    assert receipt["status"] == expected
    assert receipt["retryable"] is False
    assert receipt["request_id"] == response.headers["X-Request-ID"]
    assert receipt["session_id"] == "receipt"
    assert types.index("session_persistence") < types.index("done")
    assert not any(e.get("code") == "SESSION_SAVE_FAILED" for e in events)
    agent = api._sessions["receipt"]
    assert agent.calls == 1
    assert agent.control.snapshot()["status"] == ("cancelled" if stopped else "success")
    if stopped:
        assert any(e.get("code") == "REQUEST_CANCELLED" for e in events)
        assert any(e.get("text") == "保留部分答案" for e in events)
    else:
        assert next(e for e in events if e["type"] == "answer")["text"] == "保留业务答案"
        assert types.index("answer") < types.index("session_persistence")
    assert not api._session_leases and not api._request_controls
    assert not api._get_session_run_lock("receipt").locked()
    assert not api._session_init_locks["receipt"].locked()
    if mode in {"saved", "written_timeout"}:
        assert redis.writes == 1
        assert json.loads(redis.data["session:meta:receipt"])["message_count"] == 2
    assert api.list_sessions()["sessions"][0]["message_count"] == 2
    assert api.get_session("receipt")["message_count"] == 2
    if mode in {"saved", "written_timeout"}:
        api._sessions.clear()
        assert api.list_sessions()["sessions"][0]["message_count"] == 2
        assert api.get_session("receipt")["message_count"] == 2


def test_legacy_redis_count_is_unknown_in_list_and_projected_in_detail(monkeypatch):
    redis = FakeRedis()
    redis.data["session:meta:old"] = json.dumps({"message_count": 99})
    redis.data["session:messages:old"] = json.dumps([
        {"role": "system", "content": "hidden"}, {"role": "user", "content": "visible"},
    ])
    monkeypatch.setattr(api, "_session_store", SessionStore(redis))
    assert api.list_sessions()["sessions"][0]["message_count"] is None
    assert api.get_session("old")["message_count"] == 1


def test_metadata_failure_does_not_change_success_or_call_store(monkeypatch):
    redis = FakeRedis()
    monkeypatch.setattr(api, "_session_store", SessionStore(redis))
    def fail_meta(self):
        raise RuntimeError("metadata unavailable")
    monkeypatch.setattr(BusinessAgent, "runtime_meta", fail_meta)
    with TestClient(api.app) as client:
        response = client.post("/api/chat", headers={"X-API-Key": "receipt-key"},
                               json={"session_id": "meta", "message": "one call"})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    receipt = next(e for e in events if e["type"] == "session_persistence")
    assert receipt["status"] == "memory_only"
    assert receipt["reason"] == "save_not_dispatched"
    assert sum(e["type"] == "done" for e in events) == 1
    assert not any(e["type"] == "error" for e in events)
    assert api._sessions["meta"].calls == 1
    assert api._sessions["meta"].control.snapshot()["status"] == "success"
    assert not redis.writes
    assert not api._session_leases and not api._request_controls
    assert not api._get_session_run_lock("meta").locked()


@pytest.mark.parametrize("available", [True, False])
def test_health_reports_configuration_not_live_connectivity(monkeypatch, available):
    monkeypatch.setattr(api, "_session_store", SessionStore(FakeRedis() if available else None))
    with TestClient(api.app) as client:
        result = client.get("/api/health")
    assert result.status_code == 200
    assert result.json()["redis"] == ("configured" if available else "unavailable")