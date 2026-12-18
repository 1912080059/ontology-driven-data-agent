from benchmark.build_verified_plans import build
from benchmark.cases import Case


def test_plan_builder_rechecks_agent_sql_against_gold(tmp_path, monkeypatch):
    case = Case(id="simple_001", kind="simple", question="查询X企业", entities_gold=["企业"],
                sql_gold="SELECT name FROM company WHERE name='X'", note="test")
    gold = {"columns": ["name"], "rows": [["X"]], "row_count": 1}
    monkeypatch.setattr("benchmark.build_verified_plans.load_gold", lambda case_id: gold)
    monkeypatch.setattr("benchmark.build_verified_plans._agent_verdict", lambda sql, gold: {"pass": True})
    out = tmp_path / "plans.jsonl"
    plans = build([case], out, {case.id: case.sql_gold})
    assert plans[0]["source"] == "evaluated_agent_trace"
    assert plans[0]["verified"] is True
    monkeypatch.setattr("benchmark.build_verified_plans._agent_verdict", lambda sql, gold: {"pass": False})
    try:
        build([case], out, {case.id: case.sql_gold})
    except ValueError as exc:
        assert "gold drift" in str(exc)
    else:
        assert False, "mismatched Agent SQL must not enter the catalog"
