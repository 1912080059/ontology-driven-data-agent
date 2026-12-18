# -*- coding: utf-8 -*-
"""分层评测运行器。

用法（项目根目录）：
    python -m benchmark.run_eval --pipeline system naive_llm no_heuristics
    python -m benchmark.run_eval --pipeline no_heuristics --only role_ambiguous_001
    python -m benchmark.run_eval --pipeline system --l4 composed   # 不走真实 agent 循环

产出目录：`benchmark/reports/<timestamp>/`，含 metrics.json / predictions.jsonl / report.md。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from benchmark import metrics as M
from benchmark.build_gold import load_excluded, load_gold
from benchmark.cases import CASES_PATH, Case, CaseValidationError, count_by_set, load_cases, underfilled_kinds
from benchmark.fingerprint import compare as compare_fingerprint
from benchmark.fingerprint import compute_fingerprint, load_fingerprint
from benchmark.llm_client import CostMeter, EvalLLM
from benchmark.pipelines import PIPELINE_NAMES, build_pipeline, evaluation_isolation
from benchmark.reliability import DEFAULT_K, DEFAULT_RESAMPLES, DEFAULT_SEED
from benchmark.reliability import summarize as summarize_reliability
from benchmark.report import resolve_track, validate_track, write_report
from benchmark.resultset import compare as compare_results
from benchmark.resultset import snapshot
from benchmark.sql_exec import NotSelectOnly, assert_select_only, run_query

REPORTS_DIR = Path(__file__).resolve().with_name("reports")

_NOT_APPLICABLE = {"applicable": False, "pass": None}


def _execute(sql: str) -> dict[str, Any]:
    """先 SELECT-only 校验再执行；校验失败时不触达数据库。"""
    if not str(sql or "").strip():
        return {"ok": False, "reason": "empty_sql", "result": None}
    try:
        checked = assert_select_only(sql)
    except NotSelectOnly as exc:
        return {"ok": False, "reason": f"not_select_only: {exc}", "result": None}
    try:
        raw = run_query(checked)
    except Exception as exc:  # noqa: BLE001 - 单条 SQL 执行失败不应中断整轮
        return {"ok": False, "reason": f"execution_error: {type(exc).__name__}: {exc}", "result": None}
    return {"ok": True, "reason": "", "result": snapshot(raw["columns"], raw["rows"])}


def _ex_layer(sql: str, gold: dict[str, Any] | None, applicable: bool) -> dict[str, Any]:
    if not applicable or gold is None:
        return dict(_NOT_APPLICABLE)
    executed = _execute(sql)
    if not executed["ok"]:
        return {
            "applicable": True,
            "pass": False,
            "sql": sql,
            "compare": {"match": False, "reason": executed["reason"], "detail": ""},
        }
    verdict = compare_results(gold, executed["result"], ordered=bool(gold.get("order_sensitive")))
    return {
        "applicable": True,
        "pass": bool(verdict["match"]),
        "sql": sql,
        "row_count": executed["result"]["row_count"],
        "compare": verdict,
    }


def evaluate_case(pipeline, case: Case, gold: dict[str, Any] | None, l4_mode: str) -> dict[str, Any]:
    meter = CostMeter()
    record: dict[str, Any] = {
        "case_id": case.id,
        "kind": case.kind,
        "pipeline": pipeline.name,
        "question": case.question,
    }
    # 单次 LLM 调用失败只让本条用例失败；占比过高由 main 判定为「本轮无效」
    llm_errors: list[str] = []

    def collect(step: dict[str, Any]) -> None:
        if step.get("llm_error"):
            llm_errors.append(str(step.get("error") or "llm_error"))

    # ── L1 实体抽取 ──
    if pipeline.supports_layers and not case.is_reject:
        step = pipeline.extract_entities(case.question, meter)
        collect(step)
        scores = M.entity_scores(step["entities"], case.entities_gold)
        record["L1"] = {
            "applicable": True,
            "pass": scores["exact_match"],
            "predicted": step["entities"],
            "refused": step["refused"],
            **scores,
        }
        predicted_entities = step["entities"]
    else:
        record["L1"] = dict(_NOT_APPLICABLE)
        predicted_entities = []

    # ── L2 路径检索（级联 / 隔离）──
    if pipeline.supports_layers and not case.is_reject:
        cascade = pipeline.retrieve_path(predicted_entities, meter)
        isolated = pipeline.retrieve_path(case.entities_gold, meter)
        record["L2"] = {
            "applicable": True,
            "pass": bool(cascade["valid_paths"]),
            "non_empty_path": bool(cascade["valid_paths"]),
            "path": (cascade["valid_paths"] or [{}])[0].get("path", ""),
            "role": M.role_diagnosis(case, cascade["valid_paths"]),
            "path_consistency": M.path_consistency(cascade["valid_paths"], case.path_gold),
            "isolated": {
                "applicable": True,
                "pass": bool(isolated["valid_paths"]),
                "non_empty_path": bool(isolated["valid_paths"]),
                "path": (isolated["valid_paths"] or [{}])[0].get("path", ""),
                "role": M.role_diagnosis(case, isolated["valid_paths"]),
            },
        }
        cascade_paths = cascade["valid_paths"]
        isolated_paths = isolated["valid_paths"]
    else:
        record["L2"] = dict(_NOT_APPLICABLE)
        cascade_paths, isolated_paths = [], []

    # ── L3 SQL 生成（级联 / 隔离）──
    if pipeline.supports_layers and not case.is_reject:
        # 隔离口径优先用人工标注的 path_gold；未标注时退化为「gold 实体检索出的路径」
        gold_paths = [case.path_gold] if case.path_gold else isolated_paths
        cascade_compiled = pipeline.compile_sql(case.question, cascade_paths, meter)
        isolated_compiled = pipeline.compile_sql(case.question, gold_paths, meter)
        collect(cascade_compiled)
        collect(isolated_compiled)
        cascade_sql = cascade_compiled["sql"]
        isolated_sql = isolated_compiled["sql"]
        record["L3"] = _ex_layer(cascade_sql, gold, True)
        record["L3"]["isolated"] = _ex_layer(isolated_sql, gold, True)
        record["L3"]["isolated"]["path_source"] = "path_gold" if case.path_gold else "gold_entities_retrieval"
    else:
        record["L3"] = dict(_NOT_APPLICABLE)

    # ── L4 端到端 ──
    if l4_mode == "composed" and pipeline.supports_layers and not case.is_reject:
        outcome = {
            "sql": record["L3"].get("sql", ""),
            "refused": not record["L3"].get("sql"),
            "entities": predicted_entities,
        }
    else:
        outcome = pipeline.end_to_end(case.question, meter)
        collect(outcome)

    if case.is_reject:
        refused = bool(outcome.get("refused"))
        record["L4"] = {
            "applicable": True,
            "pass": refused,
            "refused": refused,
            "sql": outcome.get("sql", ""),
            "compare": {"match": refused, "reason": "" if refused else "answered_unanswerable", "detail": ""},
        }
    else:
        refused = bool(outcome.get("refused"))
        if refused:
            record["L4"] = {
                "applicable": True,
                "pass": False,
                "refused": True,
                "sql": "",
                "compare": {"match": False, "reason": "false_refusal", "detail": ""},
            }
        else:
            record["L4"] = _ex_layer(outcome.get("sql", ""), gold, True)
            record["L4"]["refused"] = False

    record["cost"] = meter.to_dict()
    record["llm_errors"] = llm_errors
    record["llm_error"] = bool(llm_errors)
    record["error_type"] = M.classify_error(case, record)
    record["earliest_failed_layer"] = M.earliest_failed_layer(record)
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description="NL2SQL 分层评测运行器")
    parser.add_argument("--pipeline", nargs="+", default=["system"], choices=list(PIPELINE_NAMES))
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--only", nargs="*", default=None, help="只跑指定 case id")
    parser.add_argument("--kind", nargs="*", default=None, help="只跑指定档位")
    parser.add_argument("--limit", type=int, default=0, help="每档最多跑几条（0 表示不限）")
    parser.add_argument("--l4", choices=["agent", "composed"], default="composed",
                        help="端到端口径：composed（默认）分层串联，三条链路可公平对照；agent 走真实 AgentLoop，仅作诊断，" \
                             "agent 为作答会多选列，在严格列数口径下系统性失败，不得与 composed 结果横向比较")
    parser.add_argument("--high-turn-threshold", type=int, default=8)
    parser.add_argument("--trials", type=int, default=1,
                        help="独立重复采样次数（默认 1）。>1 时每个 trial 用独立客户端真实调用，"
                             "跨 trial 不回放响应，并额外输出 pass@1 / pass@k / pass^k 与 bootstrap 区间")
    parser.add_argument("--bootstrap-resamples", type=int, default=DEFAULT_RESAMPLES,
                        help="bootstrap 重采样次数（固定随机种子，报告可复现）")
    parser.add_argument("--reliability-k", type=int, default=DEFAULT_K,
                        help="pass@k / pass^k 的 k（默认 3；采样次数不足时自动降级并在报告标注）")
    parser.add_argument("--max-llm-error-rate", type=float, default=0.2,
                        help="链路内 LLM 调用异常占比的上限（默认 0.2）。超过即判定本轮无效："
                             "报告照写但显著标注，进程以退出码 3 结束，避免把「全 0」当合法基线")
    parser.add_argument("--out", type=Path, default=None, help="报告输出目录，默认按时间戳生成")
    args = parser.parse_args()

    if args.trials < 1:
        print("--trials 必须 ≥ 1", file=sys.stderr)
        return 2
    if args.reliability_k < 1:
        print("--reliability-k 必须 ≥ 1", file=sys.stderr)
        return 2

    # 赛道自洽性先于任何评测动作校验：不合法时不得浪费一次真实调用
    try:
        track = validate_track(resolve_track(args.l4), list(args.pipeline), args.l4)
    except ValueError as exc:
        print(f"赛道校验失败：{exc}", file=sys.stderr)
        return 2

    try:
        cases = load_cases(args.cases)
    except CaseValidationError as exc:
        print(exc, file=sys.stderr)
        return 2

    excluded = load_excluded()
    if excluded:
        print(f"跳过 build_gold 剔除的 {len(excluded)} 条无效用例：{sorted(excluded)}")
        cases = [c for c in cases if c.id not in excluded]

    if args.only:
        cases = [c for c in cases if c.id in set(args.only)]
    if args.kind:
        cases = [c for c in cases if c.kind in set(args.kind)]
    if args.limit:
        per_kind: dict[str, int] = {}
        picked = []
        for case in cases:
            if per_kind.get(case.kind, 0) >= args.limit:
                continue
            per_kind[case.kind] = per_kind.get(case.kind, 0) + 1
            picked.append(case)
        cases = picked
    if not cases:
        print("没有可运行的用例", file=sys.stderr)
        return 2

    fingerprint = compare_fingerprint(compute_fingerprint(), load_fingerprint())
    if fingerprint["drift"]:
        print("!! 数据指纹与记录不一致，本次结果不可与历史报告横向对比", file=sys.stderr)

    trials_total = max(1, args.trials)
    cases_by_id = {c.id: c for c in cases}
    all_records: dict[str, list[dict[str, Any]]] = {}
    all_metrics: dict[str, Any] = {}
    trial_flags: dict[str, dict[str, list[bool]]] = {name: {} for name in args.pipeline}
    llm_description: dict[str, Any] = {}

    with evaluation_isolation():
        for name in args.pipeline:
            for trial in range(1, trials_total + 1):
                # 每个 trial 一个全新的 EvalLLM：跨 trial 独立采样，绝不复用上一次的响应回放
                llm = EvalLLM()
                llm_description = llm.describe()
                pipeline = build_pipeline(name, llm, use_agent=(args.l4 == "agent"))
                label = f"链路 {name}" + (f" · trial {trial}/{trials_total}" if trials_total > 1 else "")
                print(f"\n=== {label}（{len(cases)} 条）===")
                records = []
                for index, case in enumerate(cases, 1):
                    gold = None if case.is_reject else load_gold(case.id)
                    if gold is None and not case.is_reject:
                        print(f"  [{index}/{len(cases)}] {case.id} 缺少 gold 快照，跳过")
                        continue
                    record = evaluate_case(pipeline, case, gold, args.l4)
                    record["trial"] = trial
                    records.append(record)
                    trial_flags[name].setdefault(case.id, []).append(bool(record["L4"]["pass"]))
                    if trial == 1:
                        # 主指标表固定取第 1 个 trial，与历史单次报告同口径，可直接逐档比对
                        all_records.setdefault(name, []).append(record)
                    mark = "PASS" if record["L4"]["pass"] else f"FAIL({record['error_type']})"
                    print(f"  [{index}/{len(cases)}] {case.id} {mark}")
                if trial == 1:
                    summary = M.aggregate(records, cases_by_id)
                    summary["cost"] = M.cost_summary(records, args.high_turn_threshold)
                    errored = sum(1 for r in records if r.get("llm_error"))
                    summary["llm_errors"] = {
                        "count": errored,
                        "total": len(records),
                        "rate": round(errored / len(records), 4) if records else None,
                    }
                    all_metrics[name] = summary
            if trials_total > 1:
                all_metrics[name]["reliability"] = summarize_reliability(
                    trial_flags[name], cases_by_id,
                    k=args.reliability_k, resamples=args.bootstrap_resamples, seed=DEFAULT_SEED,
                )

    # LLM 整体不可用（密钥失效／额度耗尽／网关异常）会让所有用例静默变成失败。
    # 报告照写作为证据，但必须显著标注并以非零码结束，不能把「全 0」当成合法基线。
    invalid = {
        name: summary["llm_errors"]
        for name, summary in all_metrics.items()
        if (summary.get("llm_errors") or {}).get("rate") is not None
        and summary["llm_errors"]["rate"] > args.max_llm_error_rate
    }

    out_dir = args.out or REPORTS_DIR / datetime.now().strftime("%Y%m%d_%H%M%S")
    write_report(
        out_dir,
        context={
            "generated_at": datetime.now().replace(microsecond=0).isoformat(),
            "track": track,
            "cases_file": str(args.cases),
            "case_count": len(cases),
            "case_counts_by_kind": {k: sum(1 for c in cases if c.kind == k) for k in {c.kind for c in cases}},
            "case_counts_by_set": count_by_set(cases),
            "underfilled_kinds": underfilled_kinds(cases),
            "excluded_cases": excluded,
            "data_fingerprint": fingerprint,
            "llm": llm_description,
            "pipelines": list(args.pipeline),
            "l4_mode": args.l4,
            "trials": trials_total,
            "llm_error_rate_threshold": args.max_llm_error_rate,
            "invalid_pipelines": invalid,
            "reliability": {
                "k": args.reliability_k,
                "resamples": args.bootstrap_resamples,
                "seed": DEFAULT_SEED,
                "primary_trial": 1,
                "note": "分层指标表固定取第 1 个 trial，与历史单次报告同口径；"
                        "跨 trial 可靠性见「独立采样可靠性」一节，二者不可互相替代。",
            },
        },
        metrics=all_metrics,
        records=all_records,
    )
    print(f"\n报告已写入 {out_dir}")
    if invalid:
        for name, info in invalid.items():
            print(
                f"!! 链路 {name} 的 LLM 调用失败率 {info['rate']:.1%}（{info['count']}/{info['total']}）"
                f"超过阈值 {args.max_llm_error_rate:.1%}，本轮结果无效",
                file=sys.stderr,
            )
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
