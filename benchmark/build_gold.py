# -*- coding: utf-8 -*-
"""生成 gold 结果集快照。

对每条非 `reject` 用例执行 `sql_gold`，把结果集落盘到 `benchmark/gold_results/<id>.json`。
执行报错或返回空结果集的用例判为**无效**并列入剔除清单——空结果集充当 gold 会让
"预测也返回空"假通过。

用法（项目根目录）：
    python -m benchmark.build_gold
    python -m benchmark.build_gold --only simple_001 simple_002
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from benchmark.cases import CASES_PATH, Case, CaseValidationError, load_cases
from benchmark.resultset import is_order_sensitive, snapshot
from benchmark.sql_exec import NotSelectOnly, assert_select_only, run_query

GOLD_DIR = Path(__file__).resolve().with_name("gold_results")
EXCLUDED_PATH = GOLD_DIR / "_excluded.json"


def gold_path(case_id: str) -> Path:
    return GOLD_DIR / f"{case_id}.json"


def load_gold(case_id: str) -> dict | None:
    path = gold_path(case_id)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def load_excluded() -> dict[str, str]:
    if not EXCLUDED_PATH.is_file():
        return {}
    payload = json.loads(EXCLUDED_PATH.read_text(encoding="utf-8"))
    return {item["id"]: item["reason"] for item in payload.get("excluded", [])}


def build_one(case: Case) -> dict:
    """执行单条用例的 gold SQL，返回快照或剔除原因。"""
    try:
        checked = assert_select_only(case.sql_gold)
    except NotSelectOnly as exc:
        return {"ok": False, "reason": f"gold SQL 未通过只读校验：{exc}"}

    try:
        raw = run_query(checked)
    except Exception as exc:  # noqa: BLE001 - 任何执行失败都应剔除并记录原因
        return {"ok": False, "reason": f"gold SQL 执行失败：{type(exc).__name__}: {exc}"}

    result = snapshot(raw["columns"], raw["rows"])
    if result["row_count"] == 0:
        return {"ok": False, "reason": "gold SQL 返回空结果集"}

    return {
        "ok": True,
        "payload": {
            "case_id": case.id,
            "kind": case.kind,
            "sql_gold": checked,
            "order_sensitive": is_order_sensitive(checked),
            **result,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 gold 结果集快照")
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--only", nargs="*", default=None, help="只处理指定 id")
    args = parser.parse_args()

    try:
        cases = load_cases(args.cases)
    except CaseValidationError as exc:
        print(exc)
        return 1

    if args.only:
        wanted = set(args.only)
        cases = [c for c in cases if c.id in wanted]

    GOLD_DIR.mkdir(parents=True, exist_ok=True)

    built, skipped, excluded = 0, 0, []
    for case in cases:
        if case.is_reject:
            skipped += 1
            continue
        outcome = build_one(case)
        if not outcome["ok"]:
            excluded.append({"id": case.id, "kind": case.kind, "reason": outcome["reason"]})
            gold_path(case.id).unlink(missing_ok=True)
            continue
        gold_path(case.id).write_text(
            json.dumps(outcome["payload"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        built += 1

    EXCLUDED_PATH.write_text(
        json.dumps({"excluded": excluded}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(f"gold 快照：生成 {built} 条，reject 档跳过 {skipped} 条，剔除 {len(excluded)} 条")
    for item in excluded:
        print(f"  剔除 {item['id']}（{item['kind']}）：{item['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
