# -*- coding: utf-8 -*-
"""分层指标、错误归类与双口径聚合。"""
from __future__ import annotations

import re
import statistics
from typing import Any

from benchmark.cases import KINDS, Case
from benchmark.ontology_api import NAME_TO_TABLE

# 错误类型枚举：前八项由 eval-harness 规范给定，`false_refusal` 用于承载非 reject 档的误拒
ERROR_TYPES = (
    "entity_missing",       # 实体漏抽
    "entity_spurious",      # 实体错抽
    "role_confusion",       # 角色串位
    "path_not_found",       # 路径不通
    "join_direction",       # JOIN 方向错
    "aggregation_error",    # 聚合错
    "hallucinated_no_refusal",  # 幻觉未拒答
    "false_refusal",        # 误拒
    "other",
)

ERROR_TYPE_LABELS = {
    "entity_missing": "实体漏抽",
    "entity_spurious": "实体错抽",
    "role_confusion": "角色串位",
    "path_not_found": "路径不通",
    "join_direction": "JOIN 方向错",
    "aggregation_error": "聚合错",
    "hallucinated_no_refusal": "幻觉未拒答",
    "false_refusal": "误拒",
    "other": "其他",
}

LAYERS = ("L1", "L2", "L3", "L4")

# 数据集生命周期集合在汇总里的键前缀，避免与档位（kind）键冲突
SET_BUCKET_PREFIX = "set:"

_TABLE_REF = re.compile(r"\b(?:from|join)\s+`?([a-z_][a-z0-9_]*)`?", re.I)
_AGG_FUNC = re.compile(r"\b(count|sum|avg|max|min)\s*\(", re.I)


def entity_scores(predicted: list[str], gold: list[str]) -> dict[str, Any]:
    pred_set, gold_set = set(predicted or []), set(gold or [])
    hit = len(pred_set & gold_set)
    precision = hit / len(pred_set) if pred_set else 0.0
    recall = hit / len(gold_set) if gold_set else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "exact_match": pred_set == gold_set,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "missing": sorted(gold_set - pred_set),
        "spurious": sorted(pred_set - gold_set),
    }


