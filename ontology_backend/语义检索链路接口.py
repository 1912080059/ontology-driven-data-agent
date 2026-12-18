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
                if min_total_hops is None or hop < min_total_hops:
                    min_total_hops = hop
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

    if not best_path:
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
