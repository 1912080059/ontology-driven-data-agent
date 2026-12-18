import json
import pathlib
import sys
from collections import deque
from fastapi import APIRouter
from pydantic import BaseModel
from typing import List, Optional

# 本模块会被单文件方式加载（单测的 spec_from_file_location），先保证同目录模块可导入
_BACKEND_DIR = str(pathlib.Path(__file__).resolve().parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)
from heuristics import Heuristics  # noqa: E402

# ===================== 路由初始化 =====================
router = APIRouter()

# ===================== 本体路径 =====================
ONTOLOGY_PATH = pathlib.Path(__file__).resolve().with_name("SupplyChain（供应链）.json")

ENTERPRISE_RELATION_ROLES = {
    "企业经营产品关系": "owner",
    # 法人是企业身份属性，不限定该企业在业务中的供应商/客户角色。
    "所在行业": "owner",
    "公司事件主体": "owner",
    "企业运营仓库": "owner",
    "企业关联风险事件": "owner",
    "企业发起询价": "owner",
    "企业编制预算": "owner",
    "合规评估检查企业": "owner",
    "企业制定连续性预案": "owner",
    "属于供应商": "supplier",
    "供应商绩效评价企业": "supplier",
    "批次来源供应商": "supplier",
    "供应合同签约供应商": "supplier",
    "报价来自供应商": "supplier",
    "供应商整改责任企业": "supplier",
    "供应商持有资质": "supplier",
    "应付账款对应供应商": "supplier",
    "风险事件责任供应商": "supplier",
    "属于企业客户": "customer",
    "客户提出需求": "customer",
    "退货客户": "customer",
    "客户提出投诉": "customer",
    "应收账款对应客户": "customer",
    "承运商企业主体": "carrier",
    "维护工单委托服务商": "service_provider",
    # 往来企业：进项/销项发票、收付款的对方企业（方向由业务单据决定，统一视为独立角色）
    "发票往来企业": "counterparty",
    "付款往来企业": "counterparty",
}

BOM_PRODUCT_RELATIONS = {
    "BOM明细使用物料",
    "包含",
    "物料清单对应产品",
}

def _star_center_score(edge_dirs: List[str]) -> int:
    """等长最短路径的确定性择优评分。

    对每个中间节点观察其两侧边的方向：
    - backward→forward：中间节点在两条边上都是 source（星型事实中心，同一单据多张外键），加分；
    - forward→backward：中间节点在两条边上都是 target（共享维度枢纽），扣分；
    - 其余方向组合不加分。
    评分越高越优先；同分时保留 BFS 先到达的路径，保证结果确定性。
    """
    score = 0
    for i in range(1, len(edge_dirs)):
        prev_dir, next_dir = edge_dirs[i - 1], edge_dirs[i]
        if prev_dir == "backward" and next_dir == "forward":
            score += 1
        elif prev_dir == "forward" and next_dir == "backward":
            score -= 1
    return score


PRODUCT_ATTRIBUTION_REQUIRED_RELATIONS = {
    frozenset({"物料", "产品"}): BOM_PRODUCT_RELATIONS,
    frozenset({"供应商资质", "产品"}): BOM_PRODUCT_RELATIONS,
    frozenset({"风险事件", "产品"}): BOM_PRODUCT_RELATIONS | {"风险事件影响物料"},
    frozenset({"停机事件", "产品"}): {
        "停机事件影响工单",
        "触发销售订单",
        "销售产品",
    },
    frozenset({"设备", "产品"}): {
        "生产报工使用设备",
        "生产报工反馈工单",
        "触发销售订单",
        "销售产品",
    },
}

