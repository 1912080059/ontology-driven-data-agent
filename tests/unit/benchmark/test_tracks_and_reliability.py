# -*- coding: utf-8 -*-
"""赛道隔离（11.2）、独立采样可靠性（11.3）与集合分组（11.4）的回归断言。

这些测试只验证口径与结构，不发起真实 LLM 调用，也不触碰数据库。
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from benchmark import metrics as M
from benchmark import reliability as Rl
from benchmark import report as R
from benchmark.cases import Case

# ── 11.2 赛道隔离：禁止 composed 与 AgentLoop 混报 ──


def test_resolve_track_maps_l4_mode():
    assert R.resolve_track("composed") == R.TRACK_OUTCOME
    assert R.resolve_track("agent") == R.TRACK_BEHAVIOR


def test_unknown_l4_mode_cannot_yield_a_track():
    with pytest.raises(R.TrackMixingError):
        R.resolve_track("sideways")


def test_track_must_be_consistent_with_l4_mode():
    with pytest.raises(R.TrackMixingError):
        R.validate_track(R.TRACK_OUTCOME, ["system"], "agent")


def test_behavior_track_rejects_composed_contrast_pipelines():
    with pytest.raises(R.TrackMixingError):
        R.validate_track(R.TRACK_BEHAVIOR, ["system", "naive_llm"], "agent")


def test_track_rejects_pipeline_outside_its_own_allowlist():
    with pytest.raises(R.TrackMixingError):
        R.validate_track(R.TRACK_OUTCOME, ["agent_loop"], "composed")


def test_outcome_track_accepts_the_three_composed_pipelines():
    assert R.validate_track(R.TRACK_OUTCOME, ["system", "naive_llm", "no_heuristics"], "composed")


def _context(**overrides):
    context = {
        "generated_at": "2026-09-20T00:00:00",
        "track": R.TRACK_OUTCOME,
        "cases_file": "cases.jsonl",
        "case_count": 1,
        "data_fingerprint": {"match": True, "actual_checksum": "0123456789abcdef", "changed_tables": []},
        "llm": {"model": "fake", "provider": "fake", "temperature": 0.0, "max_tokens": 16},
        "pipelines": ["system"],
        "l4_mode": "composed",
        "trials": 1,
    }
    context.update(overrides)
    return context


def _summary(**extra):
    entry = {"count": 1}
    entry.update(extra)
    return {"__all__": entry}


def test_write_report_records_track_at_top_level(tmp_path):
    R.write_report(tmp_path / "r", _context(), {"system": _summary()}, {"system": []})
    payload = json.loads((tmp_path / "r" / "metrics.json").read_text(encoding="utf-8"))
    assert payload["track"] == R.TRACK_OUTCOME
    assert payload["context"]["track"] == R.TRACK_OUTCOME


def test_track_validation_precedes_any_file_write(tmp_path):
    out = tmp_path / "r"
    context = _context(track=R.TRACK_BEHAVIOR, l4_mode="agent", pipelines=["system", "naive_llm"])
    with pytest.raises(R.TrackMixingError):
        R.write_report(out, context, {"system": _summary()}, {"system": []})
    assert not out.exists()


def test_behavior_report_drops_composed_contrast_section(tmp_path):
    out = tmp_path / "r"
    R.write_report(
        out,
        _context(track=R.TRACK_BEHAVIOR, l4_mode="agent", pipelines=["system"]),
        {"system": _summary()},
        {"system": []},
    )
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "## 对照差值" not in text
    assert "赛道边界" in text
    assert "Agent behavior track" in text


def test_outcome_report_keeps_contrast_section(tmp_path):
    out = tmp_path / "r"
    R.write_report(out, _context(), {"system": _summary()}, {"system": []})
    assert "## 对照差值" in (out / "report.md").read_text(encoding="utf-8")


# ── 11.4 数据集生命周期集合分组 ──


def _record(case_id, kind, l4_pass, refused=False):
    return {
        "case_id": case_id,
        "kind": kind,
        "L1": {"applicable": True, "pass": True, "f1": 1.0},
        "L2": {"applicable": True, "pass": True, "non_empty_path": True,
               "role": {"applicable": True, "ok": True},
               "isolated": {"applicable": True, "pass": True, "non_empty_path": True}},
        "L3": {"applicable": True, "pass": l4_pass, "isolated": {"applicable": True, "pass": l4_pass}},
        "L4": {"applicable": True, "pass": l4_pass, "refused": refused, "sql": "",
               "compare": {"reason": ""}},
        "cost": {"turns": 1, "total_tokens": 10, "effective_tokens": 9, "latency_ms": 10},
        "error_type": "" if l4_pass else "other",
    }


def test_aggregate_buckets_by_lifecycle_set():
    cases = {
        "simple_001": Case(id="simple_001", kind="simple", question="q", entities_gold=["企业"],
                           sql_gold="SELECT 1", note="n", set_name="regression"),
        "simple_002": Case(id="simple_002", kind="simple", question="q", entities_gold=["企业"],
                           sql_gold="SELECT 1", note="n", set_name="capability"),
    }
    records = [
        _record("simple_001", "simple", True),
        _record("simple_002", "simple", False, refused=True),
    ]

    summary = M.aggregate(records, cases)

    assert summary[f"{M.SET_BUCKET_PREFIX}regression"]["count"] == 1
    assert summary[f"{M.SET_BUCKET_PREFIX}regression"]["L4_cascade"]["accuracy"] == 1.0
    assert summary[f"{M.SET_BUCKET_PREFIX}capability"]["L4_cascade"]["accuracy"] == 0.0
    # 误拒率按集合分别计算：回归集不得被能力集的误拒平均掉
    assert summary[f"{M.SET_BUCKET_PREFIX}capability"]["false_refusal_rate"] == 1.0
    assert summary[f"{M.SET_BUCKET_PREFIX}regression"]["false_refusal_rate"] == 0.0
    assert summary["__all__"]["false_refusal_rate"] == 0.5


def test_set_tables_name_missing_sets_instead_of_scoring_them_zero():
    metrics = {"system": {"__all__": {"count": 2},
                          f"{M.SET_BUCKET_PREFIX}capability": {"count": 2, "L4_cascade": {
                              "total": 2, "passed": 1, "accuracy": 0.5}}}}
    text = "\n".join(R._set_tables(metrics))
    assert "capability（能力集）" in text
    assert "regression（回归集）" in text
    assert "未覆盖" in text


def test_set_tables_skip_pipelines_without_set_buckets():
    assert R._set_tables({"system": {"__all__": {"count": 1}}}) == []


# ── 11.3 pass@k / pass^k 与 bootstrap 区间 ──


def test_pass_at_k_needs_one_hit_within_window():
    assert Rl.pass_at_k([False, True], 2)
    assert not Rl.pass_at_k([False, True], 1)
    assert not Rl.pass_at_k([], 3)


def test_pass_pow_k_needs_every_trial_and_a_full_window():
    assert Rl.pass_pow_k([True, True], 2)
    assert not Rl.pass_pow_k([True, False], 2)
    # 采样次数不足 k 时不算通过：分母不足不得当成功
    assert not Rl.pass_pow_k([True], 2)


def test_bootstrap_intervals_are_reproducible_for_a_fixed_seed():
    vectors = {"pass@1": [1.0, 0.0, 1.0, 1.0, 0.0]}
    first = Rl.bootstrap_intervals(vectors, resamples=200, seed=7)
    second = Rl.bootstrap_intervals(vectors, resamples=200, seed=7)
    assert first == second
    interval = first["pass@1"]
    assert interval["low"] <= interval["mean"] <= interval["high"]


def test_bootstrap_intervals_require_equal_length_vectors():
    with pytest.raises(ValueError):
        Rl.bootstrap_intervals({"a": [1.0, 0.0], "b": [1.0]}, resamples=10)


def _case(case_id, kind="simple", set_name="capability"):
    return Case(id=case_id, kind=kind, question="q", entities_gold=["企业"],
                sql_gold="SELECT 1", note="n", set_name=set_name)


def test_summarize_aggregates_per_case_before_averaging():
    cases = {"c1": _case("c1"), "c2": _case("c2")}
    report = Rl.summarize({"c1": [True, True, False], "c2": [False, False, True]},
                          cases, k=3, resamples=100)
    overall = report["groups"]["overall"]
    assert overall["pass@1"] == 0.5
    assert overall["pass@3"] == 1.0
    assert overall["pass^3"] == 0.0
    assert report["k_clamped"] is False


def test_summarize_groups_by_kind_and_set():
    cases = {"c1": _case("c1", kind="simple", set_name="regression"),
             "c2": _case("c2", kind="multi_hop", set_name="capability")}
    report = Rl.summarize({"c1": [True] * 3, "c2": [False] * 3}, cases, k=3, resamples=100)
    assert report["groups"]["by_set"]["regression"]["pass@3"] == 1.0
    assert report["groups"]["by_set"]["capability"]["pass@3"] == 0.0
    assert report["groups"]["by_kind"]["multi_hop"]["pass^3"] == 0.0


def test_summarize_clamps_k_and_says_so_instead_of_faking_k_trials():
    report = Rl.summarize({"c1": [True, False]}, {"c1": _case("c1")}, k=3, resamples=100)
    assert report["k"] == 2
    assert report["trials_requested"] == 3
    assert report["k_clamped"] is True
    assert "降级" in report["clamp_reason"]
    assert "pass@2" in report["metric_names"]


def test_reliability_section_is_absent_for_single_trial_runs():
    assert R._reliability_section({"system": _summary()}, {}) == []


def test_reliability_section_renders_interval_table():
    cases = {"c1": _case("c1")}
    block = Rl.summarize({"c1": [True, False, True]}, cases, k=3, resamples=100)
    metrics = {"system": {**_summary(), "reliability": block}}
    text = "\n".join(R._reliability_section(metrics, {"reliability": block["bootstrap"]}))
    assert "## 独立采样可靠性" in text
    assert "pass@1（95% 区间）" in text
    assert "不能**用来断言用户每次调用都稳定" in text


# ── 跨 trial 独立采样：不复用响应回放 ──


def _fake_llm_client(calls):
    class FakeCompletions:
        def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=f"answer-{len(calls)}"))],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=2, total_tokens=12,
                                      prompt_tokens_details=SimpleNamespace(cached_tokens=0)),
            )

    return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))


def test_replay_disabled_calls_the_model_again(monkeypatch):
    from benchmark.llm_client import CostMeter, EvalLLM

    calls = []
    monkeypatch.setattr("benchmark.llm_client.get_llm_config",
                        lambda: {"model": "fake-model", "provider": "fake", "budget": {}})
    monkeypatch.setattr("benchmark.llm_client.create_llm_client",
                        lambda _cfg: _fake_llm_client(calls))

    llm = EvalLLM(replay=False)
    assert llm.complete("system", "same question", CostMeter()) == "answer-1"
    assert llm.complete("system", "same question", CostMeter()) == "answer-2"
    assert len(calls) == 2
    assert llm.describe()["deterministic_replay"] is False


def test_fresh_client_per_trial_does_not_replay_previous_trial(monkeypatch):
    from benchmark.llm_client import CostMeter, EvalLLM

    calls = []
    monkeypatch.setattr("benchmark.llm_client.get_llm_config",
                        lambda: {"model": "fake-model", "provider": "fake", "budget": {}})
    monkeypatch.setattr("benchmark.llm_client.create_llm_client",
                        lambda _cfg: _fake_llm_client(calls))

    first, second = EvalLLM(), EvalLLM()
    assert first.complete("system", "q", CostMeter()) == "answer-1"
    # 新实例缓存为空：跨 trial 必须真实采样，否则会把一次结果重复计入分母
    assert second.complete("system", "q", CostMeter()) == "answer-2"
    assert len(calls) == 2


# ── 成本表展示：小于 1 的数值不能被当成准确率渲染 ──


def test_cost_table_does_not_render_sub_unit_turns_as_percentage():
    metrics = {"naive_llm": {"__all__": {}, "cost": {
        "avg_turns": 0.99, "avg_effective_tokens_per_query": 1679.6,
        "avg_total_tokens_per_query": 13337.5, "p95_latency_ms": 50216,
    }}}
    text = "\n".join(R._cost_table(metrics))
    assert "| 0.99 |" in text
    assert "99.0%" not in text
    assert "1679.6" in text and "50216" in text
