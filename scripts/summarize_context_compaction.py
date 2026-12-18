"""Render the context policy A/B report without contacting any external service."""
import argparse
import json
from pathlib import Path
from statistics import mean, median


def render(report):
    runs = report["runs"]
    lines = ["# 上下文压缩策略 A/B 评测", "",
             f"模型：`{report['model']}`。开始：{report['started_at']}。",
             f"完成：{report.get('finished_at', '尚未完成')}。业务 gold 前后相同：{report.get('gold_unchanged', '待检查')}。", "",
             "## 方法与判定边界", "",
             f"- 每个场景每种策略独立采样 {report['trials']} 次，交替执行顺序；应用缓存、经验学习和模型降级关闭，模型服务端前缀缓存未控制。",
             "- 旧版恢复 12K 触发、保留最近两轮、早期工具结果前 200 字/参数前 120 字的策略；新版使用当前默认配置（容量未知，不压缩任务历史）。其余业务行为共用当前实现。",
             "- 业务题通过标准：最后生成的 SQL 在当前数据库执行，结果可投影为 gold 的完整结果集；没有把运行状态 success 当作答案正确。该标准不评价回答文字，也可能不认可由多个查询或 handle_data 合成的正确答案，需结合轨迹审核。",
             "- 合成长上下文是人为准备的四轮工具历史，关键值在前两轮返回的尾部；调用真实模型继续任务。只计续跑成本，不计构造历史的虚拟成本。它绕过生产入场处理、EvidenceMemory 和运行时重复调用提示，不是完整 AgentLoop，用于验证压缩机制，不代表生产场景发生比例。重复读取返回相同缓存记录，没有额外数据库读取。",
             "- 业务重复次数采用运行时 duplicate_call 事件；合成重复次数指重新读取已经给出的记录，两种指标分开解释。",
             "- 无真实写工具调用；评测不覆盖用户会话或应用配置。最初后端未启动的一批记录单独保留，不计入正式结果。",
             "- 样本量较小，不能根据平均延迟或 token 差异直接推断稳定收益；未触发压缩的业务对照不能证明压缩的因果效果。", ""]
    aggregate = {}
    for track, title in [("live_business", "真实业务题"), ("synthetic_live_continuation", "合成长上下文续跑")]:
        lines += [f"## {title}", "", "| 策略 | 通过 | 发生压缩的运行 | 总 token | 平均 token | 平均耗时 ms | 耗时中位数 ms | 总 LLM 调用 | 重复调用 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        aggregate[track] = {}
        for mode in ("old", "new"):
            rows = [r for r in runs if r["track"] == track and r["mode"] == mode]
            if not rows:
                continue
            stats = {"n": len(rows), "passed": sum(bool(r["outcome_pass"]) for r in rows),
                     "compacted_runs": sum(r["compactions"] > 0 for r in rows),
                     "total_tokens": sum(r["total_tokens"] for r in rows),
                     "mean_tokens": round(mean(r["total_tokens"] for r in rows), 1),
                     "mean_ms": round(mean(r["elapsed_ms"] for r in rows), 1),
                     "median_ms": median(r["elapsed_ms"] for r in rows),
                     "llm_calls": sum(r["llm_calls"] for r in rows),
                     "duplicate_calls": sum(r["duplicate_calls"] for r in rows),
                     "cache_hit_tokens": sum(r["cache_hit_tokens"] for r in rows)}
            aggregate[track][mode] = stats
            lines.append(f"| {mode} | {stats['passed']}/{stats['n']} | {stats['compacted_runs']} | {stats['total_tokens']} | {stats['mean_tokens']} | {stats['mean_ms']} | {stats['median_ms']} | {stats['llm_calls']} | {stats['duplicate_calls']} |")
        lines += ["", "| 场景 | trial | 策略 | 通过 | 压缩次数 | LLM 调用 | 重复调用 | token | 耗时 ms |", "|---|---:|---|---|---:|---:|---:|---:|---:|"]
        for row in [r for r in runs if r["track"] == track]:
            lines.append(f"| {row['case_id']} | {row['trial']} | {row['mode']} | {row['outcome_pass']} | {row['compactions']} | {row['llm_calls']} | {row['duplicate_calls']} | {row['total_tokens']} | {row['elapsed_ms']} |")
        lines.append("")
    lines += ["## 业务答案与判定", ""]
    for row in [r for r in runs if r["track"] == "live_business"]:
        lines += [f"### {row['case_id']} / trial {row['trial']} / {row['mode']}", "",
                  f"结果：{row['verdict']}。执行状态：{row['status']}。", "", row["answer"], ""]
    return "\n".join(lines), aggregate


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    report = json.loads(args.input.read_text(encoding="utf-8"))
    markdown, aggregate = render(report)
    review = args.input.with_suffix(".review.md")
    if review.exists():
        markdown = review.read_text(encoding="utf-8") + "\n\n---\n\n" + markdown
    args.input.with_suffix(".md").write_text(markdown, encoding="utf-8")
    args.input.with_suffix(".summary.json").write_text(json.dumps(aggregate, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(aggregate, ensure_ascii=False, indent=2))