# ===================== 分支（星型/树形）路径 =====================
def _branch_tree_candidates(graph, obj_name_to_id, obj_id_to_name, concepts,
                            required_relations, heur, max_hops):
    """以每个目标概念为候选 hub，BFS 求 hub→各目标最短路径并集树。

    返回候选列表，每项 {"hub": 概念名, "edges": [(src_id, dst_id, rel_name), ...]}。
    剪枝规则与线性检索一致：企业节点只作叶子、不在企业上切换角色；
    同一分支路径内不重复进入同一对象类型，避免成环。
    hub 按 concepts 原始顺序尝试，保证确定性择优。
    """
    target_set = set(concepts)
    candidates = []
    for hub_name in concepts:
        hub_id = obj_name_to_id[hub_name]
        # BFS：(当前节点, 已走节点 id 序列, 关系名, 方向, 进入角色)
        q = deque([(hub_id, [hub_id], [], [], None)])
        visited = {(hub_id, None)}
        reached = {}  # 目标 id -> (ids, rels, dirs)

        while q:
            cid, ids, rels, dirs, in_role = q.popleft()
            cname = obj_id_to_name.get(cid)
            if cname in target_set and cid not in reached:
                reached[cid] = (ids, rels, dirs)

            if len(rels) >= max_hops:
                continue

            # 企业只作叶子：不从企业节点继续中转（角色塌缩捷径）
            if heur.role_pruning and cname == "企业":
                continue

            for rel_name, nid, d in graph.get(cid, []):
                nname = obj_id_to_name.get(nid)
                if not nname:
                    continue

                # 进入企业时记录其业务角色，供序列化阶段按角色拆成独立实例
                out_role = None
                if heur.role_pruning and nname == "企业":
                    out_role = ENTERPRISE_RELATION_ROLES.get(rel_name)

                # 同一分支路径内不重复对象类型，避免绕环
                if nid in ids:
                    continue

                key = (nid, out_role)
                if key in visited:
                    continue
                visited.add(key)
                q.append((nid, ids + [nid], rels + [rel_name], dirs + [d], out_role))

        if len(reached) < len(target_set):
            continue

        # 并集树：每条父边只保留一次；方向按本体 source/target 记录
        tree_edges = {}
        for tid, (ids, rels, dirs) in reached.items():
            for i, rel in enumerate(rels):
                u, v = ids[i], ids[i + 1]
                if dirs[i] == "forward":
                    src, dst = u, v
                else:
                    src, dst = v, u
                tree_edges[(src, dst, rel)] = (src, dst, rel)

        if len(tree_edges) > max_hops:
            continue

        if not required_relations.issubset({rel for _, _, rel in tree_edges.values()}):
            continue

        candidates.append({"hub": hub_name, "edges": list(tree_edges.values())})

    return candidates


