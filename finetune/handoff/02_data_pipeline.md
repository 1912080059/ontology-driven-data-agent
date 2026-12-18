# 02 数据管线脚本（3 个文件）

把下方 3 个代码块分别**原样完整**写入对应路径（UTF-8 编码）。

## 文件 1/3：`finetune/data_pipeline/enumerate_pairs.py`

```python
# -*- coding: utf-8 -*-
"""步骤1：枚举本体中所有合法实体组合（BFS 连通性验证）。

复用 ontology_backend/语义检索链路接口.py 的图构建与 BFS 逻辑，
对每一对对象类验证 max_hops 内是否存在路径，输出：
- finetune/data/pairs.jsonl  每行一个合法组合（含路径语义描述，供步骤2生成问法用）
- 终端统计摘要
"""
import json
import pathlib
from collections import deque
from itertools import combinations

ROOT = pathlib.Path(__file__).resolve().parents[2]
ONTOLOGY_PATH = ROOT / "ontology_backend" / "SupplyChain（供应链）.json"
OUT_PATH = ROOT / "finetune" / "data" / "pairs.jsonl"
MAX_HOPS = 8


def load_ontology():
    with open(ONTOLOGY_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def build_graph(ontology):
    """正向 + 反向边，与语义检索链路接口保持一致。"""
    graph = {}
    for rel in ontology["relation_types"]:
        src, dst, name = rel["source_object_type_id"], rel["target_object_type_id"], rel["name"]
        graph.setdefault(src, []).append((name, dst, "forward"))
        graph.setdefault(dst, []).append((name, src, "backward"))
    return graph


def bfs_shortest_path(graph, start_id, target_id, id_to_name, max_hops=MAX_HOPS):
    """返回 (节点名列表, 边描述列表) 或 None。"""
    q = deque([(start_id, [start_id], [])])
    visited = {start_id}
    while q:
        node, path_nodes, path_edges = q.popleft()
        if node == target_id:
            return [id_to_name[n] for n in path_nodes], path_edges
        if len(path_edges) >= max_hops:
            continue
        for rel_name, nxt, direction in graph.get(node, []):
            if nxt in visited:
                continue
            visited.add(nxt)
            edge_desc = {
                "relation": rel_name,
                "direction": direction,
                "from": id_to_name[node],
                "to": id_to_name[nxt],
            }
            q.append((nxt, path_nodes + [nxt], path_edges + [edge_desc]))
    return None


def main():
    ontology = load_ontology()
    objs = ontology["object_types"]
    name_to_id = {o["name"]: o["id"] for o in objs}
    id_to_name = {v: k for k, v in name_to_id.items()}
    props = {
        o["name"]: [
            {"field": p["name"], "comment": p.get("comment", "")}
            for p in o.get("data_properties", [])
        ]
        for o in objs
    }
    graph = build_graph(ontology)

    records = []

    # 单实体组合：直接查该对象类属性
    for name in name_to_id:
        records.append({
            "pair_id": f"single::{name}",
            "kind": "single",
            "entities": [name],
            "hops": 0,
            "path_nodes": [name],
            "path_edges": [],
            "properties": {name: props[name]},
        })

    # 双实体组合：BFS 验证连通性
    connected, disconnected = 0, []
    for a, b in combinations(sorted(name_to_id), 2):
        result = bfs_shortest_path(graph, name_to_id[a], name_to_id[b], id_to_name)
        if result is None:
            disconnected.append((a, b))
            continue
        path_nodes, path_edges = result
        connected += 1
        records.append({
            "pair_id": f"pair::{a}--{b}",
            "kind": "pair",
            "entities": [a, b],
            "hops": len(path_edges),
            "path_nodes": path_nodes,
            "path_edges": path_edges,
            "properties": {a: props[a], b: props[b]},
        })

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    pair_total = connected + len(disconnected)
    hop_dist = {}
    for r in records:
        if r["kind"] == "pair":
            hop_dist[r["hops"]] = hop_dist.get(r["hops"], 0) + 1

    print(f"对象类: {len(name_to_id)}")
    print(f"双实体组合: {pair_total} 其中连通 {connected}, 不连通 {len(disconnected)}")
    print(f"单实体组合: {len(name_to_id)}")
    print(f"合法组合总数: {connected + len(name_to_id)}")
    print(f"跳数分布: {dict(sorted(hop_dist.items()))}")
    if disconnected:
        print(f"不连通示例(前10): {disconnected[:10]}")
    print(f"已写入: {OUT_PATH}")


if __name__ == "__main__":
    main()
```

## 文件 2/3：`finetune/data_pipeline/template_expand.py`

```python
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
```

## 文件 3/3：`finetune/data_pipeline/build_dataset.py`

```python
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
```
