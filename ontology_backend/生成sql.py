import difflib
import json
import os
import re
import sys
from fastapi import APIRouter
from pydantic import BaseModel
from typing import Any, Dict, List, Optional

# 本模块会被单文件方式加载（单测的 spec_from_file_location），先保证同目录模块可导入
_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)
from heuristics import Heuristics  # noqa: E402

router = APIRouter()

# ===================== 加载本体：实体 + 关系映射 =====================
def load_ontology(path: str):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # 实体中文名 => 表名 / ID
    name2table = {}
    name2id = {}
    for obj in data["object_types"]:
        name2table[obj["name"]] = obj["data_source"]["name"]
        name2id[obj["name"]] = obj["id"]

    entity_fields = {}
    for obj in data["object_types"]:
        entity_fields[obj["name"]] = {
            prop["name"] for prop in obj.get("data_properties", [])
        }

    # 关系：(源ID, 目标ID) => 字段映射与连接语义
    rel_map = {}
    for rel in data["relation_types"]:
        sid = rel["source_object_type_id"]
        tid = rel["target_object_type_id"]
        rule = rel["mapping_rules"][0]
        s_field = rule["source_property"]["name"]
        t_field = rule["target_property"]["name"]
        rel_map[(sid, tid)] = {
            "source_field": s_field,
            "target_field": t_field,
            "optional_target": bool(rel.get("optional_target", False)),
        }

    return name2table, name2id, entity_fields, rel_map

# 加载你的本体文件（模块相对路径，保证任意 cwd 下可导入）
_ONTOLOGY_PATH = os.path.join(_BACKEND_DIR, "SupplyChain（供应链）.json")
name2table, name2id, entity_fields, rel_map = load_ontology(_ONTOLOGY_PATH)

# 支持的聚合函数
AGG_FUNCS = {"count", "sum", "avg", "max", "min"}


# ===================== 请求模型 =====================
class SqlRequest(BaseModel):
    valid_paths: List[Dict[str, Any]]
    where: List[Dict[str, Any]]
    output: List[str]
    request_type: str = None
    group_by: List[str] = []
    aggregations: List[Dict[str, Any]] = []
    include_synthetic: bool = False
    # 与检索侧统一的开关入口；SQL 编译目前无启发式规则，仅校验合法性
    heuristics: Optional[dict] = None

# ===================== 值格式化：支持标量与列表（IN） =====================
def _fmt_scalar(x) -> str:
    """数字不加引号，其余按字符串加引号并转义单引号，防止 SQL 语法错误/注入。"""
    s = str(x)
    return s if s.isdigit() else "'" + s.replace("'", "''") + "'"


def _fmt_value(v) -> str:
    """列表/元组 → (v1, v2, ...)（配合 IN 使用）；标量 → 单值。"""
    if isinstance(v, (list, tuple)):
        return "(" + ", ".join(_fmt_scalar(x) for x in v) + ")"
    return _fmt_scalar(v)