def _serialize_tree(tree_edges, graph, obj_id_to_name, obj_name_to_props, heur):
    """把并集树序列化为带分支的 path dict。

    - 树直径作为主路径；其余边进入 extra_joins；
    - 主路径节点在前，分支节点按层序确定性追加；
    - 企业按角色拆成独立实例：同一企业对象类被不同角色连入时不塌缩为一个节点；
    - 目标含「企业」时，在树叶子/端点上补出未使用角色的企业分支叶子（最多 2 个）。
    """
    edges = list(tree_edges)

    def _inst(nid, role):
        if obj_id_to_name.get(nid) == "企业":
            return ("e", nid, role)
        return ("o", nid)

    def _name(inst):
        return obj_id_to_name[inst[1]] if inst[0] == "o" else "企业"

    # 邻接表按实例建立；企业实例按进入角色区分
    adj = {}
    edge_instances = []  # (inst_src, inst_dst, rel, src_id, dst_id)
    for src, dst, rel in edges:
        role = ENTERPRISE_RELATION_ROLES.get(rel)
        si, di = _inst(src, role), _inst(dst, role)
        adj.setdefault(si, []).append((di, rel, "forward"))
        adj.setdefault(di, []).append((si, rel, "backward"))
        edge_instances.append((si, di, rel, src, dst))

    all_insts = sorted(adj.keys(), key=lambda x: (_name(x), str(x)))
    order = {n: i for i, n in enumerate(all_insts)}

    def _bfs_farthest(start):
        dist = {start: 0}
        parent = {start: None}
        q = deque([start])
        while q:
            c = q.popleft()
            for nb, _, _ in adj[c]:
                if nb not in dist:
                    dist[nb] = dist[c] + 1
                    parent[nb] = c
                    q.append(nb)
        far = max(dist, key=lambda x: (dist[x], -order[x]))
        path = []
        cur = far
        while cur is not None:
            path.append(cur)
            cur = parent[cur]
        return path[::-1]

    # 直径：两次 BFS，确定性按节点顺序打破平局
    first_end = _bfs_farthest(all_insts[0])[-1]
    main = _bfs_farthest(first_end)

    main_pairs = {(main[i], main[i + 1]) for i in range(len(main) - 1)}

    main_edges, main_dirs = [], []
    for i in range(len(main) - 1):
        u, v = main[i], main[i + 1]
        for si, di, rel, src, dst in edge_instances:
            if {si, di} == {u, v}:
                main_edges.append(rel)
                main_dirs.append("forward" if si == u and di == v else "backward")
                break

    extra_edges = [
        ei for ei in edge_instances
        if (ei[0], ei[1]) not in main_pairs and (ei[1], ei[0]) not in main_pairs
    ]

    # 节点顺序：主路径在前，其余实例按层序追加（覆盖可能的分立分支）
    nodes = list(main)
    seen = set(main)
    q = deque(main)
    while q:
        c = q.popleft()
        for nb, _, _ in adj[c]:
            if nb not in seen:
                seen.add(nb)
                nodes.append(nb)
                q.append(nb)
    for inst in all_insts:
        if inst not in seen:
            seen.add(inst)
            nodes.append(inst)

    idx = {n: i for i, n in enumerate(nodes)}

    extra_joins = []
    for si, di, rel, src, dst in extra_edges:
        i, j = idx[si], idx[di]
        extra_joins.append({
            "from": i,
            "to": j,
            "relation": rel,
            "direction": "forward" if si == nodes[i] and di == nodes[j] else "backward",
        })

    # ── 企业角色物化扩展到树：叶子/端点补未使用角色的企业分支叶子 ──
    used_roles = set()
    for inst in nodes:
        if _name(inst) != "企业":
            continue
        for _, rel, _ in adj[inst]:
            role = ENTERPRISE_RELATION_ROLES.get(rel)
            if role:
                used_roles.add(role)

    added = 0
    existing_rels = {rel for _, _, rel, _, _ in edge_instances}
    if heur.materialize_roles:
        for inst in list(nodes):
            if added >= 2:
                break
            if _name(inst) == "企业":
                continue
            if len(adj[inst]) != 1:
                continue
            nid = inst[1]
            ent_candidates = []
            for rel, ent_id, d in graph.get(nid, []):
                if obj_id_to_name.get(ent_id) != "企业" or rel not in ENTERPRISE_RELATION_ROLES:
                    continue
                role = ENTERPRISE_RELATION_ROLES[rel]
                if role in used_roles or rel in existing_rels:
                    continue
                ent_candidates.append((rel, ent_id, d, role))
            ent_candidates.sort(key=lambda x: x[0])
            for rel, ent_id, d, role in ent_candidates:
                if added >= 2:
                    break
                new_inst = ("e", ent_id, role)
                nodes.append(new_inst)
                new_idx = len(nodes) - 1
                idx[new_inst] = new_idx
                adj.setdefault(inst, []).append((new_inst, rel, d))
                adj.setdefault(new_inst, []).append(
                    (inst, rel, "backward" if d == "forward" else "forward")
                )
                extra_joins.append({
                    "from": idx[inst],
                    "to": new_idx,
                    "relation": rel,
                    "direction": d,
                })
                used_roles.add(role)
                existing_rels.add(rel)
                added += 1

    # 同名对象类按出现顺序编号（企业1/企业2），与 generate-sql 别名寻址一致
    names = [_name(n) for n in nodes]
    totals = {}
    for n in names:
        totals[n] = totals.get(n, 0) + 1
    seen_counts, labels = {}, []
    for n in names:
        seen_counts[n] = seen_counts.get(n, 0) + 1
        labels.append(f"{n}{seen_counts[n]}" if totals[n] > 1 else n)

    path_str = labels[0]
    for i in range(len(main) - 1):
        rel = main_edges[i]
        d = main_dirs[i]
        nxt = labels[i + 1]
        if d == "forward":
            path_str += f"→{rel}→{nxt}"
        else:
            path_str += f"←{rel}←{nxt}"

    branch_parts = []
    for ej in extra_joins:
        i, j = ej["from"], ej["to"]
        rel = ej["relation"]
        d = ej["direction"]
        if d == "forward":
            branch_parts.append(f"{labels[i]}→{rel}→{labels[j]}")
        else:
            branch_parts.append(f"{labels[j]}←{rel}←{labels[i]}")
    if branch_parts:
        path_str += "；分支：" + "；".join(branch_parts)

    hops = len(main_edges) + len(extra_joins)
    nodes_full = [
        {"name": n, "properties": obj_name_to_props.get(n, [])} for n in names
    ]

    result_path = {
        "nodes": nodes_full,
        "edges": main_edges,
        "edge_dirs": main_dirs,
        "hops": hops,
        "path": path_str,
    }
    if extra_joins:
        result_path["main_nodes"] = len(main)
        result_path["extra_joins"] = extra_joins
    return result_path