def gold_table_counts(sql: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in _TABLE_REF.findall(sql or ""):
        key = table.lower()
        counts[key] = counts.get(key, 0) + 1
    return counts


def path_table_counts(valid_paths: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    if not valid_paths:
        return counts
    first = valid_paths[0] if isinstance(valid_paths, list) else valid_paths
    for node in (first or {}).get("nodes", []):
        table = NAME_TO_TABLE.get(str(node.get("name", "")))
        if table:
            counts[table] = counts.get(table, 0) + 1
    return counts


def role_diagnosis(case: Case, valid_paths: Any) -> dict[str, Any]:
    """角色正确性诊断：路径里某对象类的出现次数不足以覆盖 gold SQL 的同表引用次数，
    说明多重角色被塌缩成了同一个节点。仅作 L2 诊断，不参与 L4 判定。"""
    if case.is_reject or not case.sql_gold:
        return {"applicable": False, "ok": None, "collapsed_tables": []}

    gold_counts = gold_table_counts(case.sql_gold)
    pred_counts = path_table_counts(valid_paths)
    collapsed = sorted(
        table for table, need in gold_counts.items() if pred_counts.get(table, 0) < need
    )
    return {"applicable": True, "ok": not collapsed, "collapsed_tables": collapsed}


def path_consistency(valid_paths: Any, path_gold: dict | None) -> dict[str, Any]:
    if not path_gold:
        return {"applicable": False, "match": None}
    if not valid_paths:
        return {"applicable": True, "match": False}
    first = valid_paths[0] if isinstance(valid_paths, list) else valid_paths
    return {
        "applicable": True,
        "match": list(first.get("edges") or []) == list(path_gold.get("edges") or []),
    }


def _has_aggregation(sql: str) -> bool:
    return bool(_AGG_FUNC.search(sql or ""))


def classify_error(case: Case, record: dict[str, Any]) -> str:
    """按"最早出错层级"给失败用例归类。"""
    if case.is_reject:
        return "" if record["L4"]["pass"] else "hallucinated_no_refusal"

    if record["L4"]["pass"]:
        return ""
    if record["L4"].get("refused"):
        return "false_refusal"

    l1 = record["L1"]
    if l1.get("applicable") and not l1.get("exact_match"):
        if l1.get("missing"):
            return "entity_missing"
        if l1.get("spurious"):
            return "entity_spurious"

    l2 = record["L2"]
    if l2.get("applicable") and not l2.get("non_empty_path"):
        return "path_not_found"
    if l2.get("role", {}).get("applicable") and l2["role"].get("ok") is False:
        return "role_confusion"

    if _has_aggregation(case.sql_gold) != _has_aggregation(record["L4"].get("sql", "")):
        return "aggregation_error"

    reason = record["L4"].get("compare", {}).get("reason", "")
    if reason in ("row_count_mismatch", "row_order_mismatch"):
        return "join_direction"
    return "other"


def earliest_failed_layer(record: dict[str, Any]) -> str:
    for layer in LAYERS:
        info = record.get(layer, {})
        if info.get("applicable") and info.get("pass") is False:
            return layer
    return ""


def _rate(passed: int, total: int) -> float | None:
    return round(passed / total, 4) if total else None


def aggregate(records: list[dict[str, Any]], cases_by_id: dict[str, Case]) -> dict[str, Any]:
    """按 分层 × 分档 × 集合 汇总，并并列输出级联/隔离两种口径。"""
    buckets: dict[str, list[dict[str, Any]]] = {"__all__": []}
    for record in records:
        buckets["__all__"].append(record)
        buckets.setdefault(record["kind"], []).append(record)
        case = cases_by_id.get(record["case_id"])
        if case is not None:
            # 数据集生命周期集合独立成桶：capability / regression / production_challenge
            buckets.setdefault(f"{SET_BUCKET_PREFIX}{case.set_name}", []).append(record)

    summary: dict[str, Any] = {}
    for bucket, items in buckets.items():
        entry: dict[str, Any] = {"count": len(items)}
        for layer in LAYERS:
            cascade = [i for i in items if i[layer].get("applicable")]
            if cascade:
                passed = sum(1 for i in cascade if i[layer].get("pass"))
                entry[f"{layer}_cascade"] = {
                    "total": len(cascade),
                    "passed": passed,
                    "accuracy": _rate(passed, len(cascade)),
                }
            isolated = [i for i in items if (i[layer].get("isolated") or {}).get("applicable")]
            if isolated:
                passed = sum(1 for i in isolated if i[layer]["isolated"].get("pass"))
                entry[f"{layer}_isolated"] = {
                    "total": len(isolated),
                    "passed": passed,
                    "accuracy": _rate(passed, len(isolated)),
                }
        l1_items = [i for i in items if i["L1"].get("applicable")]
        if l1_items:
            entry["L1_f1"] = round(statistics.mean(i["L1"]["f1"] for i in l1_items), 4)
        l2_items = [i for i in items if i["L2"].get("applicable")]
        if l2_items:
            entry["L2_non_empty_path_rate"] = _rate(
                sum(1 for i in l2_items if i["L2"].get("non_empty_path")), len(l2_items)
            )
            role_items = [i for i in l2_items if i["L2"].get("role", {}).get("applicable")]
            if role_items:
                entry["L2_role_accuracy"] = _rate(
                    sum(1 for i in role_items if i["L2"]["role"].get("ok")), len(role_items)
                )
        # 拒答口径按桶分别计算：集合分桶后，误拒率不能用全集数字代替
        non_reject = [i for i in items if not cases_by_id[i["case_id"]].is_reject]
        if non_reject:
            entry["false_refusal_rate"] = _rate(
                sum(1 for i in non_reject if i["L4"].get("refused")), len(non_reject)
            )
        reject = [i for i in items if cases_by_id[i["case_id"]].is_reject]
        if reject:
            entry["reject_accuracy"] = _rate(
                sum(1 for i in reject if i["L4"].get("pass")), len(reject)
            )
        summary[bucket] = entry

    error_counts = {name: 0 for name in ERROR_TYPES}
    failures = 0
    for record in records:
        error = record.get("error_type") or ""
        if error:
            error_counts[error] = error_counts.get(error, 0) + 1
            failures += 1
    summary["errors"] = {
        "total_failures": failures,
        "by_type": {
            name: {"count": count, "ratio": _rate(count, failures)}
            for name, count in error_counts.items()
            if count
        },
    }

    summary["cost"] = cost_summary(records)
    return summary


def cost_summary(records: list[dict[str, Any]], high_turn_threshold: int = 8) -> dict[str, Any]:
    if not records:
        return {}
    turns = [r["cost"]["turns"] for r in records]
    tokens = [r["cost"]["effective_tokens"] for r in records]
    latencies = sorted(r["cost"]["latency_ms"] for r in records)
    index = max(0, min(len(latencies) - 1, int(round(0.95 * (len(latencies) - 1)))))
    return {
        "avg_turns": round(statistics.mean(turns), 2),
        "avg_effective_tokens_per_query": round(statistics.mean(tokens), 1),
        "avg_total_tokens_per_query": round(statistics.mean(r["cost"]["total_tokens"] for r in records), 1),
        "p95_latency_ms": latencies[index],
        "high_turn_threshold": high_turn_threshold,
        "high_turn_cases": [
            {"case_id": r["case_id"], "turns": r["cost"]["turns"]}
            for r in records
            if r["cost"]["turns"] > high_turn_threshold
        ],
    }


def kind_order(counts: dict[str, Any]) -> list[str]:
    return [k for k in KINDS if k in counts]