# ===================== 核心SQL生成（100%按本体，无硬编码） =====================
@router.post("/generate-sql")
def gen_sql(req: SqlRequest):
    try:
        Heuristics.coerce(req.heuristics)
        path = req.valid_paths[0]
        nodes = path["nodes"]
        dirs = path["edge_dirs"]

        main_nodes = int(path.get("main_nodes", len(nodes)))
        if main_nodes < 1 or main_nodes > len(nodes):
            raise ValueError(
                f"main_nodes 越界：{main_nodes}，路径共 {len(nodes)} 个节点。"
            )
        if len(dirs) != main_nodes - 1:
            raise ValueError(
                f"edge_dirs 数量与 main_nodes 不一致：main_nodes={main_nodes}，"
                f"edge_dirs={len(dirs)}。"
            )
        extra_joins = path.get("extra_joins") or []

        # -------- 为路径每个节点分配唯一别名（避免同表自连接 1066）--------
        node_aliases = [f"t{i}" for i in range(len(nodes))]
        # 实体中文名 => 按出现顺序的别名列表，支持"企业1/企业2"序号消歧
        entity_occurrences: Dict[str, List[str]] = {}
        for i, nd in enumerate(nodes):
            entity_occurrences.setdefault(nd["name"], []).append(node_aliases[i])

        def alias_of(entity_name: str) -> str:
            """实体名 => 别名。精确名取首次出现；'企业2' 取路径中第 2 个'企业'节点。"""
            occ = entity_occurrences.get(entity_name)
            if occ:
                return occ[0]
            # 序号消歧：尾部数字表示第几个同名节点（1-based）
            m = re.match(r"^(.+?)(\d+)$", entity_name)
            if m:
                base, idx = m.group(1), int(m.group(2))
                base_occ = entity_occurrences.get(base)
                if base_occ and 1 <= idx <= len(base_occ):
                    return base_occ[idx - 1]
            raise ValueError(
                f"实体 {entity_name} 不在查询路径中。"
                f"路径中的实体及出现次数："
                + "、".join(
                    f"{n}×{len(a)}" for n, a in entity_occurrences.items())
                + "。同名实体多次出现时请用尾部序号区分，如 企业1/企业2 表示路径中第1/第2个企业节点。"
            )

        def resolve_field(item: str) -> str:
            """把 '实体.字段' 解析为 '别名.字段'，无实体前缀时归属首节点。"""
            if "." in item:
                entity_name, field_name = item.split(".", 1)
            else:
                entity_name, field_name = default_entity, item
            alias = alias_of(entity_name)
            # 字段白名单校验：在编译期拦截 LLM 把注释标签当字段名的错误
            # （如 "name(企业名称)"），避免延后到 MySQL 报 1630 才暴露
            base = entity_name if entity_name in entity_fields else re.sub(r"\d+$", "", entity_name)
            known = entity_fields.get(base)
            if known and field_name not in known:
                candidates = difflib.get_close_matches(field_name, known, n=5, cutoff=0.3)
                shown = candidates or sorted(known)[:10]
                raise ValueError(
                    f"字段 {base}.{field_name} 不存在。"
                    f"字段名只能是本体属性名本身，不能带括号注释。"
                    f"可用字段：{'、'.join(shown)}"
                )
            return f"{alias}.{field_name}"

        # -------- SELECT（支持聚合 + 分组）--------
        default_entity = nodes[0]["name"]
        aggregations = req.aggregations or []
        group_by = list(req.group_by or [])

        if aggregations:
            # 非聚合的 output 字段自动并入 group_by，满足 ONLY_FULL_GROUP_BY
            for output_item in req.output:
                if output_item not in group_by:
                    group_by.append(output_item)

            select_fields = [resolve_field(g) for g in group_by]
            for agg in aggregations:
                func = str(agg.get("func", "")).strip().lower()
                if func not in AGG_FUNCS:
                    raise ValueError(
                        f"不支持的聚合函数: {agg.get('func')}，可选: {sorted(AGG_FUNCS)}"
                    )
                field = agg.get("field")
                if func == "count" and (not field or field == "*"):
                    expr = "COUNT(*)"
                else:
                    if not field:
                        raise ValueError(f"聚合函数 {func} 必须提供 field（格式：实体.字段）")
                    expr = f"{func.upper()}({resolve_field(field)})"
                alias = str(agg.get("alias") or "").strip()
                if alias:
                    expr = f"{expr} AS `{alias}`"
                select_fields.append(expr)
        else:
            select_fields = [resolve_field(o) for o in req.output]

        for index, node in enumerate(nodes):
            if "id" not in entity_fields[node["name"]]:
                continue
            alias = node_aliases[index]
            evidence_alias = f"__source_{alias}_{node['name']}_id"
            if aggregations:
                select_fields.append(f"GROUP_CONCAT(DISTINCT {alias}.id) AS `{evidence_alias}`")
            else:
                select_fields.append(f"{alias}.id AS `{evidence_alias}`")

        select_sql = f"SELECT {', '.join(select_fields)}"

        # -------- FROM --------
        first_node = nodes[0]["name"]
        from_sql = f"FROM {name2table[first_node]} AS {node_aliases[0]}"

        # -------- JOIN（完全按本体 mapping_rules + 正向/反向） --------
        def _relation_fields(id_from, id_to, d, from_name, to_name):
            # 正向：source=from / target=to；反向：source=to / target=from。
            # 关系不存在时显式报错，不静默退化。
            if d == "forward":
                if (id_from, id_to) not in rel_map:
                    raise ValueError(
                        f"未知关系：{from_name} → {to_name}（forward），"
                        "请检查路径中的关系是否在本体 mapping_rules 中。"
                    )
                relation = rel_map[(id_from, id_to)]
                f1 = relation["source_field"]
                f2 = relation["target_field"]
                join_type = "LEFT JOIN" if relation["optional_target"] else "INNER JOIN"
            else:
                if (id_to, id_from) not in rel_map:
                    raise ValueError(
                        f"未知关系：{from_name} ← {to_name}（backward），"
                        "请检查路径中的关系是否在本体 mapping_rules 中。"
                    )
                relation = rel_map[(id_to, id_from)]
                f1 = relation["target_field"]
                f2 = relation["source_field"]
                join_type = "INNER JOIN"
            return f1, f2, join_type

        joins = []
        bound = set(range(main_nodes))
        # 主路径（线性骨架）：nodes[0..main_nodes-1] + edges/edge_dirs
        for i in range(main_nodes - 1):
            n1 = nodes[i]["name"]
            n2 = nodes[i+1]["name"]
            d = dirs[i]
            f1, f2, join_type = _relation_fields(name2id[n1], name2id[n2], d, n1, n2)
            a1, a2 = node_aliases[i], node_aliases[i+1]
            on_conditions = [f"{a1}.{f1} = {a2}.{f2}"]
            if not req.include_synthetic and "id" in entity_fields[n2]:
                on_conditions.append(f"{a2}.id NOT LIKE 'syn\\_%'")
            joins.append(f"{join_type} {name2table[n2]} AS {a2} ON " + " AND ".join(on_conditions))

        # 分支连接：extra_joins 按下标 from/to 建 JOIN；已绑定的端点不重复声明表
        for ej in extra_joins:
            f_idx, t_idx = ej.get("from"), ej.get("to")
            if not isinstance(f_idx, int) or not isinstance(t_idx, int):
                raise ValueError(f"extra_joins 下标必须为整数：{ej}")
            if not (0 <= f_idx < len(nodes)) or not (0 <= t_idx < len(nodes)):
                raise ValueError(
                    f"extra_joins 下标越界：from={f_idx}, to={t_idx}，"
                    f"路径共 {len(nodes)} 个节点。"
                )
            d = ej.get("direction")
            if d not in ("forward", "backward"):
                raise ValueError(f"extra_joins 方向非法：{ej}")
            n1 = nodes[f_idx]["name"]
            n2 = nodes[t_idx]["name"]
            if not ej.get("relation"):
                raise ValueError(f"extra_joins 缺少 relation：{ej}")
            f1, f2, join_type = _relation_fields(name2id[n1], name2id[n2], d, n1, n2)
            a_from, a_to = node_aliases[f_idx], node_aliases[t_idx]

            if f_idx in bound and t_idx in bound:
                continue  # 两端已在主路径/前序分支中连通

            if t_idx in bound:
                # 源端为新节点，目标端已绑定
                new_table, new_alias = name2table[n1], a_from
                new_name = n1
            else:
                # 目标端为新节点（源端已绑定或两端皆新）
                new_table, new_alias = name2table[n2], a_to
                new_name = n2
            on_conditions = [f"{a_from}.{f1} = {a_to}.{f2}"]
            if not req.include_synthetic and "id" in entity_fields[new_name]:
                on_conditions.append(f"{new_alias}.id NOT LIKE 'syn\\_%'")
            joins.append(
                f"{join_type} {new_table} AS {new_alias} ON " + " AND ".join(on_conditions)
            )
            bound.add(f_idx)
            bound.add(t_idx)

        join_sql = " ".join(joins)

        # -------- WHERE（支持 in/not in + 列表值）--------
        where_sql = ""
        conds = []
        if not req.include_synthetic and "id" in entity_fields[first_node]:
            conds.append(f"{node_aliases[0]}.id NOT LIKE 'syn\\_%'")
        for w in req.where:
            op = str(w["operator"]).strip()
            conds.append(f"{resolve_field(w['key'])} {op} {_fmt_value(w['value'])}")
        if conds:
            where_sql = f"WHERE {' AND '.join(conds)}"

        # -------- GROUP BY --------
        group_sql = ""
        if aggregations and group_by:
            group_cols = [resolve_field(g) for g in group_by]
            group_sql = f"GROUP BY {', '.join(group_cols)}"

        # -------- 最终SQL --------
        sql = " ".join(p for p in (select_sql, from_sql, join_sql, where_sql, group_sql) if p)
        return {"code": 200, "sql": sql}

    except Exception as e:
        return {"code": 500, "error": str(e)}

