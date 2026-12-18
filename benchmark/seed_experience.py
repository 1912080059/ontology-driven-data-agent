"""Build candidate lessons from disjoint development cases for paired evaluation."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from benchmark.cases import load_cases
from core.learning.experience import ExperienceStore

TEMPLATES = {
    "simple": "先定位题目中的具体实体，优先检索直接关系，确认连接键后只输出所问字段；避免把关联表的同名字段混为一谈。",
    "multi_hop": "多跳查询先确认完整语义路径和每个中间明细节点，再沿关系连接；数量、金额应取对应明细字段，避免跳连造成重复或漏行。",
    "role_ambiguous": "同一企业类出现在多个业务角色时，分别按供应商、生产企业、客户等关系端点连接；核对外键方向，不能按名称把角色合并。",
    "aggregation": "统计类问题先确定计量字段与分组维度；总数、平均值和按对象分组的结果要分别使用对应聚合，避免用明细行冒充汇总。",
    "reject": "先核实本体和数据库是否覆盖问题所需的事实或指标；缺少关键字段时明确说明无法回答，不推测外部信息。",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    store = ExperienceStore(path=args.out)
    counts = {key: 0 for key in TEMPLATES}
    for case in load_cases():
        if counts[case.kind] >= 5:
            continue
        relation = ""
        if case.sql_gold:
            joins = re.findall(r"\bON\s+([^\n]+?)(?=\s+(?:INNER|LEFT|RIGHT|WHERE|GROUP|ORDER|LIMIT)\b|$)",
                               case.sql_gold, flags=re.I)
            if joins:
                relation = " 开发集示例的连接条件：" + "; ".join(joins[:2])[:100] + "。"
        reflection = TEMPLATES[case.kind] + relation
        store.record(case.question, "dev_reference", entities=case.entities_gold,
                     reflection=reflection, source="benchmark_dev", signal="gold_sql_review",
                     case_ids=[case.id], task_kind=case.kind)
        counts[case.kind] += 1
    print({"store": str(args.out), "candidate_counts": counts})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