# ===================== 加载本体 =====================
with open(ONTOLOGY_PATH, "r", encoding="utf-8") as f:
    ONTOLOGY = json.load(f)

# ===================== 核心检索：覆盖所有输入节点的最短路径 =====================
def semantic_retrieval(
    ontology_json,
    concepts: List[str],
    max_hops: int = 8,
    heuristics=None
):
    # heuristics=None 即全开，输出与引入开关前逐字节一致；仅评测对照组会显式关闭
    heur = Heuristics.coerce(heuristics)

    # 构建映射
    obj_name_to_id = {}
    obj_name_to_props = {}
    for obj in ontology_json["object_types"]:
        name = obj["name"]
        obj_name_to_id[name] = obj["id"]
        props = [{"field": p["name"], "comment": p.get("comment", ""), "type": p.get("type", "")}
                 for p in obj.get("data_properties", [])]
        obj_name_to_props[name] = props

    # 检查节点是否存在
    for c in concepts:
        if c not in obj_name_to_id:
            return {"valid_paths": [], "total_found": 0, "input_concepts": concepts, "note": f"节点不存在：{c}"}

    target_set = set(concepts)
    required_relations = (
        PRODUCT_ATTRIBUTION_REQUIRED_RELATIONS.get(frozenset(target_set), set())
        if heur.required_relations
        else set()
    )

    # 构建图：正向 + 反向
    graph = {}
    for rel in ontology_json["relation_types"]:
        src_id = rel["source_object_type_id"]
        dst_id = rel["target_object_type_id"]
        rel_name = rel["name"]
        if src_id not in graph: graph[src_id] = []
        graph[src_id].append((rel_name, dst_id, "forward"))
        if dst_id not in graph: graph[dst_id] = []
        graph[dst_id].append((rel_name, src_id, "backward"))

    obj_id_to_name = {v: k for k, v in obj_name_to_id.items()}
    best_path = None
    min_total_hops = None
    best_score = None

    # 每个起点都尝试 BFS
    for start_name in concepts:
        start_id = obj_name_to_id[start_name]
        q = deque()
        q.append((start_id, [start_name], [], [], 0))
        visited = {}
        visited[(start_id, frozenset([start_name]), None, frozenset())] = 0

        while q:
            current_id, node_path, edge_names, edge_dirs, hop = q.popleft()
            current_nodeset = set(node_path) & target_set

            # 如果已经覆盖所有目标节点 → 记录最优路径
            if current_nodeset == target_set:
                if not required_relations.issubset(edge_names):
                    continue
                score = _star_center_score(edge_dirs)
                better = (
                    min_total_hops is None
                    or hop < min_total_hops
                    or (hop == min_total_hops and best_score is not None and score > best_score)
                )
                if better:
                    min_total_hops = hop
                    best_score = score
                    best_path = (node_path, edge_names, edge_dirs, hop)
                continue

            if hop >= max_hops:
                continue

            # 同一对象类只能作为路径终点：若当前节点的类型此前已在路径中出现，
            # 说明它是"中转再入"（例如把生产企业当中转再连到销售订单），
            # 禁止从这样的重复节点继续向外扩展，避免生产/客户角色塌缩成捷径
            if node_path.count(node_path[-1]) > 1:
                continue

            for rel_name, next_id, dir_type in graph.get(current_id, []):
                next_name = obj_id_to_name.get(next_id)
                if not next_name:
                    continue

                if heur.role_pruning and node_path[-1] == "企业" and edge_names:
                    incoming_role = ENTERPRISE_RELATION_ROLES.get(edge_names[-1])
                    outgoing_role = ENTERPRISE_RELATION_ROLES.get(rel_name)
                    if incoming_role and outgoing_role and incoming_role != outgoing_role:
                        continue

                new_node_path = node_path + [next_name]
                new_edge_names = edge_names + [rel_name]
                new_edge_dirs = edge_dirs + [dir_type]
                new_nodeset = frozenset(set(new_node_path) & target_set)
                next_role = (
                    ENTERPRISE_RELATION_ROLES.get(rel_name)
                    if heur.role_pruning and next_name == "企业"
                    else None
                )
                matched_required = frozenset(required_relations & set(new_edge_names))
                key = (next_id, new_nodeset, next_role, matched_required)

                if key in visited and visited[key] <= hop + 1:
                    continue
                visited[key] = hop + 1
                q.append((next_id, new_node_path, new_edge_names, new_edge_dirs, hop + 1))

    # ── 分支（星型/树形）路径候选：仅当树严格少于线性最优跳数、或线性无解时采用 ──
    tree_candidates = _branch_tree_candidates(
        graph, obj_name_to_id, obj_id_to_name, concepts,
        required_relations, heur, max_hops,
    )
    best_tree = None
    best_tree_hops = None
    for cand in tree_candidates:
        e = len(cand["edges"])
        if best_path is not None and e >= min_total_hops:
            continue
        if best_tree_hops is None or e < best_tree_hops:
            best_tree, best_tree_hops = cand, e

    if not best_path and best_tree is None:
        needs_decomposition = len(concepts) > 2
        return {
            "valid_paths": [],
            "total_found": 0,
            "input_concepts": concepts,
            "decomposition_required": needs_decomposition,
            "suggested_pairs": [[concepts[0], concept] for concept in concepts[1:]] if needs_decomposition else [],
            "note": (
                "无法用一条连续路径连通所有节点；请按 suggested_pairs 分别检索并汇总"
                if needs_decomposition else "无法连通所有节点"
            ),
        }

    if best_tree is not None:
        tree_path = _serialize_tree(
            best_tree["edges"], graph, obj_id_to_name, obj_name_to_props, heur
        )
        return {
            "valid_paths": [tree_path],
            "total_found": 1,
            "input_concepts": concepts,
            "note": "返回覆盖所有输入节点的最短分支路径",
        }

    # 格式化最优路径
    node_path, edge_names, edge_dirs, hop = best_path

    # ── 角色物化：产品→订单→客户 场景补足"客户企业"末跳 ──
    # 同一"企业"对象类既是生产商又是客户；当路径以"销售订单"结束、且"企业"已作为
    # 生产商出现（经 企业法人代表关系/企业经营产品关系 进入），而"企业"又是请求概念时，
    # 追加一跳「销售订单→属于企业客户→企业(客户)」，使 generate-sql 以独立别名
    # （企业1=生产商 / 企业2=客户）区分二者，避免把生产商当客户导致换人后查询为空。
    if heur.sales_order_tail_patch and "企业" in target_set and node_path and node_path[-1] == "销售订单" and node_path.count("企业") == 1:
        prod_idx = node_path.index("企业")
        entered_via = edge_names[prod_idx - 1] if prod_idx > 0 else None
        producer_rels = {"企业法人代表关系", "企业经营产品关系"}
        has_customer_edge = any(
            rel_name == "属于企业客户" and obj_id_to_name.get(nxt_id) == "企业" and d == "forward"
            for rel_name, nxt_id, d in graph.get(obj_name_to_id["销售订单"], [])
        )
        if entered_via in producer_rels and has_customer_edge:
            node_path = node_path + ["企业"]
            edge_names = edge_names + ["属于企业客户"]
            edge_dirs = edge_dirs + ["forward"]
            hop += 1

    # ── 企业角色物化：路径端点补出尚未覆盖的企业角色 ──
    # 同一"企业"对象类可同时是产品生产企业、采购/供应合同供应商、订单客户、承运商或服务商。
    # 只保留一个"企业"节点时，多重角色会被塌缩进同一别名，SQL 只能用裸外键冒充另一个角色。
    # 这里在路径首/尾补齐未覆盖的角色（独立 企业 节点），generate-sql 会按出现顺序
    # 以 企业1 / 企业2 区分它们。
    if heur.materialize_roles and "企业" in target_set and node_path.count("企业") >= 1:
        used_roles = set()
        for i, n in enumerate(node_path):
            if n != "企业":
                continue
            if i > 0 and node_path[i - 1] != "企业":
                role = ENTERPRISE_RELATION_ROLES.get(edge_names[i - 1])
                if role:
                    used_roles.add(role)
            if i < len(node_path) - 1 and node_path[i + 1] != "企业":
                role = ENTERPRISE_RELATION_ROLES.get(edge_names[i])
                if role:
                    used_roles.add(role)

        def _unused_enterprise_edges(node_name):
            if node_name == "企业":
                return []
            nid = obj_name_to_id.get(node_name)
            if nid is None:
                return []
            found, seen = [], set()
            for rel_name, nxt_id, d in graph.get(nid, []):
                if obj_id_to_name.get(nxt_id) != "企业" or rel_name not in ENTERPRISE_RELATION_ROLES:
                    continue
                role = ENTERPRISE_RELATION_ROLES[rel_name]
                if role in used_roles or rel_name in seen:
                    continue
                seen.add(rel_name)
                found.append((rel_name, d, role))
            return found

        head_candidates = _unused_enterprise_edges(node_path[0])
        if head_candidates:
            rel_name, d, role = head_candidates[0]
            node_path = ["企业"] + node_path
            edge_names = [rel_name] + edge_names
            edge_dirs = [("backward" if d == "forward" else "forward")] + edge_dirs
            used_roles.add(role)
            hop += 1

        tail_candidates = _unused_enterprise_edges(node_path[-1])
        if tail_candidates:
            rel_name, d, role = tail_candidates[0]
            node_path = node_path + ["企业"]
            edge_names = edge_names + [rel_name]
            edge_dirs = edge_dirs + [d]
            used_roles.add(role)
            hop += 1

    # 同名对象类按出现顺序编号展示（企业1、企业2），与 generate-sql 的别名寻址一致
    totals = {}
    for n in node_path:
        totals[n] = totals.get(n, 0) + 1
    seen_counts = {}
    labels = []
    for n in node_path:
        seen_counts[n] = seen_counts.get(n, 0) + 1
        labels.append(f"{n}{seen_counts[n]}" if totals[n] > 1 else n)

    path_str = labels[0]
    for i in range(len(edge_names)):
        rel = edge_names[i]
        d = edge_dirs[i]
        nxt = labels[i + 1]
        if d == "forward":
            path_str += f"→{rel}→{nxt}"
        else:
            path_str += f"←{rel}←{nxt}"

    # 中间节点也可作为关联查询的输出/筛选对象，省略属性会迫使模型
    # 额外检索。只返回当前路径的字段，Agent 再用句柄和字段索引精简。
    nodes_full = [{"name": n, "properties": obj_name_to_props.get(n, [])} for n in node_path]

    return {
        "valid_paths": [{
            "nodes": nodes_full,
            "edges": edge_names,
            "edge_dirs": edge_dirs,
            "hops": hop,
            "path": path_str
        }],
        "total_found": 1,
        "input_concepts": concepts,
        "note": "返回覆盖所有输入节点的最短路径"
    }

# ===================== 请求 =====================
class SemanticRequest(BaseModel):
    entities: List[str]
    heuristics: Optional[dict] = None

# ===================== API =====================
@router.post("/semantic-retrieval")
def api_semantic_retrieval(req: SemanticRequest):
    res = semantic_retrieval(ONTOLOGY, req.entities, heuristics=req.heuristics)
    return {"code": 200, "msg": "success", "data": res}
