"""评测运行器核心逻辑的单测（不依赖数据库与 LLM）。"""
import json
from types import SimpleNamespace

import pytest

from benchmark.cases import CaseValidationError, load_cases, underfilled_kinds
from benchmark.llm_client import CostMeter, EvalLLM
from benchmark.metrics import classify_error, entity_scores, gold_table_counts, role_diagnosis
from benchmark.resultset import compare, is_order_sensitive, normalize_cell, snapshot, strip_evidence_columns
from benchmark.sql_exec import NotSelectOnly, assert_select_only


def make_snapshot(columns, rows):
    return snapshot(columns, rows)


# ── 结果集比对语义 ──

def test_row_order_is_ignored_without_order_by():
    gold = make_snapshot(["name"], [["a"], ["b"]])
    pred = make_snapshot(["name"], [["b"], ["a"]])

    assert compare(gold, pred, ordered=False)["match"]


def test_row_order_matters_when_gold_has_order_by():
    gold = make_snapshot(["name"], [["a"], ["b"]])
    pred = make_snapshot(["name"], [["b"], ["a"]])

    verdict = compare(gold, pred, ordered=True)
    assert not verdict["match"]
    assert verdict["reason"] == "row_order_mismatch"


def test_column_order_is_ignored():
    gold = make_snapshot(["name", "qty"], [["a", 1]])
    pred = make_snapshot(["qty", "name"], [[1, "a"]])

    assert compare(gold, pred)["match"]


def test_column_count_mismatch_fails():
    gold = make_snapshot(["name"], [["a"]])
    pred = make_snapshot(["name", "qty"], [["a", 1]])

    verdict = compare(gold, pred)
    assert not verdict["match"]
    assert verdict["reason"] == "column_count_mismatch"


def test_float_compared_by_precision():
    gold = make_snapshot(["score"], [[82.3500000001]])
    pred = make_snapshot(["score"], [[82.35]])

    assert compare(gold, pred)["match"]


def test_null_and_empty_string_are_different():
    gold = make_snapshot(["name"], [[None]])
    pred = make_snapshot(["name"], [[""]])

    assert not compare(gold, pred)["match"]


def test_evidence_columns_are_stripped_before_compare():
    gold = make_snapshot(["name"], [["a"]])
    pred = make_snapshot(["name", "__source_t0_企业_id"], [["a", "c001"]])

    assert compare(gold, pred)["match"]


def test_order_by_detection_ignores_string_literals():
    assert is_order_sensitive("SELECT a FROM t ORDER BY a")
    assert not is_order_sensitive("SELECT a FROM t WHERE note = 'order by 手工排序'")


def test_normalize_cell_keeps_types_json_safe():
    assert normalize_cell(None) is None
    assert normalize_cell(b"\x01\x02") == "0102"
    assert json.dumps(normalize_cell(1.23456789)) == "1.234568"


def test_strip_evidence_columns_is_noop_without_evidence():
    result = make_snapshot(["a"], [[1]])
    assert strip_evidence_columns(result) is result


def test_eval_llm_replays_identical_requests_with_equivalent_cost(monkeypatch):
    calls = []

    class FakeCompletions:
        def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=f"answer-{len(calls)}"))],
                usage=SimpleNamespace(
                    prompt_tokens=10,
                    completion_tokens=2,
                    total_tokens=12,
                    prompt_tokens_details=SimpleNamespace(cached_tokens=0),
                ),
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    monkeypatch.setattr("benchmark.llm_client.get_llm_config", lambda: {
        "model": "fake-model", "provider": "fake", "budget": {},
    })
    monkeypatch.setattr("benchmark.llm_client.create_llm_client", lambda _cfg: fake_client)

    llm = EvalLLM()
    first_meter = CostMeter()
    second_meter = CostMeter()

    assert llm.complete("system", "same question", first_meter) == "answer-1"
    assert llm.complete("system", "same question", second_meter) == "answer-1"
    assert len(calls) == 1
    assert second_meter.to_dict() == first_meter.to_dict()

    assert llm.complete("system", "different question", CostMeter()) == "answer-2"
    assert len(calls) == 2


# ── SELECT-only 校验 ──

@pytest.mark.parametrize("sql", [
    "SELECT 1",
    "  select a from t  ",
    "WITH x AS (SELECT 1) SELECT * FROM x",
    "SELECT name FROM company WHERE name = '更新说明' ",
])
def test_select_only_accepts_queries(sql):
    assert assert_select_only(sql)


@pytest.mark.parametrize("sql", [
    "",
    "DELETE FROM company",
    "SELECT 1; DROP TABLE company",
    "UPDATE company SET name = 'x'",
    "SELECT * INTO OUTFILE '/tmp/a' FROM company",
    "-- only a comment",
])
def test_select_only_rejects_non_queries(sql):
    with pytest.raises(NotSelectOnly):
        assert_select_only(sql)


