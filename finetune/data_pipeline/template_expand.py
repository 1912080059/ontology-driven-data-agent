# -*- coding: utf-8 -*-
"""步骤2b：模板扩充 —— 零 API 覆盖全部 463 组合的基础问法。

分工:
- 本脚本(模板): 保证 463 组合全覆盖, 每组合 5~6 条结构化问法 → ~2500 条
- 手写(claude_direct): 提供模板做不出的多样性 —— 口语/隐式/条件/拒识/角色易混

输出: finetune/data/raw_samples_template.jsonl
build_dataset.py 会 glob 合并两者并按问题文本去重。
"""
import json
import pathlib
import random

ROOT = pathlib.Path(__file__).resolve().parents[2]
PAIRS_PATH = ROOT / "finetune" / "data" / "pairs.jsonl"
OUT_PATH = ROOT / "finetune" / "data" / "raw_samples_template.jsonl"

SEED = 42

# 双实体模板池: (模板, style)。{A}/{B} 为实体规范名。
PAIR_TEMPLATES = [
    ("查询{A}对应的{B}信息", "formal"),
    ("列出每个{A}关联的{B}", "formal"),
    ("查询{A}与{B}之间的对应关系", "formal"),
    ("统计各{A}涉及的{B}数量", "formal"),
    ("列出{A}及其相关的{B}明细", "formal"),
    ("帮我看看{A}相关的{B}", "colloquial"),
    ("{A}对应的{B}都有哪些", "colloquial"),
    ("查一下每个{A}都关联了哪些{B}", "colloquial"),
    ("每个{A}下面挂了多少{B}", "colloquial"),
    ("帮我把{A}和{B}的关联情况拉出来", "colloquial"),
    ("关联{B}数量最多的{A}是哪个", "conditional"),
    ("没有关联任何{B}的{A}有哪些", "conditional"),
    ("按{A}分组统计{B}的分布情况", "conditional"),
]

# 单实体模板池
SINGLE_TEMPLATES = [
    ("查询所有{A}", "formal"),
    ("列出全部{A}信息", "formal"),
    ("{A}一共有多少条记录", "colloquial"),
    ("把{A}的明细都拉出来看看", "colloquial"),
    ("最新的{A}数据有哪些", "conditional"),
]

PAIR_PER_COMBO = 6
SINGLE_PER_COMBO = 4


def main():
    rng = random.Random(SEED)
    rows_out = []

    for line in open(PAIRS_PATH, encoding="utf-8"):
        r = json.loads(line)
        ents = r["entities"]
        if r["kind"] == "pair":
            a, b = ents
            picked = rng.sample(PAIR_TEMPLATES, PAIR_PER_COMBO)
            # 一半问法交换 A/B 方向, 避免模型学到位置偏置
            for i, (tpl, style) in enumerate(picked):
                x, y = (a, b) if i % 2 == 0 else (b, a)
                rows_out.append({
                    "question": tpl.format(A=x, B=y),
                    "entities": ents,
                    "pair_id": r["pair_id"],
                    "style": f"template_{style}",
                    "source": "template",
                })
        else:
            a = ents[0]
            for tpl, style in rng.sample(SINGLE_TEMPLATES, SINGLE_PER_COMBO):
                rows_out.append({
                    "question": tpl.format(A=a),
                    "entities": ents,
                    "pair_id": r["pair_id"],
                    "style": f"template_{style}",
                    "source": "template",
                })

    with open(OUT_PATH, "w", encoding="utf-8") as f:
        for row in rows_out:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"模板扩充完成: {len(rows_out)} 条 → {OUT_PATH.name}")


if __name__ == "__main__":
    main()
