from __future__ import annotations

from copy import deepcopy
import re

import pytest

from core.storage import plan_cache as plan_cache_module
from core.storage.plan_cache import PlanCache, PlanEntry, build_plan_entry


def make_entry() -> PlanEntry:
    entry = build_plan_entry(
        question="查询华为企业信息",
        embedding=[1.0, 0.0],
        valid_paths=["企业-供应商"],
        sql="SELECT * FROM enterprise WHERE name = '华为'",
        slot_values=["华为"],
        schema_signature="schema-v1",
        entities=["企业"],
    )
    assert entry is not None
    return entry


def make_cache(**kwargs) -> PlanCache:
    return PlanCache(
        enabled=True,
        threshold=kwargs.pop("threshold", 0.7),
        min_confidence=kwargs.pop("min_confidence", 0.7),
        ttl_seconds=kwargs.pop("ttl_seconds", 60),
        max_size=kwargs.pop("max_size", 3),
        **kwargs,
    )


def test_all_gates_pass_and_bind_new_slot_value() -> None:
    cache = make_cache()
    cache.set("s1", make_entry())

    result = cache.get("s1", [0.9, 0.1], "schema-v1", "查询中兴企业信息")

    assert result is not None
    assert result.sql == "SELECT * FROM enterprise WHERE name = '中兴'"
    assert result.slot_values == ["中兴"]
    assert result.valid_paths == ["企业-供应商"]
    assert cache.stats()["hits"] == 1


def test_template_and_schema_mismatch_do_not_short_circuit() -> None:
    cache = make_cache()
    cache.set("s1", make_entry())

    assert cache.get("s1", [1.0, 0.0], "schema-v1", "列出中兴企业信息") is None
    assert cache.get("s1", [1.0, 0.0], "schema-v2", "查询中兴企业信息") is None


def test_intent_gate_blocks_matching_write_question() -> None:
    entry = PlanEntry(
        question="查询企业",
        embedding=[1.0],
        valid_paths=[],
        sql_template="SELECT '{{S0}}'",
        slots=["查询"],
        intent="READ",
        schema_signature="schema-v1",
        question_pattern="(?P<S0>.+?)企业",
    )
    cache = make_cache()
    cache.set("s1", entry)

    assert cache.get("s1", [1.0], "schema-v1", "删除企业") is None
    assert cache.stats()["intent_blocked"] == 1


def test_similarity_and_confidence_gates_are_independent() -> None:
    threshold_cache = make_cache(threshold=0.8, min_confidence=0.5)
    threshold_cache.set("s1", make_entry())
    assert (
        threshold_cache.get("s1", [0.6, 0.8], "schema-v1", "查询中兴企业信息")
        is None
    )

    confidence_cache = make_cache(threshold=0.5, min_confidence=0.8)
    confidence_cache.set("s1", make_entry())
    assert (
        confidence_cache.get("s1", [0.6, 0.8], "schema-v1", "查询中兴企业信息")
        is None
    )
    assert confidence_cache.stats()["low_confidence"] == 1


def test_unsafe_or_unbindable_slots_are_rejected() -> None:
    entry = make_entry()
    assert entry.match_slots("查询中兴'; DROP TABLE x企业信息") is None

    entry.sql_template = "SELECT {{S1}}"
    assert entry.bind_sql(["中兴"]) is None


def test_expired_entries_are_pruned(monkeypatch) -> None:
    now = 1000.0
    monkeypatch.setattr(plan_cache_module.time, "time", lambda: now)
    cache = make_cache(ttl_seconds=10)
    entry = make_entry()
    entry.created_at = now
    cache.set("s1", entry)

    now = 1011.0

    assert cache.get("s1", [1.0, 0.0], "schema-v1", "查询中兴企业信息") is None
    assert cache.stats()["size"] == 0


def test_capacity_and_entity_invalidation() -> None:
    cache = make_cache(max_size=2)
    first = make_entry()
    second = make_entry()
    second.question = "查询腾讯企业信息"
    third = make_entry()
    third.question = "查询阿里企业信息"

    cache.set("s1", first)
    cache.set("s1", second)
    cache.set("s1", third)

    assert cache.stats()["size"] == 2
    assert cache.invalidate_entity("s1", "企业") == 2
    assert cache.stats()["size"] == 0


def purchase_entry():
    return build_plan_entry(
        question="华为向中兴采购", embedding=[1.0, 0.0], valid_paths=[],
        sql="SELECT * FROM orders WHERE supplier='中兴' AND buyer='华为'",
        slot_values=["中兴", "华为"], schema_signature="schema-v1",
    )


@pytest.mark.parametrize("question,supplier,buyer", [
    ("华为向中兴采购", "中兴", "华为"),
    ("中兴向华为采购", "华为", "中兴"),
    ("腾讯向阿里采购", "阿里", "腾讯"),
])
def test_sql_order_is_independent_of_question_order(question, supplier, buyer):
    entry = purchase_entry()
    assert entry is not None
    cache = make_cache()
    cache.set("s1", PlanEntry.from_json(entry.to_json()))
    plan = cache.get("s1", [1.0, 0.0], "schema-v1", question)
    assert plan is not None
    assert plan.sql == f"SELECT * FROM orders WHERE supplier='{supplier}' AND buyer='{buyer}'"
    assert re.compile(entry.question_pattern).groupindex == {"S1": 1, "S0": 2}


def test_replaces_literal_boundaries_not_columns_or_identifier_substrings():
    sql = "SELECT name, name_suffix, `name` FROM names WHERE name='name' OR alias='name'"
    entry = build_plan_entry("查询name信息", [], [], sql, ["name"], "v1")
    assert entry is not None
    assert entry.bind_sql(["other"]) == (
        "SELECT name, name_suffix, `name` FROM names WHERE name='other' OR alias='other'"
    )


