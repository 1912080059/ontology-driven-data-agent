# -*- coding: utf-8 -*-
"""为 `benchmark/cases.jsonl` 打数据集生命周期标签（`set` 字段）。

打标规则（可复现、可重跑、只用仓库内已有证据）：

- `regression`：该用例在 `benchmark/reports/_pilot*/predictions.jsonl` 中，于 `system`
  链路上的历史 L4 判定**全部通过**，且至少有一条历史记录。对应"已稳定解决的 P0/P1 任务"。
- `capability`：其余全部——历史存在失败记录，或从未在历史 pilot 中运行过。对应
  "包含当前失败和困难任务，允许低通过率"。
- `production_challenge`：本脚本**不产出**该标签。当前仓库没有脱敏线上 trace 回流，
  保持空集是诚实的结果；该类目的 schema 与校验已就绪（见 `benchmark/cases.py` 的
  `SETS` 与 `source` / `first_seen_version`），留给未来回流使用。

这是**初始分组**，依据是有限的 30 条历史 pilot，不是全量运行结果；人工复核后可以
直接改 `cases.jsonl` 里的 `set` 值，本脚本只提供可复现的起点。

用法（项目根目录）：

    python scripts/label_case_sets.py --dry-run   # 只打印分布与判定依据
    python scripts/label_case_sets.py             # 就地写回 benchmark/cases.jsonl
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES_PATH = ROOT / "benchmark" / "cases.jsonl"
REPORTS_GLOB = str(ROOT / "benchmark" / "reports" / "_pilot*" / "predictions.jsonl")

# 写回时的键顺序，让 diff 保持稳定可读
FIELD_ORDER = (
    "id", "kind", "question", "entities_gold", "sql_gold", "note", "set",
    "path_gold", "role_pair", "tags", "source", "first_seen_version",
)


def system_l4_history() -> dict[str, list[int]]:
    """汇总 `system` 链路的历史 L4 通过情况：case_id -> [passed, total]。"""
    history: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for path in glob.glob(REPORTS_GLOB):
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            # 只取本体链路：naive_llm 没有分层，不应参与"已稳定解决"的判定
            if record.get("pipeline") != "system":
                continue
            entry = history[record["case_id"]]
            entry[1] += 1
            if (record.get("L4") or {}).get("pass"):
                entry[0] += 1
    return history


def label(history: dict[str, list[int]]) -> tuple[list[dict], dict[str, int], list[str]]:
    rows: list[dict] = []
    stats: dict[str, int] = collections.Counter()
    promoted: list[str] = []
    for line in CASES_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        passed, total = history.get(record["id"], [0, 0])
        name = "regression" if total and passed == total else "capability"
        record["set"] = name
        stats[name] += 1
        if name == "regression":
            promoted.append(f"{record['id']} (system L4 {passed}/{total})")
        rows.append(record)
    return rows, stats, promoted


def main() -> int:
    parser = argparse.ArgumentParser(description="为 cases.jsonl 打 set 标签")
    parser.add_argument("--dry-run", action="store_true", help="只打印，不写回")
    args = parser.parse_args()

    rows, stats, promoted = label(system_l4_history())
    print(f"用例总数：{len(rows)}")
    for name in ("capability", "regression", "production_challenge"):
        print(f"  {name}: {stats.get(name, 0)}")
    print("\nregression 判定依据（system 链路历史 L4 全通过）：")
    for item in promoted:
        print(f"  - {item}")
    print("\nproduction_challenge：0（无脱敏线上 trace 回流，保持空集）")

    if args.dry_run:
        print("\n--dry-run：未写回 cases.jsonl")
        return 0

    payload = "\n".join(
        json.dumps({key: row[key] for key in FIELD_ORDER if key in row}, ensure_ascii=False)
        for row in rows
    )
    CASES_PATH.write_text(payload + "\n", encoding="utf-8")
    print(f"\n已写回 {CASES_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
