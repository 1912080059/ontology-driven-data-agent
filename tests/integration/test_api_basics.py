from __future__ import annotations

import asyncio
import json
import os
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

os.environ["AGENT_API_KEY"] = "test-key"
os.environ["REDIS_ENABLED"] = "false"

import api


def parse_sse_frame(frame: str) -> dict | None:
    for line in frame.splitlines():
        if line.startswith("data: "):
            return json.loads(line.removeprefix("data: "))
    return None


class FakeSessionStore:
    available = False

    def __init__(self) -> None:
        self.saved: list[tuple] = []

    def save(self, *args) -> None:
        self.saved.append(args)

    def load(self, session_id: str):
        return None

    def refresh_ttl(self, session_id: str) -> bool:
        return False

    def list_all(self) -> list[dict]:
        return []

    def delete(self, session_id: str) -> bool:
        return False


class FakeAgent:
    def __init__(self) -> None:
        self.messages = [{"role": "system", "content": "system"}]
        self.memory = SimpleNamespace(_summary="")
        self.last_run_status = "ok"

    def run(
        self,
        message: str,
        event_callback,
        request_id: str,
        session_id: str,
        confirm_token: str,
    ) -> str:
        self.messages.extend(
            [
                {"role": "user", "content": message},
                {"role": "assistant", "content": "固定答案"},
            ]
        )
        event_callback({"type": "skill_start", "skill": "semantic_retrieval"})
        event_callback(
            {
                "type": "skill_end",
                "skill": "semantic_retrieval",
                "success": True,
            }
        )
        return "固定答案"

    def runtime_meta(self) -> dict:
        return {}

    def cache_stats(self) -> dict:
        return {"enabled": False, "size": 0, "sessions": 0, "hits": 0, "misses": 0}


@pytest.fixture(autouse=True)
def isolate_api_state(monkeypatch):
    store = FakeSessionStore()
    # The middleware reads this module-level value, not the live environment.
    # Keep local config reloads/import order from changing the test credential.
    monkeypatch.setattr(api, "AGENT_API_KEY", "test-key")
    monkeypatch.setattr(api, "_session_store", store)
    monkeypatch.setattr(api, "AgentLoop", FakeAgent)
    api._sessions.clear()
    api._session_meta.clear()
    api._session_run_locks.clear()
    yield store
    api._sessions.clear()
    api._session_meta.clear()
    api._session_run_locks.clear()


@pytest.fixture
def client() -> TestClient:
    with TestClient(api.app) as test_client:
        yield test_client


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong-test-key"}])
def test_api_key_guard_allows_health_and_rejects_protected_route(
    client: TestClient, headers: dict[str, str],
) -> None:
    health = client.get("/api/health")
    protected = client.get("/api/sessions", headers=headers)

    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert protected.status_code == 401
    assert protected.json() == {
        "error": "unauthorized",
        "detail": "请在请求头中提供有效的 X-API-Key",
    }


def test_ontology_routes_require_api_key(client: TestClient) -> None:
    from ontology_backend import app as ontology_app_module

    ontology_app_module.ONTOLOGY_API_KEY = "test-key"
    assert client.get("/ontology/objectTypes").status_code == 401
    assert client.get(
        "/ontology/objectTypes", headers={"X-API-Key": "test-key"},
    ).status_code == 200


def test_health_reports_in_memory_cache_totals(client: TestClient) -> None:
    agent = FakeAgent()
    agent.cache_stats = lambda: {
        "enabled": True,
        "size": 3,
        "sessions": 1,
        "hits": 3,
        "misses": 1,
    }
    api._sessions["session-1"] = agent

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "sessions": 1,
        "redis": "unavailable",
        "semantic_cache": {
            "enabled": True,
            "size": 3,
            "sessions": 1,
            "hits": 3,
            "misses": 1,
            "hit_rate": "75.0%",
        },
    }


def test_visible_session_messages_filters_internal_content() -> None:
    messages = [
        {"role": "system", "content": "hidden system"},
        {"role": "user", "content": "查询企业\n\n[历史经验参考]hidden lesson"},
        {"role": "user", "content": "[实时反思教训]hidden reflection"},
        {"role": "assistant", "content": "企业信息"},
        {"role": "tool", "content": "hidden tool result"},
        {"role": "assistant", "content": "   "},
        {"role": "user", "name": "conversation_memory", "content": "hidden summary"},
        {"role": "user", "name": "tool_evidence_memory", "content": "hidden evidence"},
    ]

    visible = api._visible_session_messages(messages)

    assert visible == [
        {
            "id": "session-1",
            "role": "user",
            "content": "查询企业",
            "steps": [],
            "status": "complete",
        },
        {
            "id": "session-3",
            "role": "assistant",
            "content": "企业信息",
            "steps": [],
            "status": "complete",
        },
    ]