@pytest.mark.parametrize("sql", [
    "SELECT name FROM t WHERE name=name",
    'SELECT name FROM t WHERE name="name"',
    'SELECT name FROM t WHERE name=\'name\' OR alias="name"',
    "SELECT; 'name'",
    "SELECT * FROM t WHERE name='name' 'suffix'",
    "SELECT * FROM t WHERE name LIKE '%name%'",
    "SELECT * FROM t WHERE name='name' OR alias='surname'",
    "SELECT * FROM t WHERE name=E'name'",
    "SELECT * FROM t WHERE name=N'name'",
    "SELECT * FROM t WHERE name=$$name$$",
    "SELECT * FROM t WHERE name='name' -- name",
    "SELECT * FROM t WHERE name='name' /* comment */",
    "SELECT * FROM t WHERE name='name'; DELETE FROM t",
    "SELECT * FROM t WHERE name='name' AND x='unclosed",
    "SELECT * FROM t WHERE name='name' AND x='back\\slash'",
    "UPDATE t SET name='name'",
    "SELECT * INTO target FROM t WHERE name='name'",
])
def test_unproven_sql_is_not_cached(sql):
    assert build_plan_entry("查询name信息", [], [], sql, ["name"], "v1") is None


@pytest.mark.parametrize("slots,question", [
    (["华", "华为"], "华向华为采购"),
    (["华", "华为"], "查询华为"),
    (["华为", "华为"], "华为向中兴采购"),
    (["华为"], "华为向华为采购"),
    ([], "查询信息"),
])
def test_ambiguous_or_missing_slot_mapping_is_rejected(slots, question):
    assert build_plan_entry(question, [], [], "SELECT '华', '华为'", slots, "v1") is None


@pytest.mark.parametrize("value", [
    "x' OR '1'='1", 'x"', "x`", "x;SELECT", "x--", "x/*y*/", "x\\y",
    "{{S0}}", "x\x00y", "x\ny", "", " " , "x" * 129,
])
def test_all_binding_entry_points_reject_unsafe_values(value):
    entry = make_entry()
    assert entry.bind_sql([value]) is None
    assert entry.match_slots(f"查询{value}企业信息") is None
    assert build_plan_entry(f"查询{value}企业信息", [], [],
                            f"SELECT '{value}'", [value], "v1") is None


@pytest.mark.parametrize("template", [
    "SELECT {{S0}}", "SELECT '{{S0}}suffix'", "SELECT '{{S0}}', {{S0}}",
    "SELECT '{{S0}}', '{{S1}}'", "SELECT \"{{S0}}\"", "SELECT '{{S0}}' -- comment",
])
def test_bind_revalidates_template_boundaries(template):
    entry = make_entry()
    entry.sql_template = template
    assert entry.bind_sql(["中兴"]) is None


@pytest.mark.parametrize("pattern", [
    "(.+?)向(.+?)采购", "(?P<S0>.+?)向(?P<S1>.+?)采购", "[",
])
def test_legacy_or_corrupt_mapping_never_hits(pattern):
    entry = purchase_entry()
    assert entry is not None
    entry.question_pattern = pattern
    cache = make_cache()
    cache.set("s1", PlanEntry.from_json(entry.to_json()))
    assert cache.get("s1", [1.0, 0.0], "schema-v1", "华为向中兴采购") is None


def test_original_question_roundtrip_is_checked(monkeypatch):
    monkeypatch.setattr(PlanEntry, "bind_sql", lambda self, values: "SELECT 'wrong'")
    assert purchase_entry() is None


def test_paths_are_detached_on_build_set_and_get():
    paths = [{"nodes": [{"name": "企业"}]}]
    expected = deepcopy(paths)
    entry = build_plan_entry("查询华为", [], paths, "SELECT '华为'", ["华为"], "v1")
    assert entry is not None
    paths[0]["nodes"][0]["name"] = "caller mutation"
    assert entry.valid_paths == expected
    cache = make_cache()
    cache.set("s1", entry)
    entry.valid_paths.clear()
    result = cache.get("s1", [], "v1", "查询中兴")
    assert result is not None and result.valid_paths == expected
    result.valid_paths.clear()
    again = cache.get("s1", [], "v1", "查询中兴")
    assert again is not None and again.valid_paths == expected


def test_plan_cache_remains_opt_in():
    for cache in (PlanCache(), PlanCache.from_config(None), PlanCache.from_config({"enabled": "false"})):
        cache.set("s1", make_entry())
        assert cache.get("s1", [1.0, 0.0], "schema-v1", "查询华为企业信息") is None
        assert cache.stats()["size"] == 0


def test_regex_metacharacters_are_literal_and_roundtrip_is_exact():
    entry = build_plan_entry("查询A.(B)+[1]企业", [], [], "SELECT 'A.(B)+[1]';", ["A.(B)+[1]"], "v1")
    assert entry is not None
    assert entry.bind_sql(entry.match_slots(entry.question)) == "SELECT 'A.(B)+[1]';"
    assert entry.bind_sql(entry.match_slots("查询C.(D)+[2]企业")) == "SELECT 'C.(D)+[2]';"


def test_escaped_constant_literal_remains_unchanged():
    entry = build_plan_entry("查询Acme", [], [], "SELECT 'Acme', 'O''Reilly'", ["Acme"], "v1")
    assert entry is not None
    assert entry.bind_sql(["Other"]) == "SELECT 'Other', 'O''Reilly'"