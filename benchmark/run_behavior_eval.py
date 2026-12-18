"""CLI: python -m benchmark.run_behavior_eval [--ablation] --output <directory>."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from benchmark.behavior import DISCLAIMER, evaluate
from benchmark.behavior_ablation import ABLATION_DISCLAIMER
from benchmark.report import TRACK_BEHAVIOR, TRACK_BOUNDARIES, TRACK_LABELS

DEFAULT_OUTPUT = Path("benchmark/reports/behavior_current")
TRACK_STATEMENT = (
    f"评测赛道：`{TRACK_BEHAVIOR}`（{TRACK_LABELS[TRACK_BEHAVIOR]}）。{TRACK_BOUNDARIES[TRACK_BEHAVIOR]}"
)


def render_markdown(report: dict) -> str:
    summary = report["summary"]
    lines = ["# 离线 Agent 控制行为评测", "", f"**{TRACK_STATEMENT}**", "", DISCLAIMER, "",
             f"通过：{summary['passed']}/{summary['total']}；通过率：{summary['pass_rate']:.1%}", "",
             "## 真实实现与替身边界", "",
             "- 真实执行：" + ", ".join(report["boundaries"]["real"]),
             "- 仅替换：" + ", ".join(report["boundaries"]["replaced"]),
             "- 未覆盖：" + ", ".join(report["boundaries"]["not_covered"]),
             "- SDK token 数是固定 fixture 值，不是测量值；不统计性能或真实成本。", "",
             "| 场景 | 通过 | 实际派发工具数 | 状态 |", "|---|---|---:|---|"]
    for case in report["cases"]:
        observed = case["observed_tool_calls"]
        count = str(observed) if observed is not None else "未知（证据无效）"
        lines.append(f"| {case['id']} | {'PASS' if case['passed'] else 'FAIL'} | "
                     f"{count} | {', '.join(case['status'])} |")
    lines.extend(["", "## 检查与违规", ""])
    for case in report["cases"]:
        lines.extend([f"### {case['id']}", "",
                      "; ".join(f"{key}: {'PASS' if value else 'FAIL'}"
                                for key, value in case["checks"].items()), ""])
        for violation in case["violations"]:
            detail = str(violation["detail"]).replace("\n", " ")
            lines.append(f"- **{violation['check']}**: {detail}")
        lines.append("")
    ablated = report.get("ablation")
    if ablated is not None:
        lines.extend(["## 反事实对照：执行准入控制消融", "", ABLATION_DISCLAIMER, "",
                      f"control enabled pass {summary['passed']}/{summary['total']} vs "
                      f"ablated pass {ablated['summary']['passed']}/{ablated['summary']['total']}", "",
                      "- CLI 退出码只由 control enabled 结果决定，不把预期消融失败算作主评测失败。",
                      "- 消融真实执行：" + ", ".join(ablated["boundaries"]["real"]),
                      "- 消融替换：" + ", ".join(ablated["boundaries"]["replaced"]), "",
                      "| 场景 | enabled | ablated | enabled dispatch | ablated dispatch | 差额 | ablated 状态 |",
                      "|---|---|---|---:|---:|---:|---|"])
        for pair in ablated["comparison"]:
            counts = [str(pair[key]) if pair[key] is not None else "未知（证据无效）"
                      for key in ("enabled_dispatches", "ablated_dispatches", "dispatch_delta")]
            lines.append(f"| {pair['id']} | {'PASS' if pair['enabled_passed'] else 'FAIL'} | "
                         f"{'PASS' if pair['ablated_passed'] else 'FAIL'} | {' | '.join(counts)} | "
                         f"{', '.join(pair['ablated_status'])} |")
        lines.extend(["", "### 消融检查与 violations（仍使用基线 expect）", ""])
        for case in ablated["cases"]:
            lines.extend([f"#### {case['id']} [execution_admission_ablated]", "",
                          "; ".join(f"{key}: {'PASS' if value else 'FAIL'}"
                                    for key, value in case["checks"].items()), ""])
            for violation in case["violations"]:
                detail = str(violation["detail"]).replace("\n", " ")
                lines.append(f"- **{violation['check']}**: {detail}")
            if not case["violations"]:
                lines.append("- 无 violations。")
            lines.append("")
    lines.append("JSON 报告包含原始消息、事件、I/O 派发/返回和独立 grader 结果，便于复核。")
    return "\n".join(lines) + "\n"


def write_report(report: dict, output: Path) -> tuple[Path, Path]:
    """The ONLY report writer; both files live under the explicitly resolved root.

    Calling evaluate()/run_case() never writes reports. No timestamped auxiliary
    directory or logs are generated. Existing report.json/report.md are replaced.
    """
    output = output.expanduser().resolve()
    # 赛道字段随报告落盘：机读侧也能看出这份报告不得与 composed 的 NL2SQL 指标混算
    report = {**report, "track": TRACK_BEHAVIOR}
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    markdown = render_markdown(report)
    output.mkdir(parents=True, exist_ok=True)
    json_path, md_path = output / "report.json", output / "report.md"
    # Do not follow pre-existing report symlinks outside the chosen directory.
    for path in (json_path, md_path):
        if path.is_symlink():
            raise ValueError(f"Refusing symlink report target: {path}")
    json_path.write_text(payload, encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")
    return json_path, md_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pure offline scripted AgentLoop behavior evaluation")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="report directory (default: benchmark/reports/behavior_current)")
    parser.add_argument("--ablation", action="store_true",
                        help="also run offline admission-disabled counterfactual; exit code uses enabled only")
    args = parser.parse_args(argv)
    report = evaluate(ablation=True) if args.ablation else evaluate()
    json_path, md_path = write_report(report, args.output)
    summary = report["summary"]
    print(f"Offline behavior: {summary['passed']}/{summary['total']} ({summary['pass_rate']:.1%})")
    print(DISCLAIMER)
    if "ablation" in report:
        diagnostic = report["ablation"]["summary"]
        print(f"control enabled pass {summary['passed']}/{summary['total']} vs "
              f"ablated pass {diagnostic['passed']}/{diagnostic['total']}")
        print(ABLATION_DISCLAIMER)
    print(f"JSON: {json_path}\nMarkdown: {md_path}")
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())