"""Cross HTTP, real Agent confirmation, metadata merge and real SessionStore.

Only the external model, tool and Redis I/O are scripted.
"""
import json
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

import api
from core.agent.loop import AgentLoop
from core.storage.session_store import SessionStore
from test_execution_lifecycle import lifecycle, completion
from tests.integration.test_persistence_receipts import FakeRedis


@pytest.mark.parametrize("decision", ["confirm", "reject", "expired"])
def test_consumed_confirmation_cannot_resurrect_through_api_merge(lifecycle, monkeypatch, decision):
    world = lifecycle()
    redis = FakeRedis()
    store = SessionStore(redis)
    pending = {
        "token": "offline-confirmation", "expires_at": 1 if decision == "expired" else 9999999999,
        "func_name": "func_execute", "params": {"action_id": "__auto__", "FuncParams": {"__action_type__": "update", "id": "ORDER-7"}},
        "question": "修改订单7", "plan": "修改订单7",
    }
    store.save("restore", [{"role": "system", "content": "fixture"}], "", {"pending_action": deepcopy(pending)})
    monkeypatch.setattr(api, "_session_store", store)
    monkeypatch.setattr(api, "AgentLoop", AgentLoop)
    monkeypatch.setattr(api, "AGENT_API_KEY", "offline-key")
    for name in ("_sessions", "_session_meta", "_session_run_locks", "_session_init_locks", "_session_leases", "_request_controls"):
        monkeypatch.setattr(api, name, {})
    world.complete.side_effect = lambda **kwargs: completion("已处理，不执行其他操作")
    world.execute.side_effect = lambda *args, **kwargs: {"success": True, "data": {"updated": 1}}
    with TestClient(api.app) as client:
        response = client.post("/api/chat", headers={"X-API-Key": "offline-key"}, json={
            "session_id": "restore", "message": "不要执行" if decision == "reject" else "确认执行",
            "confirm_token": pending["token"],
        })
        assert response.status_code == 200
        assert api._sessions["restore"].pending_action is None
        stored = json.loads(redis.data["session:meta:restore"])
        assert stored["pending_action"] is None
        assert world.execute.call_count == (1 if decision == "confirm" else 0)
        # Recreate only process state; preserve Redis and the stale client token.
        api._sessions.clear()
        api._session_meta.clear()
        again = client.post("/api/chat", headers={"X-API-Key": "offline-key"}, json={
            "session_id": "restore", "message": "确认执行", "confirm_token": pending["token"],
        })
        assert again.status_code == 200
        assert world.execute.call_count == (1 if decision == "confirm" else 0)
        events = [json.loads(line[6:]) for line in again.text.splitlines() if line.startswith("data: ")]
        assert sum(e["type"] == "done" for e in events) == 1
        assert not api._session_leases and not api._request_controls