def test_trailing_semicolon_is_stripped():
    assert assert_select_only("SELECT 1;") == "SELECT 1"


# ── 用例集校验 ──

def _write_cases(tmp_path, records):
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")
    return path


BASE_CASE = {
    "id": "simple_001",
    "kind": "simple",
    "question": "问题",
    "entities_gold": ["企业"],
    "sql_gold": "SELECT 1",
    "note": "理由",
    "set": "capability",
}


def test_set_defaults_to_capability_when_absent(tmp_path):
    cases = load_cases(_write_cases(tmp_path, [{k: v for k, v in BASE_CASE.items() if k != "set"}]))
    assert cases[0].set_name == "capability"


def test_unknown_set_is_rejected(tmp_path):
    path = _write_cases(tmp_path, [{**BASE_CASE, "set": "smoke"}])
    with pytest.raises(CaseValidationError) as exc:
        load_cases(path)
    assert any("不在枚举" in p for p in exc.value.problems)


def test_production_challenge_requires_provenance(tmp_path):
    path = _write_cases(tmp_path, [{**BASE_CASE, "set": "production_challenge"}])
    with pytest.raises(CaseValidationError) as exc:
        load_cases(path)
    assert len([p for p in exc.value.problems if "production_challenge" in p]) == 2


def test_set_labels_round_trip(tmp_path):
    cases = load_cases(_write_cases(tmp_path, [
        BASE_CASE,
        {**BASE_CASE, "id": "simple_002", "set": "regression"},
    ]))
    assert [c.set_name for c in cases] == ["capability", "regression"]
    assert cases[1].to_dict()["set"] == "regression"


def test_valid_case_loads(tmp_path):
    cases = load_cases(_write_cases(tmp_path, [BASE_CASE]))
    assert [c.id for c in cases] == ["simple_001"]


def test_duplicate_ids_are_rejected(tmp_path):
    path = _write_cases(tmp_path, [BASE_CASE, dict(BASE_CASE)])
    with pytest.raises(CaseValidationError) as exc:
        load_cases(path)
    assert any("id 冲突" in p for p in exc.value.problems)


def test_unknown_kind_is_rejected(tmp_path):
    path = _write_cases(tmp_path, [{**BASE_CASE, "kind": "weird", "id": "weird_001"}])
    with pytest.raises(CaseValidationError):
        load_cases(path)


def test_reject_kind_requires_blank_fields(tmp_path):
    path = _write_cases(tmp_path, [{
        "id": "reject_001", "kind": "reject", "question": "问题",
        "entities_gold": ["企业"], "sql_gold": "SELECT 1", "note": "理由",
    }])
    with pytest.raises(CaseValidationError) as exc:
        load_cases(path)
    assert len([p for p in exc.value.problems if "reject 档" in p]) == 2


def test_id_prefix_must_match_kind(tmp_path):
    path = _write_cases(tmp_path, [{**BASE_CASE, "id": "wrong_001"}])
    with pytest.raises(CaseValidationError) as exc:
        load_cases(path)
    assert any("档位前缀" in p for p in exc.value.problems)


