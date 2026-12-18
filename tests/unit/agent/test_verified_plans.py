from types import SimpleNamespace
from unittest.mock import Mock
import json

from core.agent.plan_cache import PlanCacheMixin
from core.learning.verified_plans import find_plan, schema_digest


class Agent(PlanCacheMixin):
    def __init__(self):
        self.messages = [{"role": "system", "content": "system"},
                         {"role": "user", "content": "查询华为订单"}]
        self.memory = SimpleNamespace(has_summary=False, _summary="")
        self._record_tool_evidence = Mock()
        self._emit_deferred_skill_end = Mock()
        self._register_sql_result = lambda result: result


def test_verified_plan_skips_llm_and_runs_one_read_tool(monkeypatch):
    agent = Agent()
    tool = Mock(return_value={"success": True, "data": {"data": [{"id": 1}], "sql": "SELECT 1"}})
    monkeypatch.setattr("core.agent.plan_cache.execute_tool", tool)
    monkeypatch.setattr("core.learning.verified_plans.find_plan", lambda q: {
        "id": "plan-one", "sql": "SELECT 1"})
    trace, events = Mock(), []
    answer = agent._verified_plan_short_circuit("查询华为订单", events.append, trace)
    assert "1" in answer
    tool.assert_called_once()
    assert trace.record_cache_hit.call_args.kwargs["kind"] == "verified_plan"
    assert any(e["type"] == "answer_cached" for e in events)


def test_verified_plan_rejects_write_sql(monkeypatch):
    agent = Agent()
    tool = Mock()
    monkeypatch.setattr("core.agent.plan_cache.execute_tool", tool)
    monkeypatch.setattr("core.learning.verified_plans.find_plan", lambda q: {
        "id": "bad", "sql": "DELETE FROM company"})
    assert agent._verified_plan_short_circuit("查询华为订单", lambda e: None, Mock()) is None
    tool.assert_not_called()


def test_catalog_requires_opt_in_exact_question_and_schema(tmp_path, monkeypatch):
    path = tmp_path / "plans.jsonl"
    path.write_text(json.dumps({"id": "p", "question": "查询华为订单", "sql": "SELECT 1",
                                "schema_digest": schema_digest(), "verified": True}, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    monkeypatch.setenv("VERIFIED_PLANS_FILE", str(path))
    monkeypatch.setenv("VERIFIED_PLANS_ENABLED", "false")
    assert find_plan("查询华为订单") is None
    monkeypatch.setenv("VERIFIED_PLANS_ENABLED", "true")
    assert find_plan("查询华为订单")["id"] == "p"
    assert find_plan("查询中兴订单") is None
    path.write_text(json.dumps({"id": "p", "question": "查询华为订单", "sql": "SELECT 1",
                                "schema_digest": "stale", "verified": True}, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    assert find_plan("查询华为订单") is None
