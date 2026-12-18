from __future__ import annotations

import pytest

from skills.query_data.query_data import QueryDataSkill


@pytest.fixture
def calls(monkeypatch) -> dict:
    record: dict = {}

    def fake_compile(req_data):
        record["compile"] = req_data
        return {"code": 200, "sql": "SELECT t0.name FROM company AS t0"}

    def fake_execute(sql):
        record["execute"] = sql
        return {"code": 200, "data": [{"name": "超聚变"}]}

    monkeypatch.setattr(
        "skills.query_data.query_data.GenerateSqlSkill.run", staticmethod(fake_compile)
    )
    monkeypatch.setattr(
        "skills.query_data.query_data.ExecuteSqlSkill.run", staticmethod(fake_execute)
    )
    return record


def test_compiles_and_executes_in_one_call(calls: dict) -> None:
    result = QueryDataSkill.run({"path_id": "P1", "output": ["企业.name"]})

    assert calls["compile"]["path_id"] == "P1"
    assert calls["execute"] == "SELECT t0.name FROM company AS t0"
    assert result["data"] == [{"name": "超聚变"}]
    assert result["sql"] == "SELECT t0.name FROM company AS t0"


def test_cached_sql_skips_compilation(calls: dict) -> None:
    result = QueryDataSkill.run({"sql": "SELECT 1"})

    assert "compile" not in calls
    assert calls["execute"] == "SELECT 1"
    assert result["sql"] == "SELECT 1"


@pytest.mark.parametrize("sql", [
    "UPDATE company SET name='x'",
    "WITH changed AS (DELETE FROM company RETURNING *) SELECT * FROM changed",
    "SELECT 1; DELETE FROM company",
])
def test_direct_sql_fast_path_is_read_only(calls: dict, sql: str) -> None:
    with pytest.raises(ValueError):
        QueryDataSkill.run({"sql": sql})
    assert "execute" not in calls


@pytest.mark.parametrize(
    ("compiled", "expected"),
    [
        ({"code": 500, "error": "字段 企业.nmae 不存在"}, "企业.nmae 不存在"),
        ({"code": 200, "sql": ""}, "未返回语句"),
    ],
)
def test_compile_failure_surfaces_before_execution(
    monkeypatch, compiled: dict, expected: str
) -> None:
    monkeypatch.setattr(
        "skills.query_data.query_data.GenerateSqlSkill.run",
        staticmethod(lambda req_data: compiled),
    )
    monkeypatch.setattr(
        "skills.query_data.query_data.ExecuteSqlSkill.run",
        staticmethod(lambda sql: pytest.fail("must not execute after compile failure")),
    )

    with pytest.raises(ValueError, match=expected):
        QueryDataSkill.run({"path_id": "P1", "output": ["企业.nmae"]})
