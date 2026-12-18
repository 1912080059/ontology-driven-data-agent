# -*- coding: utf-8 -*-
"""长跑批的容错契约：单条 LLM 失败降级为「该条用例失败」，整体失败必须显式拦下。

背景：全量基线是 150 题 × 3 链路 × 3 trial 的数小时跑批。两种失败被刻意区别对待——
- 一次网络抖动：不该报废已跑完的结果 → 降级为该条用例失败
- 密钥／额度／网关整体不可用：绝不能被当成「模型全答错」→ 判定本轮无效并非零退出
"""
from __future__ import annotations

import json
import sys

import pytest

from benchmark import pipelines as P
from benchmark import report as R
from benchmark import run_eval
from benchmark.llm_client import CostMeter

CASES = [{"id": "simple_001", "kind": "simple", "question": "问题",
          "entities_gold": ["企业"], "sql_gold": "SELECT name FROM company", "note": "理由"}]

GOLD = {"columns": ["name"], "rows": [["甲"]], "row_count": 1, "order_sensitive": False}


class ExplodingLLM:
    """模拟密钥失效／网关 5xx：每次调用都抛异常。"""

    def __init__(self, *args, **kwargs) -> None:
        pass

    def complete(self, system_prompt, user_prompt, meter):
        raise RuntimeError("网关 502")

    def describe(self):
        return {"model": "exploding", "provider": "fake", "temperature": 0.0, "max_tokens": 16}


# ── 链路层：单次调用失败不冒泡 ──


def test_extract_entities_degrades_instead_of_raising():
    pipeline = P.build_pipeline("system", ExplodingLLM(), use_agent=False)
    step = pipeline.extract_entities("列出所有供应商企业的名称", CostMeter())
    assert step["llm_error"] is True
    assert step["entities"] == []
    assert "llm_error" in step["error"] and "502" in step["error"]


def test_compile_sql_degrades_instead_of_raising():
    pipeline = P.build_pipeline("system", ExplodingLLM(), use_agent=False)
    result = pipeline.compile_sql("问题", [{"path": "企业", "nodes": [{"name": "企业"}]}], CostMeter())
    assert result["llm_error"] is True
    assert result["sql"] == ""


def test_naive_pipeline_degrades_instead_of_raising(monkeypatch):
    monkeypatch.setattr(P.ontology_api, "show_create_tables", lambda: "CREATE TABLE company (...)")
    pipeline = P.build_pipeline("naive_llm", ExplodingLLM())
    outcome = pipeline.end_to_end("问题", CostMeter())
    assert outcome["llm_error"] is True
    assert outcome["sql"] == ""


def test_json_parse_failure_is_not_counted_as_llm_error():
    """模型答非所问（输出不是 JSON）是真实能力失败，不能算作调用异常。"""

    class GarbageLLM:
        def __init__(self, *args, **kwargs):
            pass

        def complete(self, system_prompt, user_prompt, meter):
            return "抱歉，我无法按要求输出 JSON。"

    pipeline = P.build_pipeline("system", GarbageLLM(), use_agent=False)
    step = pipeline.extract_entities("问题", CostMeter())
    assert step["llm_error"] is False
    assert step["error"]


# ── 报告层：整体不可用必须显著标注 ──


def test_header_flags_invalid_run():
    context = {
        "generated_at": "2026-09-20T00:00:00",
        "track": R.TRACK_OUTCOME,
        "cases_file": "cases.jsonl",
        "case_count": 1,
        "data_fingerprint": {"match": True, "actual_checksum": "0123456789abcdef"},
        "llm": {"model": "exploding", "provider": "fake", "temperature": 0.0, "max_tokens": 16},
        "pipelines": ["system"],
        "l4_mode": "composed",
        "trials": 1,
        "llm_error_rate_threshold": 0.2,
        "invalid_pipelines": {"system": {"count": 3, "total": 3, "rate": 1.0}},
    }
    text = "\n".join(R._header(context))
    assert "本轮结果无效" in text
    assert "100.0%" in text and "20.0%" in text
    assert "不得作为基线" in text


