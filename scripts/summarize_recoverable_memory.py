"""Summarize the paired memory benchmark without model-based grading."""
import json
from pathlib import Path
import sys

source = Path(sys.argv[1] if len(sys.argv) > 1 else "benchmark/reports/recoverable_memory_ab_20260927.json")
report = json.loads(source.read_text(encoding="utf-8"))
rows = report["results"]
stats = {}
for arm in ("before", "after"):
    selected = [r for r in rows if r["arm"] == arm]
    stats[arm] = {"runs": len(selected), "passes": sum(r["passed"] for r in selected),
                  **{k: sum(r[k] for r in selected) for k in ("total_tokens", "llm_calls", "tool_calls", "elapsed_ms", "duplicates")},
                  "external_attempts": sum(len(r["external_attempts"]) for r in selected)}
pairs = {}
for row in rows:
    pairs.setdefault((row["case"], row["repeat"]), {})[row["arm"]] = row
complete = [p for p in pairs.values() if "before" in p and "after" in p]
stats["pairs"] = {"count": len(complete),
                  "wins": sum(not p["before"]["passed"] and p["after"]["passed"] for p in complete),
                  "losses": sum(p["before"]["passed"] and not p["after"]["passed"] for p in complete)}
lines = ["# 可回查记忆 A/B 评测", "", f"模型：{report['model']}。真实模型 + 完整 Agent 循环 + 固定合成历史。", "",
         "基线是本次改动前的默认 extractive 策略，移除历史索引、回查工具及相应提示；不是早期固定 12K 压缩策略。",
         "两组相同的 1500 字摘要、问题和模型配置，第二次重复反转执行顺序。禁用经验和答案/计划缓存；禁止外部业务执行。",
         "答案按 JSON 字段与固定预期精确比较，不使用 LLM 裁判。", "",
         "| 指标 | 优化前 | 优化后 |", "|---|---:|---:|"]
for name, key in [("正确次数", "passes"), ("运行次数", "runs"), ("累计 tokens", "total_tokens"),
                  ("LLM 调用", "llm_calls"), ("工具调用", "tool_calls"), ("重复调用", "duplicates"),
                  ("外部工具尝试", "external_attempts"), ("累计耗时 ms", "elapsed_ms")]:
    lines.append(f"| {name} | {stats['before'][key]} | {stats['after'][key]} |")
lines += ["", "| 场景 | 优化前通过 | 优化后通过 |", "|---|---:|---:|"]
for case in report["cases"]:
    cells = []
    for arm in ("before", "after"):
        selected = [r for r in rows if r["case"] == case["id"] and r["arm"] == arm]
        cells.append(f"{sum(r['passed'] for r in selected)}/{len(selected)}")
    lines.append(f"| {case['id']} | {cells[0]} | {cells[1]} |")
lines += ["", f"配对由错变对：{stats['pairs']['wins']}；由对变错：{stats['pairs']['losses']}。", "",
          "## 解释边界", "",
          "- 样本集中包含摘要会遗漏的信息，测试恢复能力，不代表线上此类问题的发生频率。",
          "- 历史虽固定，模型是真实调用；每题仅两次重复，不能证明统计显著性或零退化。",
          "- 基线返回 null 也计未完成，但与编造答案不同；提升是找回信息，不代表基线产生幻觉。",
          "- 回查正确答案通常增加模型轮数、token 和耗时；不能把正确率提升表述为成本下降。",
          "- 未验证实时 SQL 正确率、生产流量整体收益或供应商计费金额。", ""]
source.with_suffix(".review.md").write_text("\n".join(lines), encoding="utf-8")
source.with_suffix(".summary.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(stats, ensure_ascii=False, indent=2))