def test_get_session_projects_memory_messages(client: TestClient) -> None:
    agent = FakeAgent()
    agent.messages.extend(
        [
            {"role": "user", "content": "查询企业"},
            {"role": "assistant", "content": "企业信息"},
        ]
    )
    api._sessions["session-1"] = agent
    api._session_meta["session-1"] = {
        "title": "企业查询",
        "created_at": "2026-08-19T10:00:00",
    }

    response = client.get(
        "/api/session/session-1", headers={"X-API-Key": "test-key"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "memory"
    assert body["persistence"] == "memory"
    assert body["title"] == "企业查询"
    assert body["message_count"] == 2
    assert [message["content"] for message in body["messages"]] == [
        "查询企业",
        "企业信息",
    ]


def test_chat_sse_emits_ordered_ids_and_single_done(
    client: TestClient, isolate_api_state: FakeSessionStore
) -> None:
    with client.stream(
        "POST",
        "/api/chat",
        headers={"X-API-Key": "test-key"},
        json={"message": "查询企业", "session_id": "session-fixed"},
    ) as response:
        assert response.status_code == 200
        events = [
            json.loads(line.removeprefix("data: "))
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]

    event_types = [event["type"] for event in events]
    assert event_types == ["session", "skill_start", "skill_end", "answer", "session_persistence", "done"]
    assert event_types.count("done") == 1
    assert {event["session_id"] for event in events} == {"session-fixed"}
    assert len({event["request_id"] for event in events}) == 1
    assert events[-3]["text"] == "固定答案"
    assert events[-2]["status"] == "unconfirmed"  # legacy None 不是保存成功。
    assert len(isolate_api_state.saved) == 1


def test_chat_reuses_agent_and_forwards_confirmation_token(
    client: TestClient, monkeypatch
) -> None:
    class ConfirmingAgent(FakeAgent):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[tuple[str, str]] = []

        def run(
            self,
            message: str,
            event_callback,
            request_id: str,
            session_id: str,
            confirm_token: str,
        ) -> str:
            self.calls.append((message, confirm_token))
            if not confirm_token:
                self.last_run_status = "pending_confirmation"
                event_callback({
                    "type": "pending_confirmation",
                    "confirm_token": "confirm-fixed",
                    "plan": "修改企业",
                    "tool": "func_execute",
                })
                return "等待确认"
            self.last_run_status = "ok"
            return "写入完成"

    monkeypatch.setattr(api, "AgentLoop", ConfirmingAgent)

    first = client.post(
        "/api/chat",
        headers={"X-API-Key": "test-key"},
        json={"message": "修改企业", "session_id": "confirm-session"},
    )
    second = client.post(
        "/api/chat",
        headers={"X-API-Key": "test-key"},
        json={
            "message": "确认执行",
            "session_id": "confirm-session",
            "confirm_token": "confirm-fixed",
        },
    )

    assert first.status_code == 200
    assert second.status_code == 200
    first_events = [
        parse_sse_frame(frame)
        for frame in first.text.split("\n\n")
        if frame.strip()
    ]
    second_events = [
        parse_sse_frame(frame)
        for frame in second.text.split("\n\n")
        if frame.strip()
    ]
    assert [event["type"] for event in first_events if event] == [
        "session",
        "pending_confirmation",
        "answer",
        "session_persistence",
        "done",
    ]
    assert [event["type"] for event in second_events if event] == [
        "session",
        "answer",
        "session_persistence",
        "done",
    ]
    agent = api._sessions["confirm-session"]
    assert isinstance(agent, ConfirmingAgent)
    assert agent.calls == [
        ("修改企业", ""),
        ("确认执行", "confirm-fixed"),
    ]


@pytest.mark.asyncio
async def test_same_session_requests_are_queued_without_overlapping_execution(
    isolate_api_state: FakeSessionStore,
) -> None:
    first_started = threading.Event()
    release_first = threading.Event()
    queued_seen = asyncio.Event()

    class BlockingAgent(FakeAgent):
        def run(self, message: str, event_callback, **kwargs) -> str:
            first_started.set()
            assert release_first.wait(timeout=2), "first request was not released"
            return "第一请求完成"

    class FastAgent(FakeAgent):
        def run(self, message: str, event_callback, **kwargs) -> str:
            return "第二请求完成"

    async def collect(agent: FakeAgent, request_id: str) -> list[dict]:
        events: list[dict] = []
        async for frame in api._event_generator(
            agent,
            "查询企业",
            "shared-session",
            request_id,
        ):
            event = parse_sse_frame(frame)
            if event:
                events.append(event)
                if event["type"] == "queued":
                    queued_seen.set()
        return events

    first_task = asyncio.create_task(collect(BlockingAgent(), "request-1"))
    assert await asyncio.to_thread(first_started.wait, 1), "first request did not start"
    second_task = asyncio.create_task(collect(FastAgent(), "request-2"))

    await asyncio.wait_for(queued_seen.wait(), timeout=1)
    release_first.set()
    first_events, second_events = await asyncio.gather(first_task, second_task)

    assert "queued" not in [event["type"] for event in first_events]
    assert [event["type"] for event in second_events] == [
        "session",
        "queued",
        "answer",
        "session_persistence",
        "done",
    ]
    assert second_events[-3]["text"] == "第二请求完成"
    assert len(isolate_api_state.saved) == 2
