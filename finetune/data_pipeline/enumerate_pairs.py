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
