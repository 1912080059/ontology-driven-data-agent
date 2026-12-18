# -*- coding: utf-8 -*-
"""步骤3：清洗 → 去重 → 防泄漏切分 → 转训练格式。

输入:  finetune/data/raw_samples.jsonl  (synthesize.py 产物)
输出:  finetune/data/train.jsonl        (chat messages 格式, 直接喂 trl SFTTrainer)
       finetune/data/val.jsonl
       finetune/data/test_seen.jsonl    (见过的组合 × 新问法 —— 主指标)
       finetune/data/test_unseen.jsonl  (完全留出的组合 —— 考察组合泛化)
       finetune/data/dataset_stats.json

防泄漏设计:
- unseen 组合: 随机留出 UNSEEN_PAIRS 个双实体组合, 其全部问法只进 test_unseen
- seen 组合: 其余组合的问法按 88/6/6 切 train/val/test_seen, 同一问题绝不跨集合
"""
import json
import pathlib
import random
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "finetune" / "data"
RAW_GLOB = "raw_samples*.jsonl"   # 支持多批次文件: raw_samples.jsonl, raw_samples_batch02.jsonl ...

SEED = 42
UNSEEN_PAIRS = 20          # 留出组合数
SPLIT_RATIO = (0.88, 0.06, 0.06)  # train / val / test_seen

# 微调后的系统提示词：不再需要塞 30 个实体清单 —— 这就是 token 节省的来源
SYSTEM_PROMPT = (
    "你是供应链本体实体识别器。给定用户问题，输出查询所需的本体对象类最小集合"
    "（只含起点和终点实体，不含中间实体），严格 JSON 数组格式。"
    "若问题核心概念不在本体内，输出 []。"
)


def normalize_question(q: str) -> str:
    """去重用的规范化键：去空白与常见标点差异。"""
    return "".join(q.split()).rstrip("?？。.!！")


def to_chat(sample: dict) -> dict:
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": sample["question"]},
            {"role": "assistant", "content": json.dumps(sorted(sample["entities"]), ensure_ascii=False)},
        ],
        "pair_id": sample["pair_id"],
        "style": sample.get("style", "unknown"),
        "source": sample.get("source", "unknown"),
    }


def main():
    rng = random.Random(SEED)

    # 1) 加载 + 清洗 + 去重（glob 扫描所有批次文件）
    raw_files = sorted(DATA_DIR.glob(RAW_GLOB))
    print(f"输入文件: {[p.name for p in raw_files]}")
    samples, seen_keys = [], set()
    n_raw = n_dup = n_bad = 0
    for line in (l for p in raw_files for l in open(p, encoding="utf-8")):
        n_raw += 1
        try:
            s = json.loads(line)
        except json.JSONDecodeError:
            n_bad += 1
            continue
        q = (s.get("question") or "").strip()
        if not (4 <= len(q) <= 120) or not isinstance(s.get("entities"), list):
            n_bad += 1
            continue
        key = normalize_question(q)
        if key in seen_keys:
            n_dup += 1
            continue
        seen_keys.add(key)
        s["question"] = q
        samples.append(s)

    # 2) 选出 unseen 组合（只从双实体核心组合里选）
    pair_ids = sorted({s["pair_id"] for s in samples if s["pair_id"].startswith("pair::")})
    unseen_ids = set(rng.sample(pair_ids, min(UNSEEN_PAIRS, len(pair_ids))))

    test_unseen = [s for s in samples if s["pair_id"] in unseen_ids]
    remaining = [s for s in samples if s["pair_id"] not in unseen_ids]

    # 3) 其余按比例随机切分
    rng.shuffle(remaining)
    n = len(remaining)
    n_train = int(n * SPLIT_RATIO[0])
    n_val = int(n * SPLIT_RATIO[1])
    splits = {
        "train": remaining[:n_train],
        "val": remaining[n_train:n_train + n_val],
        "test_seen": remaining[n_train + n_val:],
        "test_unseen": test_unseen,
    }

    # 4) 写出
    stats = {"raw": n_raw, "bad": n_bad, "dup": n_dup, "kept": len(samples),
             "unseen_pair_ids": sorted(unseen_ids)}
    for name, rows in splits.items():
        path = DATA_DIR / f"{name}.jsonl"
        with open(path, "w", encoding="utf-8") as f:
            for s in rows:
                f.write(json.dumps(to_chat(s), ensure_ascii=False) + "\n")
        src_dist = Counter(s.get("source", "?") for s in rows)
        stats[name] = {"count": len(rows), "sources": dict(src_dist)}
        print(f"{name:<12} {len(rows):>6} 条  {dict(src_dist)}")

    with open(DATA_DIR / "dataset_stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    print(f"\n清洗: raw={n_raw} bad={n_bad} dup={n_dup} kept={len(samples)}")
    print(f"统计已写入 {DATA_DIR / 'dataset_stats.json'}")


if __name__ == "__main__":
    main()
