import json

from core.learning.monitor import record_request, summarize
from benchmark.experience_eval import _agent_verdict, _isolate
from core.agent import tool_calls
from core.learning.experience import get_experience_config


def test_monitor_records_only_operational_fields(tmp_path, monkeypatch):
    path = tmp_path / "monitor.jsonl"
    monkeypatch.setenv("EXPERIENCE_MONITOR_FILE", str(path))
    monkeypatch.setenv("EXPERIENCE_MONITOR_ENABLED", "true")
    record_request({"session_id": "s", "request_id": "private", "message_preview": "private question",
                    "status": "success", "experience_ids": ["exp_1"], "tool_calls": 2,
                    "total_tokens": 30})
    event = json.loads(path.read_text(encoding="utf-8"))
    assert event["correctness"] == "unknown"
    assert "request_id" not in event and "message_preview" not in event
    assert summarize(path)["groups"]["injected"]["requests"] == 1


def test_eval_isolation_blocks_writes_and_restores_environment(monkeypatch):
    monkeypatch.delenv("EXPERIENCE_ENABLED", raising=False)
    monkeypatch.delenv("EXPERIENCE_CANDIDATE_TRIAL_ENABLED", raising=False)
    assert get_experience_config()["candidate_trial_enabled"] is False
    with _isolate(True):
        assert tool_calls.execute_tool("add_action", {})["error_code"] == "EVAL_READ_ONLY"
        assert __import__("os").environ["EXPERIENCE_ENABLED"] == "true"
        assert get_experience_config()["candidate_trial_enabled"] is True
    assert "EXPERIENCE_ENABLED" not in __import__("os").environ
    with _isolate(False):
        assert __import__("os").environ["EXPERIENCE_ENABLED"] == "true"
        assert get_experience_config()["candidate_trial_enabled"] is False


def test_agent_verdict_accepts_exact_gold_projection(monkeypatch):
    monkeypatch.setattr("benchmark.experience_eval._execute", lambda sql: {
        "ok": True, "result": {"columns": ["id", "name", "other"],
                               "rows": [[1, "A", "x"], [2, "B", "y"]]}})
    gold = {"columns": ["name"], "rows": [["A"], ["B"]], "order_sensitive": False}
    assert _agent_verdict("SELECT", gold)["pass"] is True
    gold["rows"] = [["A"], ["C"]]
    assert _agent_verdict("SELECT", gold)["pass"] is False
