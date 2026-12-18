# -*- coding: utf-8 -*-
"""`run_eval` 的 trial 循环与报告产出的集成测试。

全部外部依赖（LLM、SQL 执行、gold、指纹）都被替身替换，测试不触网、不连库。
被验证的不是"指标好看"，而是三件事：
1. 每个 trial 新建独立客户端 → 跨 trial 不回放，凑不出虚假的多 trial 分母；
2. 主指标表固定取第 1 个 trial → 与历史单次报告同口径可比；
3. pass^k 确实表达"次次都过"，把一次侥幸通过暴露出来。
"""
from __future__ import annotations

import json
import sys

import pytest

from benchmark import run_eval

GOLD = {"columns": ["name"], "rows": [["甲"]], "row_count": 1, "order_sensitive": False}

CASES = [
    {"id": "simple_001", "kind": "simple", "question": "问题一",
     "entities_gold": ["企业"], "sql_gold": "SELECT name FROM company", "note": "标注理由"},
    {"id": "simple_002", "kind": "simple", "question": "问题二",
     "entities_gold": ["企业"], "sql_gold": "SELECT name FROM company", "note": "标注理由"},
    {"id": "reject_001", "kind": "reject", "question": "本体覆盖不了的问题",
     "entities_gold": [], "sql_gold": "", "note": "本体无法覆盖"},
]


class FakeLLM:
    """只记录「被新建了几次」：trial 隔离的关键证据就是客户端实例数。"""

    created = 0

    def __init__(self, *args, **kwargs) -> None:
        FakeLLM.created += 1
        self.index = FakeLLM.created

    def describe(self):
        return {"model": "fake-model", "provider": "fake", "temperature": 0.0, "max_tokens": 16}


class FakePipeline:
    name = "system"
    supports_layers = True

    def __init__(self, llm) -> None:
        self.llm = llm

    def extract_entities(self, question, meter):
        return {"entities": ["企业"], "refused": False}

    def retrieve_path(self, entities, meter):
        return {"valid_paths": [{"path": "企业", "nodes": [{"name": "企业"}], "edges": ["有"]}]}

    def compile_sql(self, question, valid_paths, meter):
        # 只有第 1 个 trial 给出正确答案，用来验证 pass@1 与 pass^k 的差异
        return {"sql": "SELECT name FROM company" if self.llm.index == 1 else "SELECT name AS other FROM company"}

    def end_to_end(self, question, meter):
        return {"refused": True, "sql": ""}


def _run_query(sql):
    if "other" in sql:
        return {"columns": ["name"], "rows": [["乙"]]}
    return {"columns": ["name"], "rows": [["甲"]]}


@pytest.fixture
def wired(tmp_path, monkeypatch):
    FakeLLM.created = 0
    cases_path = tmp_path / "cases.jsonl"
    cases_path.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in CASES), encoding="utf-8"
    )
    monkeypatch.setattr(run_eval, "load_gold", lambda case_id: GOLD)
    monkeypatch.setattr(run_eval, "load_excluded", lambda: {})
    monkeypatch.setattr(run_eval, "run_query", _run_query)
    monkeypatch.setattr(run_eval, "EvalLLM", FakeLLM)
    monkeypatch.setattr(run_eval, "build_pipeline", lambda name, llm, use_agent=False: FakePipeline(llm))
    monkeypatch.setattr(run_eval, "compute_fingerprint", lambda: {"checksum": "deadbeef"})
    monkeypatch.setattr(run_eval, "load_fingerprint", lambda: {"checksum": "deadbeef"})
    monkeypatch.setattr(run_eval, "compare_fingerprint", lambda actual, recorded: {
        "drift": False, "match": True, "actual_checksum": "deadbeef", "changed_tables": [],
    })

    def run(trials, out):
        monkeypatch.setattr(sys, "argv", [
            "run_eval", "--cases", str(cases_path), "--pipeline", "system",
            "--trials", str(trials), "--out", str(out), "--bootstrap-resamples", "200",
        ])
        return run_eval.main()

    return run, tmp_path


def test_each_trial_gets_its_own_client(wired):
    run, tmp_path = wired
    out = tmp_path / "report"
    assert run(3, out) == 0
    assert FakeLLM.created == 3


def test_primary_metrics_come_from_the_first_trial(wired):
    run, tmp_path = wired
    out = tmp_path / "report"
    assert run(3, out) == 0
    payload = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert payload["track"] == "nl2sql_outcome"
    # 第 1 个 trial 全对，所以主表是满分；这正是「单次报告」的口径
    assert payload["metrics"]["system"]["__all__"]["L4_cascade"]["accuracy"] == 1.0
    assert payload["context"]["reliability"]["primary_trial"] == 1


def test_pass_pow_k_exposes_that_only_the_first_trial_passed(wired):
    run, tmp_path = wired
    out = tmp_path / "report"
    assert run(3, out) == 0
    payload = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    reliability = payload["metrics"]["system"]["reliability"]
    overall = reliability["groups"]["overall"]
    assert reliability["trials_observed"] == 3
    assert reliability["k"] == 3
    assert reliability["k_clamped"] is False
    assert overall["pass@1"] == 1.0
    assert overall["pass@3"] == 1.0
    # 两条 simple 只过了一次，pass^3 必须把它们算作不稳定
    assert overall["pass^3"] == pytest.approx(1 / 3, abs=1e-4)
    assert overall["pass^3_ci"]["low"] is not None


def test_report_renders_both_new_sections(wired):
    run, tmp_path = wired
    out = tmp_path / "report"
    assert run(3, out) == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "## 独立采样可靠性" in text
    assert "## 按数据集生命周期集合分组" in text
    assert "独立 trial 次数 | 3" in text
    # 当前 150 条用例全部落在 capability，报告必须点名缺失集合而不是当 0 通过率
    assert "未覆盖" in text


def test_single_trial_run_has_no_reliability_section(wired):
    run, tmp_path = wired
    out = tmp_path / "report"
    assert run(1, out) == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "## 独立采样可靠性" not in text
    assert FakeLLM.created == 1


def test_predictions_only_carry_the_primary_trial(wired):
    run, tmp_path = wired
    out = tmp_path / "report"
    assert run(2, out) == 0
    trials = [json.loads(line)["trial"] for line in
              (out / "predictions.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert trials and set(trials) == {1}
