"""Compare full history with the optional short-summary/retrieval policy."""
import json
from pathlib import Path

path = Path("benchmark/reports/full_history_ab_20260927.json")
report = json.loads(path.read_text(encoding="utf-8"))
stats = {}
for arm in ("after", "full"):
    rows = [r for r in report["results"] if r["arm"] == arm]
    stats[arm] = {"runs": len(rows), "passed": sum(r["passed"] for r in rows),
                  **{key: sum(r[key] for r in rows) for key in ("total_tokens", "llm_calls", "tool_calls", "elapsed_ms", "duplicates")}}
lines = ["# 完整历史与短摘要回查对照", "", f"模型：{report['model']}。6 类固定合成历史场景，每类两次，第二次反转运行顺序。",
         "真实模型、完整 Agent 循环，关闭经验/答案缓存，禁止外部业务数据操作。相同当前系统提示及工具执行保护，仅记忆策略不同。",
         "after 为 1500 字摘要 + 历史索引 + recall_history；full 为完整历史，无额外索引/回查工具。", "",
         "| 指标 | 短摘要 + 回查 | 完整历史 |", "|---|---:|---:|"]
for key in ("runs", "passed", "total_tokens", "llm_calls", "tool_calls", "elapsed_ms", "duplicates"):
    lines.append(f"| {key} | {stats['after'][key]} | {stats['full'][key]} |")
lines += ["", "| 场景 | 短摘要 + 回查 | 完整历史 |", "|---|---:|---:|"]
for case in report["cases"]:
    values = []
    for arm in ("after", "full"):
        rows = [r for r in report["results"] if r["arm"] == arm and r["case"] == case["id"]]
        values.append(f"{sum(r['passed'] for r in rows)}/{len(rows)}")
    lines.append(f"| {case['id']} | {values[0]} | {values[1]} |")
lines += ["", "## 边界", "", "这组上下文均能放入部署窗口，验证的是避免过早摘要的收益，不能外推到无限增长的长会话。",
          "未验证生产 SQL 正确率，也不将累计 token 等同计费金额。真实长会话仍需配置实际窗口容量；容量不足时只做保守精简，当前没有自动切分续跑。", ""]
path.with_suffix(".review.md").write_text("\n".join(lines), encoding="utf-8")
path.with_suffix(".summary.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(stats, ensure_ascii=False, indent=2))
