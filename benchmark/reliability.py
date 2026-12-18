# -*- coding: utf-8 -*-
"""跨 trial 的独立可靠性与不确定性量化。

温度 0 不等于确定性：单次结果只能做功能烟测或配对消融，不能证明用户每次调用都稳定。
本模块对「同一用例独立采样若干次」的结果计算 pass@k、pass^k 与 bootstrap 置信区间。

口径（三点必须同时成立才算一次合法 trial）：
1. **独立采样**：跨 trial 不复用 LLM 响应，每个 trial 用自己的客户端；
2. **题目为统计单元**：先按用例聚合 k 次结果，再对用例取平均，避免多次采样同一题刷高分母；
3. **确定性区间**：bootstrap 用固定随机种子与固定重采样次数，报告可复现。

区间只反映「题目数有限」带来的抽样不确定性，不含模型版本变化、数据漂移或提示词改动等系统偏差。
"""
from __future__ import annotations

import random
from statistics import fmean
from typing import Any, Iterable, Mapping, Sequence

from benchmark.cases import Case

DEFAULT_K = 3
DEFAULT_RESAMPLES = 2000
DEFAULT_CONFIDENCE = 0.95
DEFAULT_SEED = 20260901


def pass_at_k(flags: Sequence[bool], k: int) -> bool:
    """前 k 次中至少一次通过。"""
    window = list(flags)[:k]
    return bool(window) and any(window)


def pass_pow_k(flags: Sequence[bool], k: int) -> bool:
    """前 k 次全部通过；不足 k 次不算通过（分母不足不得当成功）。"""
    window = list(flags)[:k]
    return len(window) == k and all(window)


def bootstrap_intervals(
    vectors: Mapping[str, Sequence[float]],
    *,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int = DEFAULT_SEED,
) -> dict[str, dict[str, float | None]]:
    """一次索引重采样同时给多个指标算 percentile 区间，避免逐指标重复采样。

    `vectors` 是 指标名 → 每个用例的取值（0/1 或比例）。所有向量必须等长且非空。
    """
    names = list(vectors)
    if not names:
        return {}
    n = len(vectors[names[0]])
    if n == 0:
        return {name: {"low": None, "high": None, "mean": None} for name in names}
    if any(len(vectors[name]) != n for name in names):
        raise ValueError("bootstrap 的各个指标向量必须等长")

    rng = random.Random(seed)
    draws: dict[str, list[float]] = {name: [] for name in names}
    for _ in range(max(1, resamples)):
        picked = [rng.randrange(n) for _ in range(n)]
        for name in names:
            vector = vectors[name]
            draws[name].append(fmean(vector[i] for i in picked))

    alpha = (1.0 - confidence) / 2.0
    result: dict[str, dict[str, float | None]] = {}
    for name in names:
        values = sorted(draws[name])
        low_index = max(0, min(len(values) - 1, int(round(alpha * (len(values) - 1)))))
        high_index = max(0, min(len(values) - 1, int(round((1 - alpha) * (len(values) - 1)))))
        result[name] = {
            "low": round(values[low_index], 4),
            "high": round(values[high_index], 4),
            "mean": round(fmean(draws[name]), 4),
        }
    return result


def _case_indicators(
    trials_by_case: Mapping[str, Sequence[bool]], k: int
) -> dict[str, dict[str, float]]:
    return {
        case_id: {
            "pass@1": 1.0 if pass_at_k(flags, 1) else 0.0,
            f"pass@{k}": 1.0 if pass_at_k(flags, k) else 0.0,
            f"pass^{k}": 1.0 if pass_pow_k(flags, k) else 0.0,
        }
        for case_id, flags in trials_by_case.items()
    }


def _group_block(
    case_ids: Iterable[str],
    indicators: Mapping[str, dict[str, float]],
    *,
    resamples: int,
    confidence: float,
    seed: int,
) -> dict[str, Any]:
    ids = [case_id for case_id in case_ids if case_id in indicators]
    if not ids:
        return {"count": 0}
    names = list(next(iter(indicators.values())))
    vectors = {name: [indicators[case_id][name] for case_id in ids] for name in names}
    intervals = bootstrap_intervals(vectors, resamples=resamples, confidence=confidence, seed=seed)
    block: dict[str, Any] = {"count": len(ids)}
    for name in names:
        block[name] = round(fmean(vectors[name]), 4)
        block[f"{name}_ci"] = intervals.get(name)
    return block


def summarize(
    trials_by_case: Mapping[str, Sequence[bool]],
    cases_by_id: Mapping[str, Case],
    *,
    k: int = DEFAULT_K,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """按题目聚合 k 次独立结果，输出 pass@1 / pass@k / pass^k 与 95% bootstrap 区间。

    `trials_by_case`：用例 id → 各 trial 的 L4 是否通过（顺序即 trial 顺序）。
    """
    if k < 1:
        raise ValueError("k 必须 ≥ 1")
    clean: dict[str, list[bool]] = {
        str(case_id): [bool(flag) for flag in flags] for case_id, flags in trials_by_case.items()
    }
    observed = min((len(flags) for flags in clean.values()), default=0)
    # 采样次数少于 k 时，pass@k 与 pass^k 都退化成 pass@observed；显式降级而不是假装达标
    effective_k = min(k, observed) if observed else k
    clamped = effective_k != k

    indicators = _case_indicators(clean, effective_k)
    bootstrap = {
        "resamples": max(1, resamples),
        "confidence": confidence,
        "seed": seed,
        "unit": "case",
        "deterministic": True,
    }
    report: dict[str, Any] = {
        "trials_requested": k,
        "k": effective_k,
        "trials_observed": observed,
        "cases": len(clean),
        "k_clamped": clamped,
        "bootstrap": bootstrap,
        "metric_names": ["pass@1", f"pass@{effective_k}", f"pass^{effective_k}"],
    }
    if clamped and clean:
        report["clamp_reason"] = (
            f"只观察到 {observed} 次独立采样，少于请求的 {k} 次；pass@{k} 与 pass^{k} "
            f"已降级为 pass@{effective_k} / pass^{effective_k}，不得按 k={k} 解读"
        )

    groups: dict[str, dict[str, Any]] = {
        "overall": _group_block(clean.keys(), indicators, resamples=resamples,
                                confidence=confidence, seed=seed)
    }
    for bucket, field in (("by_kind", "kind"), ("by_set", "set_name")):
        grouped: dict[str, list[str]] = {}
        for case_id in clean:
            case = cases_by_id.get(case_id)
            if case is None:
                continue
            grouped.setdefault(str(getattr(case, field, "") or "unknown"), []).append(case_id)
        groups[bucket] = {
            name: _group_block(ids, indicators, resamples=resamples,
                               confidence=confidence, seed=seed)
            for name, ids in sorted(grouped.items())
        }
    report["groups"] = groups
    return report
