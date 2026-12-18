# -*- coding: utf-8 -*-
"""报告产出：metrics.json / predictions.jsonl / report.md。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmark.cases import KINDS, SET_LABELS, SETS, TARGET_COUNTS
from benchmark.metrics import ERROR_TYPE_LABELS, LAYERS, SET_BUCKET_PREFIX

# ── 两条评测赛道：禁止把 composed 与 AgentLoop 的结果混入同一份指标或总分 ──
# composed 是分层串联的 NL2SQL 口径，可与三条链路公平对照；
# agent 是真实 AgentLoop，工具编排与列选择都不同，只能单独成报告。
TRACK_OUTCOME = "nl2sql_outcome"
TRACK_BEHAVIOR = "agent_behavior"
TRACKS = (TRACK_OUTCOME, TRACK_BEHAVIOR)
TRACK_LABELS = {
    TRACK_OUTCOME: "NL2SQL outcome track（composed 分层串联）",
    TRACK_BEHAVIOR: "Agent behavior track（真实 AgentLoop，仅诊断）",
}
TRACK_BY_L4_MODE = {"composed": TRACK_OUTCOME, "agent": TRACK_BEHAVIOR}
# AgentLoop 只有 system 一条适配链路；其余链路在 agent 口径下没有定义
TRACK_PIPELINES = {
    TRACK_OUTCOME: ("system", "naive_llm", "no_heuristics"),
    TRACK_BEHAVIOR: ("system",),
}
TRACK_BOUNDARIES = {
    TRACK_OUTCOME: "本报告只承载 NL2SQL outcome，不评价 Agent 的轨迹合规性；"
                   "Agent behavior 结论见 benchmark/reports 下独立的 behavior 报告。",
    TRACK_BEHAVIOR: "本报告只承载真实 AgentLoop 的诊断口径，**不得**与 composed 的分层指标"
                    "相加、求平均或并列成同一张总分表（agent 作答会多选列，严格列数下系统性失败）。",
}


class TrackMixingError(ValueError):
    """报告试图把两条赛道的口径混入同一份指标。"""


def resolve_track(l4_mode: str) -> str:
    track = TRACK_BY_L4_MODE.get(str(l4_mode))
    if track is None:
        raise TrackMixingError(f"未知的端到端口径 {l4_mode!r}，无法判定评测赛道；合法值：{sorted(TRACK_BY_L4_MODE)}")
    return track


def validate_track(track: str, pipelines: list[str], l4_mode: str) -> str:
    """校验赛道与其链路组合自洽，返回规范化后的赛道名。"""
    if track not in TRACKS:
        raise TrackMixingError(f"未知赛道 {track!r}；合法值：{list(TRACKS)}")
    expected = resolve_track(l4_mode)
    if track != expected:
        raise TrackMixingError(
            f"赛道与端到端口径不自洽：--l4 {l4_mode} 属于 {expected}，但报告声明为 {track}；"
            "两条赛道不得写进同一份指标"
        )
    allowed = TRACK_PIPELINES[track]
    unknown = [name for name in pipelines if name not in allowed]
    if unknown:
        raise TrackMixingError(
            f"赛道 {track} 只承载链路 {list(allowed)}，不能用 {unknown}；"
            "跨赛道链路混跑会让总分无法归因"
        )
    if track == TRACK_BEHAVIOR and len(pipelines) != 1:
        raise TrackMixingError(
            f"Agent behavior track 一次只能报告 1 条链路（当前 {len(pipelines)} 条）："
            "composed 对照链路在 agent 口径下无定义，混报即等于用不可比数字拼总分"
        )
    return track


_KIND_LABELS = {
    "simple": "simple（两实体单跳）",
    "multi_hop": "multi_hop（三实体以上）",
    "role_ambiguous": "role_ambiguous（角色歧义）",
    "aggregation": "aggregation（聚合）",
    "reject": "reject（应拒答）",
}


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.1%}" if 0 <= value <= 1 else f"{value:.2f}"
    return str(value)


def _accuracy(entry: dict[str, Any], key: str) -> str:
    info = entry.get(key)
    if not info:
        return "—"
    return f'{_fmt(info["accuracy"])} ({info["passed"]}/{info["total"]})'


def _num(value: Any, digits: int = 2) -> str:
    """数值展示：不做 0~1 的百分比猜测。

    成本表的「平均轮次」会出现 0.99 这类小于 1 的合法数值，
    用 `_fmt` 会被误渲染成 `99.0%`，与准确率混淆。
    """
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _header(context: dict[str, Any]) -> list[str]:
    fingerprint = context["data_fingerprint"]
    llm = context["llm"]
    track = context.get("track", "")
    trials = int(context.get("trials") or 1)
    lines = [
        "# " + ("NL2SQL outcome 评测报告" if track == TRACK_OUTCOME else "Agent behavior 诊断报告"),
        "",
        "## 运行上下文",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
        f'| 评测赛道 | `{track}`：{TRACK_LABELS.get(track, "未声明")} |',
        f'| 运行时间 | {context["generated_at"]} |',
        f'| 用例集 | `{context["cases_file"]}`（{context["case_count"]} 条） |',
        f'| 数据指纹 | `{(fingerprint.get("actual_checksum") or "")[:16]}` |',
        f'| 指纹一致 | {"是" if fingerprint.get("match") else "**否**"} |',
        f'| 模型 | `{llm["model"]}`（provider={llm["provider"]}） |',
        f'| 温度 / max_tokens | {llm["temperature"]} / {llm["max_tokens"]} |',
        f'| 链路 | {"、".join(context["pipelines"])} |',
        f'| 端到端口径 | {context["l4_mode"]} |',
        f'| 独立 trial 次数 | {trials}{"（跨 trial 不共享响应回放）" if trials > 1 else "（单次运行，只作功能烟测或配对消融）"} |',
        "",
    ]
    if track in TRACK_BOUNDARIES:
        lines += ["> **赛道边界**：" + TRACK_BOUNDARIES[track], ""]
    invalid = context.get("invalid_pipelines") or {}
    if invalid:
        threshold = context.get("llm_error_rate_threshold")
        lines += [
            "> ## ⚠️ 本轮结果无效",
            "> LLM 调用失败率超过阈值：所有指标（含 0%）都是「调用失败」而非「模型答错」，"
            "不得作为基线，也不得与历史报告对比。先排查密钥／额度／网关，再重跑。",
            "",
        ]
        for name, info in invalid.items():
            rate = "—" if info.get("rate") is None else f"{info['rate']:.1%}"
            limit = "—" if threshold is None else f"{threshold:.1%}"
            lines.append(f"> - 链路 `{name}`：失败率 {rate}（{info.get('count')}/{info.get('total')}），阈值 {limit}")
        lines.append("")
    if not fingerprint.get("match"):
        lines.append("> **警告：数据指纹与 `benchmark/data_fingerprint.json` 不一致，本次结果不可与历史报告横向对比。**")
        for item in fingerprint.get("changed_tables", [])[:20]:
            lines.append(f'> - `{item["table"]}`：{item["recorded_rows"]} → {item["actual_rows"]}')
        lines.append("")
    if context.get("underfilled_kinds"):
        lines.append("> **样本不足：以下档位未达目标条数，其指标不得用于结论性对比。**")
        for kind, info in context["underfilled_kinds"].items():
            lines.append(f'> - `{kind}`：{info["actual"]}/{info["target"]}')
        lines.append("")
    if context.get("excluded_cases"):
        lines.append("> 已按 build_gold 剔除清单排除的无效用例：")
        for case_id, reason in sorted(context["excluded_cases"].items()):
            lines.append(f"> - `{case_id}`：{reason}")
        lines.append("")
    return lines


def _metrics_tables(metrics: dict[str, Any]) -> list[str]:
    lines = ["## 分层 × 分档指标", ""]
    for pipeline, summary in metrics.items():
        lines += [f"### 链路 `{pipeline}`", ""]
        columns = ["档位", "条数"]
        for layer in LAYERS:
            columns += [f"{layer} 级联", f"{layer} 隔离"]
        lines.append("| " + " | ".join(columns) + " |")
        lines.append("| " + " | ".join(["---"] * len(columns)) + " |")

        buckets = [k for k in KINDS if k in summary] + ["__all__"]
        for bucket in buckets:
            entry = summary.get(bucket)
            if not entry:
                continue
            label = "**全集**" if bucket == "__all__" else _KIND_LABELS.get(bucket, bucket)
            row = [label, str(entry["count"])]
            for layer in LAYERS:
                row += [_accuracy(entry, f"{layer}_cascade"), _accuracy(entry, f"{layer}_isolated")]
            lines.append("| " + " | ".join(row) + " |")
        lines.append("")

        overall = summary.get("__all__", {})
        lines += [
            "诊断指标：",
            "",
            f'- L1 平均集合 F1：{_fmt(overall.get("L1_f1"))}',
            f'- L2 非空路径率：{_fmt(overall.get("L2_non_empty_path_rate"))}',
            f'- L2 角色正确率（诊断）：{_fmt(overall.get("L2_role_accuracy"))}',
            f'- reject 档拒答正确率：{_fmt(overall.get("reject_accuracy"))}',
            f'- 非 reject 档误拒率：{_fmt(overall.get("false_refusal_rate"))}',
            "",
        ]
    return lines


def _cost_table(metrics: dict[str, Any]) -> list[str]:
    lines = ["## 成本与效率", "", "| 链路 | 平均轮次 | 有效 token/query | 原始 token/query | P95 延迟(ms) |", "| --- | --- | --- | --- | --- |"]
    for pipeline, summary in metrics.items():
        cost = summary.get("cost") or {}
        lines.append(
            f'| `{pipeline}` | {_num(cost.get("avg_turns"))} | {_num(cost.get("avg_effective_tokens_per_query"), 1)} '
            f'| {_num(cost.get("avg_total_tokens_per_query"), 1)} | {_num(cost.get("p95_latency_ms"))} |'
        )
    lines.append("")
    for pipeline, summary in metrics.items():
        high = (summary.get("cost") or {}).get("high_turn_cases") or []
        if high:
            threshold = (summary.get("cost") or {}).get("high_turn_threshold")
            lines.append(f'`{pipeline}` 高轮次用例（> {threshold} 轮）：')
            lines.append("")
            for item in high:
                lines.append(f'- `{item["case_id"]}`：{item["turns"]} 轮')
            lines.append("")
    return lines


def _error_table(metrics: dict[str, Any], records: dict[str, list[dict[str, Any]]]) -> list[str]:
    lines = ["## badcase 归因", ""]
    for pipeline, summary in metrics.items():
        errors = summary.get("errors") or {}
        by_type = errors.get("by_type") or {}
        lines += [
            f"### 链路 `{pipeline}`（失败 {errors.get('total_failures', 0)} 条）",
            "",
            "| 错误类型 | 数量 | 占比 |",
            "| --- | --- | --- |",
        ]
        for name, info in sorted(by_type.items(), key=lambda kv: -kv[1]["count"]):
            lines.append(f'| {ERROR_TYPE_LABELS.get(name, name)} | {info["count"]} | {_fmt(info["ratio"])} |')
        lines.append("")

        failures = [r for r in records.get(pipeline, []) if r["error_type"]]
        if failures:
            lines += ["失败用例明细：", "", "| 用例 | 档位 | 最早出错层 | 错误类型 | 判定原因 |", "| --- | --- | --- | --- | --- |"]
            for record in failures:
                reason = (record["L4"].get("compare") or {}).get("reason", "")
                lines.append(
                    f'| `{record["case_id"]}` | {record["kind"]} | {record["earliest_failed_layer"] or "—"} '
                    f'| {ERROR_TYPE_LABELS.get(record["error_type"], record["error_type"])} | {reason or "—"} |'
                )
            lines.append("")
    return lines


def _contrast_section(metrics: dict[str, Any]) -> list[str]:
    def accuracy(pipeline: str, bucket: str) -> float | None:
        entry = (metrics.get(pipeline) or {}).get(bucket) or {}
        info = entry.get("L4_cascade")
        return info["accuracy"] if info else None

    lines = ["## 对照差值", ""]
    pairs = [
        ("本体增量价值（role_ambiguous 档）", "system", "naive_llm", "role_ambiguous"),
        ("本体增量价值（全集）", "system", "naive_llm", "__all__"),
        ("硬编码启发式贡献（role_ambiguous 档）", "system", "no_heuristics", "role_ambiguous"),
        ("硬编码启发式贡献（全集）", "system", "no_heuristics", "__all__"),
    ]
    lines += ["| 对比 | 左 | 右 | 差值 |", "| --- | --- | --- | --- |"]
    for label, left, right, bucket in pairs:
        a, b = accuracy(left, bucket), accuracy(right, bucket)
        delta = None if a is None or b is None else round(a - b, 4)
        lines.append(
            f"| {label} | `{left}` {_fmt(a)} | `{right}` {_fmt(b)} | "
            f'{"—" if delta is None else f"{delta:+.1%}"} |'
        )
    lines.append("")
    return lines


def _reliability_section(metrics: dict[str, Any], context: dict[str, Any]) -> list[str]:
    blocks = {name: summary["reliability"] for name, summary in metrics.items()
              if isinstance(summary, dict) and summary.get("reliability")}
    if not blocks:
        return []
    policy = context.get("reliability") or {}
    lines = [
        "## 独立采样可靠性",
        "",
        f"每个用例独立采样多次（跨 trial 不复用响应回放），先按用例聚合再对用例取平均；"
        f"区间是题目维度的 bootstrap 百分位区间（重采样 {policy.get('resamples')} 次，"
        f"置信度 {policy.get('confidence', 0.95):.0%}，固定种子 {policy.get('seed')}，可复现）。",
        "",
        "区间只反映题目数有限带来的抽样不确定性，不含模型版本、数据漂移或提示词改动等系统偏差。",
        "「分层 × 分档指标」一节固定取第 1 个 trial，用于与历史单次报告逐档比对；"
        "该表**不能**用来断言用户每次调用都稳定。",
        "",
    ]
    for pipeline, block in blocks.items():
        k = block["k"]
        names = list(block.get("metric_names") or [])
        lines += [f"### 链路 `{pipeline}`", "",
                  f"- 独立采样次数：{block['trials_observed']}；k = {k}"
                  f"（请求 k = {block['trials_requested']}）",
                  f"- 用例数：{block['cases']}", ""]
        if block.get("clamp_reason"):
            lines += [f"> **降级警告**：{block['clamp_reason']}", ""]
        if not names:
            continue
        header = ["分组", "题数"] + [f"{name}（95% 区间）" for name in names]
        lines.append("| " + " | ".join(header) + " |")
        lines.append("| " + " | ".join(["---"] * len(header)) + " |")
        groups = block.get("groups") or {}
        rows: list[tuple[str, dict[str, Any]]] = [("**全集**", groups.get("overall") or {})]
        rows += [(f"档位 {name}", group) for name, group in (groups.get("by_kind") or {}).items()]
        rows += [(SET_LABELS.get(name, name), group) for name, group in (groups.get("by_set") or {}).items()]
        for label, group in rows:
            if not group.get("count"):
                continue
            cells = [label, str(group["count"])]
            for name in names:
                interval = group.get(f"{name}_ci") or {}
                low, high = interval.get("low"), interval.get("high")
                span = "—" if low is None or high is None else f"[{low:.3f}, {high:.3f}]"
                cells.append(f"{_fmt(group.get(name))} {span}")
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    return lines


def _set_tables(metrics: dict[str, Any]) -> list[str]:
    present_by_pipeline = {
        pipeline: [name for name in SETS if f"{SET_BUCKET_PREFIX}{name}" in summary]
        for pipeline, summary in metrics.items() if isinstance(summary, dict)
    }
    present_by_pipeline = {p: names for p, names in present_by_pipeline.items() if names}
    if not present_by_pipeline:
        return []
    lines = [
        "## 按数据集生命周期集合分组",
        "",
        "capability / regression / production_challenge 必须分开看："
        "用一个总平均数会把 regression 集合的回退平均掉。",
        "",
    ]
    for pipeline, present in present_by_pipeline.items():
        summary = metrics[pipeline]
        lines += [f"### 链路 `{pipeline}`", "",
                  "| 集合 | 条数 | L1 级联 | L2 级联 | L3 级联 | L4 级联 | L4 隔离 "
                  "| reject 拒答率 | 非 reject 误拒率 |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for name in present:
            entry = summary[f"{SET_BUCKET_PREFIX}{name}"]
            row = [SET_LABELS.get(name, name), str(entry["count"])]
            row += [_accuracy(entry, f"{layer}_cascade") for layer in LAYERS]
            row += [_accuracy(entry, "L4_isolated"), _fmt(entry.get("reject_accuracy")),
                    _fmt(entry.get("false_refusal_rate"))]
            lines.append("| " + " | ".join(row) + " |")
        lines.append("")
        missing = [SET_LABELS.get(name, name) for name in SETS if name not in present]
        if missing:
            lines += [f"> 本链路无样本的集合：{'、'.join(missing)}。"
                      "缺失集合是「未覆盖」，不是「0 通过率」，不得据此判定回归门禁通过。", ""]
    return lines


def write_report(
    out_dir: Path,
    context: dict[str, Any],
    metrics: dict[str, Any],
    records: dict[str, list[dict[str, Any]]],
) -> None:
    # 赛道自洽性先于任何文件写入校验：不合法时不得留下半成品报告
    track = validate_track(
        str(context.get("track") or ""),
        list(context.get("pipelines") or []),
        str(context.get("l4_mode") or ""),
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "metrics.json").write_text(
        json.dumps({"track": track, "context": context, "metrics": metrics},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    with (out_dir / "predictions.jsonl").open("w", encoding="utf-8") as handle:
        for pipeline, items in records.items():
            for record in items:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    lines = _header(context)
    lines += _metrics_tables(metrics)
    lines += _reliability_section(metrics, context)
    lines += _set_tables(metrics)
    if track == TRACK_OUTCOME:
        lines += _contrast_section(metrics)
    lines += _cost_table(metrics)
    lines += _error_table(metrics, records)
    lines += [
        "## 局限",
        "",
        "- 数据为脚本灌注的演示数据，规模小、分布人造，只支撑功能正确性的**纵向**对比，不得外推为绝对水平。",
        "- gold SQL 为单人标注，靠「执行结果锚定」对冲偏置，未做标注一致性测量。",
        f'- 各档目标条数：{TARGET_COUNTS}；未达标档位已在上文标注「样本不足」。',
        "",
    ]
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
