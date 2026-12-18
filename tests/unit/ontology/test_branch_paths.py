# -*- coding: utf-8 -*-
"""分支（星型/树形）路径检索与 SQL 编译测试。

覆盖：
1. 线性路径 dict 不含 main_nodes/extra_joins 等新增字段；
2. 排产任务星型树：主路径 + 一条分支，外键 JOIN 可编译；
3. 运输任务树：承运商企业与销售订单客户企业拆成两个独立节点；
4. 停机事件树：维护服务商企业 + 产品生产企业，无预算/成本记录绕路；
5. gen_sql 对 企业1/企业2 别名寻址、全节点证据列、越界/未知关系报错。
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
ONTOLOGY_PATH = ROOT / "ontology_backend" / "SupplyChain（供应链）.json"


def _load(module_name: str, file_name: str):
    backend_path = str(ROOT / "ontology_backend")
    sys.path.insert(0, backend_path)
    try:
        spec = importlib.util.spec_from_file_location(
            module_name, ROOT / "ontology_backend" / file_name
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(backend_path)


@pytest.fixture(scope="module")
def retrieval():
    return _load("sr_branch_paths", "语义检索链路接口.py")


@pytest.fixture(scope="module")
def sqlgen():
    return _load("sql_branch_paths", "生成sql.py")


@pytest.fixture(scope="module")
def ontology():
    return json.loads(ONTOLOGY_PATH.read_text(encoding="utf-8"))


def _path(result):
    return result["valid_paths"][0]


def test_linear_path_keeps_original_fields(retrieval, ontology):
    """无线性分支时不新增字段，hops 与 edges 数量一致。"""
    p = _path(retrieval.semantic_retrieval(ontology, ["发票", "付款", "企业"]))
    assert set(p) == {"nodes", "edges", "edge_dirs", "hops", "path"}
    assert "main_nodes" not in p
    assert "extra_joins" not in p
    assert p["hops"] == len(p["edges"])


def test_star_schedule_task_tree(sqlgen, retrieval, ontology):
    concepts = ["主生产计划", "排产任务", "生产工单", "工作中心"]
    p = _path(retrieval.semantic_retrieval(ontology, concepts))
    names = [n["name"] for n in p["nodes"]]
    all_edges = list(p["edges"]) + [ej["relation"] for ej in p["extra_joins"]]

    # 主 2 + 分支 1，总 join 数 ≤ 3
    assert len(p["edges"]) + len(p["extra_joins"]) <= 3
    for rel in (
        "排产任务占用工作中心",
        "排产任务来源主生产计划",
        "排产任务安排生产工单",
    ):
        assert rel in all_edges

    # 结构字段自洽：主路径节点数 = 主路径边数 + 1
    assert p["main_nodes"] == len(p["edges"]) + 1
    assert p["hops"] == len(p["edges"]) + len(p["extra_joins"])

    req = sqlgen.SqlRequest(
        valid_paths=[p],
        where=[],
        output=["生产工单.id", "工作中心.name"],
    )
    out = sqlgen.gen_sql(req)
    assert out["code"] == 200, out.get("error")
    sql = out["sql"]

    # 排产任务同时连向工作中心与生产工单（外键条件存在即可，等式两侧顺序不限）
    on_clauses = sql.split(" ON ")[1:]
    joined_fields = [part for clause in on_clauses for part in clause.split(" AND ")]
    assert any("work_center_id" in part for part in joined_fields)
    assert any("work_order_id" in part for part in joined_fields)

    # 证据列覆盖全部节点（含分支）
    assert sql.count("__source_t") == len(names)
    for node in p["nodes"]:
        assert f"__source_t" in sql


def test_transport_tree_splits_carrier_and_customer_company(sqlgen, retrieval, ontology):
    concepts = ["物流节点", "运输任务", "承运商", "企业", "发货单", "销售订单"]
    p = _path(retrieval.semantic_retrieval(ontology, concepts))
    names = [n["name"] for n in p["nodes"]]

    # 两个企业：承运商企业 + 销售订单客户企业；不经过销售订单行
    assert names.count("企业") == 2
    assert "销售订单行" not in names

    edge_rels = p["edges"] + [ej["relation"] for ej in p["extra_joins"]]
    assert "承运商企业主体" in edge_rels
    assert "属于企业客户" in edge_rels

    req = sqlgen.SqlRequest(
        valid_paths=[p],
        where=[],
        output=["企业1.name", "企业2.name"],
    )
    out = sqlgen.gen_sql(req)
    assert out["code"] == 200, out.get("error")
    sql = out["sql"]
    assert "销售订单行" not in sql

    # carrier -> company 与 sales_order -> company 两条企业 JOIN
    assert "carrier" in sql
    assert sql.count("company") >= 2
    assert sql.count("company AS t") == 2


def test_downtime_tree_covers_service_and_producer_enterprise(sqlgen, retrieval, ontology):
    concepts = ["停机事件", "设备", "维护工单", "企业", "生产报工", "生产工单", "产品"]
    p = _path(retrieval.semantic_retrieval(ontology, concepts))
    names = [n["name"] for n in p["nodes"]]

    assert names.count("企业") == 2
    assert len(p["edges"]) + len(p["extra_joins"]) <= 7

    edge_rels = p["edges"] + [ej["relation"] for ej in p["extra_joins"]]
    # 维护工单 → 服务商企业；生产工单 → 产品 → 生产企业
    assert "维护工单委托服务商" in edge_rels
    assert "生产工单产出产品" in edge_rels
    producer_join = [ej for ej in p["extra_joins"] if ej["relation"] == "企业经营产品关系"]
    assert producer_join

    # 无预算/成本记录等无关绕路
    for banned in ("预算", "成本记录"):
        assert banned not in names
        assert banned not in edge_rels

    req = sqlgen.SqlRequest(
        valid_paths=[p],
        where=[],
        output=["企业1.name", "企业2.name"],
    )
    out = sqlgen.gen_sql(req)
    assert out["code"] == 200, out.get("error")


def test_sql_rejects_out_of_range_extra_join(sqlgen):
    path = {
        "nodes": [{"name": "运输任务"}, {"name": "物流节点"}],
        "edges": [],
        "edge_dirs": [],
        "main_nodes": 1,
        "extra_joins": [
            {"from": 0, "to": 99, "relation": "运输任务产生物流节点", "direction": "forward"}
        ],
    }
    out = sqlgen.gen_sql(
        sqlgen.SqlRequest(valid_paths=[path], where=[], output=["运输任务.id"])
    )
    assert out["code"] == 500
    assert "越界" in out["error"]


def test_sql_rejects_unknown_relation(sqlgen):
    path = {
        "nodes": [{"name": "法人"}, {"name": "批次"}],
        "edges": [],
        "edge_dirs": [],
        "main_nodes": 1,
        "extra_joins": [
            {"from": 0, "to": 1, "relation": "不存在的关系", "direction": "forward"}
        ],
    }
    out = sqlgen.gen_sql(
        sqlgen.SqlRequest(valid_paths=[path], where=[], output=["法人.id"])
    )
    assert out["code"] == 500
    assert "未知关系" in out["error"]


def test_sql_branch_path_resolves_duplicate_entity_aliases(sqlgen, retrieval, ontology):
    """企业1/企业2 别名寻址：WHERE/输出字段按 nodes 出现顺序解析到不同别名。"""
    concepts = ["物流节点", "运输任务", "承运商", "企业", "发货单", "销售订单"]
    p = _path(retrieval.semantic_retrieval(ontology, concepts))

    req = sqlgen.SqlRequest(
        valid_paths=[p],
        where=[
            {"key": "企业1.name", "operator": "=", "value": "承运商企业"},
            {"key": "企业2.name", "operator": "=", "value": "客户企业"},
        ],
        output=["企业1.name", "企业2.name"],
    )
    out = sqlgen.gen_sql(req)
    assert out["code"] == 200, out.get("error")
    sql = out["sql"]
    # 两个企业别名都解析到不同 company 节点并出现在 WHERE 中
    assert sql.count("company AS t") == 2
    where_part = sql.split(" WHERE ", 1)[1]
    assert where_part.count(".name =") >= 2
