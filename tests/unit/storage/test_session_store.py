from __future__ import annotations

import json

import pytest

from core.storage.session_store import SessionStore


class FakePipeline:
    def __init__(self, redis) -> None:
        self.redis = redis
        self.commands: list[tuple] = []

    def set(self, key, value, ex=None):
        self.commands.append(("set", key, value, ex))
        return self

    def get(self, key):
        self.commands.append(("get", key))
        return self

    def expire(self, key, ttl):
        self.commands.append(("expire", key, ttl))
        return self

    def execute(self):
        if self.redis.fail_pipeline:
            raise ConnectionError("redis unavailable")
        results = []
        for command in self.commands:
            if command[0] == "set":
                _, key, value, ttl = command
                self.redis.data[key] = value
                self.redis.ttls[key] = ttl
                results.append(True)
            elif command[0] == "get":
                results.append(self.redis.data.get(command[1]))
            elif command[0] == "expire":
                _, key, ttl = command
                self.redis.ttls[key] = ttl
                results.append(True)
        return results


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.fail_pipeline = False
        self.fail_direct = False
        self.deleted: list[str] = []

    def pipeline(self):
        return FakePipeline(self)

    def delete(self, *keys):
        if self.fail_direct:
            raise ConnectionError("redis unavailable")
        self.deleted.extend(keys)
        for key in keys:
            self.data.pop(key, None)

    def scan(self, cursor, match, count):
        if self.fail_direct:
            raise ConnectionError("redis unavailable")
        keys = [key for key in self.data if key.startswith("session:meta:")]
        return 0, keys

    def get(self, key):
        if self.fail_direct:
            raise ConnectionError("redis unavailable")
        return self.data.get(key)


def test_save_load_list_refresh_and_delete_round_trip() -> None:
    redis = FakeRedis()
    store = SessionStore(redis, ttl=120)
    messages = [{"role": "user", "content": "查询企业"}]
    meta = {"title": "企业查询", "message_count": 1, "message_count_version": 1}

    store.save("session-1", messages, "摘要", meta)

    assert store.available is True
    assert store.load("session-1") == {
        "messages": messages,
        "summary": "摘要",
        "meta": meta,
    }
    assert store.list_all() == [{"session_id": "session-1", **meta}]
    assert set(redis.ttls.values()) == {120}

    store.refresh_ttl("session-1")
    assert set(redis.ttls.values()) == {120}

    store.delete("session-1")
    assert redis.deleted == [
        "session:messages:session-1",
        "session:summary:session-1",
        "session:meta:session-1",
    ]


def test_missing_and_partial_session_have_stable_defaults() -> None:
    redis = FakeRedis()
    store = SessionStore(redis)
    assert store.load("missing") is None

    redis.data["session:messages:partial"] = json.dumps([])
    assert store.load("partial") == {"messages": [], "summary": "", "meta": {}}


def test_no_redis_degrades_to_no_op_defaults() -> None:
    store = SessionStore(None)

    store.save("session-1", [], "", {})
    store.refresh_ttl("session-1")
    store.delete("session-1")

    assert store.available is False
    assert store.load("session-1") is None
    assert store.list_all() == []


def test_redis_failures_are_contained() -> None:
    redis = FakeRedis()
    store = SessionStore(redis)
    redis.fail_pipeline = True

    store.save("session-1", [], "", {})
    store.refresh_ttl("session-1")
    assert store.load("session-1") is None

    redis.fail_direct = True
    store.delete("session-1")
    assert store.list_all() == []


@pytest.mark.parametrize("mode,expected", [
    ("saved", "saved"), ("disabled", "memory_only"),
    ("execute_error", "unconfirmed"), ("serialization_error", "memory_only"),
])
def test_save_returns_explicit_receipt(mode, expected):
    redis = FakeRedis()
    redis.fail_pipeline = mode == "execute_error"
    store = SessionStore(None if mode == "disabled" else redis)
    meta = {"bad": object()} if mode == "serialization_error" else {}
    receipt = store.save("receipt", [], "", meta)
    assert receipt is not None
    assert receipt["status"] == expected


@pytest.mark.parametrize("results", [None, [], [True], [True, True, False],
                                     [True, True, RuntimeError("rejected")], [1, 1, 1]])
def test_save_does_not_claim_acceptance_without_all_redis_acknowledgements(monkeypatch, results):
    redis = FakeRedis()
    pipe = redis.pipeline()
    monkeypatch.setattr(pipe, "execute", lambda: results)
    monkeypatch.setattr(redis, "pipeline", lambda: pipe)
    assert SessionStore(redis).save("receipt", [], "", {}) == {
        "status": "unconfirmed", "reason": "invalid_redis_receipt",
    }


def test_failure_before_execute_is_memory_only(monkeypatch):
    redis = FakeRedis()
    def fail():
        raise ConnectionError("cannot create pipeline")
    monkeypatch.setattr(redis, "pipeline", fail)
    assert SessionStore(redis).save("receipt", [], "", {}) == {
        "status": "memory_only", "reason": "save_not_dispatched",
    }
    assert not redis.data


def test_save_projects_count_without_mutating_metadata():
    redis = FakeRedis()
    store = SessionStore(redis)
    meta = {"title": "count", "message_count": 123}
    messages = [
        {"role": "system", "content": "hidden"},
        {"role": "user", "content": "\n\n[历史经验参考]hidden"},
        {"role": "user", "content": "visible\n\n[历史经验参考]hidden"},
        {"role": "user", "name": "conversation_memory", "content": "hidden"},
        {"role": "tool", "content": "hidden"},
        {"role": "assistant", "content": "visible"},
    ]
    assert store.save("count", messages, "", meta)["status"] == "saved"
    assert meta == {"title": "count", "message_count": 123}
    assert store.list_all() == [{
        "session_id": "count", "title": "count", "message_count": 2, "message_count_version": 1,
    }]


def test_legacy_list_never_loads_message_bodies_for_count(monkeypatch):
    redis = FakeRedis()
    for index in range(250):
        redis.data[f"session:meta:{index}"] = json.dumps({"message_count": 99})
    calls = []
    get = redis.get
    def metadata_only(key):
        assert key.startswith("session:meta:")
        calls.append(key)
        return get(key)
    monkeypatch.setattr(redis, "get", metadata_only)
    rows = SessionStore(redis).list_all()
    assert len(rows) == len(calls) == 250
    assert all(row["message_count"] is None for row in rows)