def test_header_silent_when_no_invalid_pipeline():
    context = {
        "generated_at": "2026-09-20T00:00:00",
        "track": R.TRACK_OUTCOME,
        "cases_file": "cases.jsonl",
        "case_count": 1,
        "data_fingerprint": {"match": True, "actual_checksum": "0123456789abcdef"},
        "llm": {"model": "m", "provider": "fake", "temperature": 0.0, "max_tokens": 16},
        "pipelines": ["system"],
        "l4_mode": "composed",
        "trials": 1,
        "invalid_pipelines": {},
    }
    assert "本轮结果无效" not in "\n".join(R._header(context))


# ── 端到端：整体不可用时退出码为 3，但报告仍然落盘 ──


@pytest.fixture
def exploding(tmp_path, monkeypatch):
    cases_path = tmp_path / "cases.jsonl"
    cases_path.write_text(json.dumps(CASES[0], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(run_eval, "load_gold", lambda case_id: GOLD)
    monkeypatch.setattr(run_eval, "load_excluded", lambda: {})
    monkeypatch.setattr(run_eval, "EvalLLM", ExplodingLLM)
    monkeypatch.setattr(run_eval, "compute_fingerprint", lambda: {"checksum": "deadbeef"})
    monkeypatch.setattr(run_eval, "load_fingerprint", lambda: {"checksum": "deadbeef"})
    monkeypatch.setattr(run_eval, "compare_fingerprint", lambda actual, recorded: {
        "drift": False, "match": True, "actual_checksum": "deadbeef", "changed_tables": [],
    })

    def run(out, *extra):
        monkeypatch.setattr(sys, "argv", [
            "run_eval", "--cases", str(cases_path), "--pipeline", "system",
            "--out", str(out), *extra,
        ])
        return run_eval.main()

    return run, tmp_path


def test_total_llm_outage_exits_nonzero_but_keeps_the_report(exploding):
    run, tmp_path = exploding
    out = tmp_path / "report"
    assert run(out) == 3

    payload = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert payload["context"]["invalid_pipelines"]["system"]["rate"] == 1.0
    assert payload["metrics"]["system"]["llm_errors"] == {"count": 1, "total": 1, "rate": 1.0}

    text = (out / "report.md").read_text(encoding="utf-8")
    assert "本轮结果无效" in text

    record = json.loads((out / "predictions.jsonl").read_text(encoding="utf-8").strip())
    assert record["llm_error"] is True
    assert record["llm_errors"] and "502" in record["llm_errors"][0]


def test_threshold_is_configurable(exploding):
    run, tmp_path = exploding
    # 把阈值抬到 100% 以上，同一轮结果就不再被判无效
    assert run(tmp_path / "report2", "--max-llm-error-rate", "1.5") == 0
    text = (tmp_path / "report2" / "report.md").read_text(encoding="utf-8")
    assert "本轮结果无效" not in text


def test_eval_llm_retries_truncated_response_with_larger_budget(monkeypatch):
    """推理模型把 max_tokens 花光时（finish_reason=length），应重试放大预算而不是当成空结果。"""
    from types import SimpleNamespace
    from benchmark import llm_client as L

    calls = []

    class FakeCompletions:
        def create(self, **kwargs):
            calls.append(kwargs["max_tokens"])
            if len(calls) == 1:
                return SimpleNamespace(
                    choices=[SimpleNamespace(finish_reason="length", message=SimpleNamespace(content=""))],
                    usage=None,
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content='{"ok": true}'))],
                usage=None,
            )

    monkeypatch.setattr(L, "extract_usage", lambda resp: {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
    llm = L.EvalLLM.__new__(L.EvalLLM)
    llm.config = {"provider": "fake"}
    llm.model = "fake-model"
    llm.temperature = 0.0
    llm.max_tokens = 2048
    llm.replay = False
    llm._response_cache = {}
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    meter = CostMeter()
    content = llm.complete("sys", "user", meter)

    assert content == '{"ok": true}'
    assert calls == [2048, 4096]
    assert meter.prompt_tokens == 2