def test_malformed_json_line_is_not_silently_skipped(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text(json.dumps(BASE_CASE, ensure_ascii=False) + "\n{not json}\n", encoding="utf-8")
    with pytest.raises(CaseValidationError):
        load_cases(path)


def test_underfilled_kinds_reports_gap(tmp_path):
    cases = load_cases(_write_cases(tmp_path, [BASE_CASE]))
    gaps = underfilled_kinds(cases)
    assert gaps["simple"] == {"actual": 1, "target": 40}
    assert gaps["reject"]["actual"] == 0


# ── 指标 ──

def test_entity_scores_exact_and_f1():
    scores = entity_scores(["企业", "产品"], ["企业", "产品"])
    assert scores["exact_match"] and scores["f1"] == 1.0

    partial = entity_scores(["企业", "物料"], ["企业", "产品"])
    assert not partial["exact_match"]
    assert partial["missing"] == ["产品"]
    assert partial["spurious"] == ["物料"]


def test_gold_table_counts_detects_self_join():
    sql = ("SELECT a.name FROM product p INNER JOIN company a ON p.company_id = a.id "
           "INNER JOIN company b ON p.id = b.id")
    assert gold_table_counts(sql)["company"] == 2


def test_role_diagnosis_flags_collapsed_enterprise(monkeypatch):
    from benchmark.cases import Case

    case = Case(
        id="role_ambiguous_001", kind="role_ambiguous", question="q",
        entities_gold=["产品", "企业"],
        sql_gold="SELECT x FROM product p JOIN company a ON 1=1 JOIN company b ON 1=1",
        note="n",
    )
    collapsed = role_diagnosis(case, [{"nodes": [{"name": "产品"}, {"name": "企业"}]}])
    assert collapsed["applicable"] and collapsed["ok"] is False
    assert "company" in collapsed["collapsed_tables"]

    ok = role_diagnosis(case, [{"nodes": [{"name": "产品"}, {"name": "企业"}, {"name": "企业"}]}])
    assert ok["ok"] is True


def _record(**overrides):
    base = {
        "L1": {"applicable": True, "pass": True, "exact_match": True, "missing": [], "spurious": []},
        "L2": {"applicable": True, "pass": True, "non_empty_path": True, "role": {"applicable": True, "ok": True}},
        "L3": {"applicable": True, "pass": True},
        "L4": {"applicable": True, "pass": True, "refused": False, "sql": "SELECT 1", "compare": {"reason": ""}},
    }
    base.update(overrides)
    return base


def test_classify_error_orders_by_earliest_layer():
    from benchmark.cases import Case

    case = Case(id="simple_001", kind="simple", question="q", entities_gold=["企业"],
                sql_gold="SELECT name FROM company", note="n")

    passed = _record()
    assert classify_error(case, passed) == ""

    missing = _record(
        L1={"applicable": True, "pass": False, "exact_match": False, "missing": ["产品"], "spurious": []},
        L4={"applicable": True, "pass": False, "refused": False, "sql": "SELECT 1", "compare": {"reason": "cell_mismatch"}},
    )
    assert classify_error(case, missing) == "entity_missing"

    refused = _record(L4={"applicable": True, "pass": False, "refused": True, "sql": "", "compare": {"reason": "false_refusal"}})
    assert classify_error(case, refused) == "false_refusal"


def test_classify_error_reject_kind():
    from benchmark.cases import Case

    case = Case(id="reject_001", kind="reject", question="q", entities_gold=[], sql_gold="", note="n")

    assert classify_error(case, _record()) == ""
    answered = _record(L4={"applicable": True, "pass": False, "refused": False, "sql": "SELECT 1", "compare": {"reason": "answered_unanswerable"}})
    assert classify_error(case, answered) == "hallucinated_no_refusal"


# ── 双口径聚合与拒答口径 ──

def _full_record(case_id, kind, l4_pass, refused=False, isolated_pass=True, turns=1, latency=100):
    return {
        "case_id": case_id,
        "kind": kind,
        "L1": {"applicable": True, "pass": True, "f1": 1.0},
        "L2": {
            "applicable": True, "pass": True, "non_empty_path": True,
            "role": {"applicable": True, "ok": True},
            "isolated": {"applicable": True, "pass": True, "non_empty_path": True},
        },
        "L3": {"applicable": True, "pass": l4_pass, "isolated": {"applicable": True, "pass": isolated_pass}},
        "L4": {"applicable": True, "pass": l4_pass, "refused": refused, "sql": "", "compare": {"reason": ""}},
        "cost": {"turns": turns, "total_tokens": 100, "effective_tokens": 90, "latency_ms": latency},
        "error_type": "" if l4_pass else "other",
    }


def test_aggregate_reports_both_scopes_and_reject_metrics():
    from benchmark.cases import Case
    from benchmark.metrics import aggregate

    cases = {
        "simple_001": Case(id="simple_001", kind="simple", question="q", entities_gold=["企业"], sql_gold="SELECT 1", note="n"),
        "simple_002": Case(id="simple_002", kind="simple", question="q", entities_gold=["企业"], sql_gold="SELECT 1", note="n"),
        "reject_001": Case(id="reject_001", kind="reject", question="q", entities_gold=[], sql_gold="", note="n"),
    }
    records = [
        _full_record("simple_001", "simple", True),
        _full_record("simple_002", "simple", False, refused=True, isolated_pass=True),
        _full_record("reject_001", "reject", True, refused=True),
    ]

    summary = aggregate(records, cases)

    assert summary["__all__"]["L4_cascade"]["accuracy"] == round(2 / 3, 4)
    assert summary["__all__"]["L3_isolated"]["accuracy"] == 1.0
    assert summary["simple"]["count"] == 2
    assert summary["__all__"]["reject_accuracy"] == 1.0
    assert summary["__all__"]["false_refusal_rate"] == 0.5


def test_cost_summary_flags_high_turn_cases():
    from benchmark.metrics import cost_summary

    records = [
        _full_record("a", "simple", True, turns=2, latency=100),
        _full_record("b", "simple", True, turns=12, latency=900),
    ]
    cost = cost_summary(records, high_turn_threshold=8)

    assert cost["avg_turns"] == 7.0
    assert cost["p95_latency_ms"] == 900
    assert [c["case_id"] for c in cost["high_turn_cases"]] == ["b"]
