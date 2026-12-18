"""启发式开关（`no_heuristics` 对照组）的行为约束。"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
ONTOLOGY_PATH = ROOT / "ontology_backend" / "SupplyChain（供应链）.json"

ALL_OFF = {"role_pruning": False, "required_relations": False, "sales_order_tail_patch": False, "materialize_roles": False}


def load_module():
    backend_path = str(ROOT / "ontology_backend")
    sys.path.insert(0, backend_path)
    try:
        spec = importlib.util.spec_from_file_location(
            "semantic_retrieval_switch", ROOT / "ontology_backend" / "语义检索链路接口.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(backend_path)


@pytest.fixture(scope="module")
def retrieval():
    return load_module()


@pytest.fixture(scope="module")
def ontology():
    return json.loads(ONTOLOGY_PATH.read_text(encoding="utf-8"))


def first_path(result):
    return result["valid_paths"][0]


def test_person_order_path_exposes_intermediate_company_fields(retrieval, ontology):
    path = first_path(retrieval.semantic_retrieval(ontology, ["法人", "销售订单"]))
    assert [n["name"] for n in path["nodes"]] == ["法人", "企业", "销售订单"]
    company = path["nodes"][1]
    assert {"id", "name", "legal_person_id"} <= {p["field"] for p in company["properties"]}


def test_default_keeps_required_relation_constraint(retrieval, ontology):
    path = first_path(retrieval.semantic_retrieval(ontology, ["物料", "产品"]))

    assert path["edges"] == ["BOM明细使用物料", "包含", "物料清单对应产品"]


def test_disabling_required_relations_falls_back_to_inventory_shortcut(retrieval, ontology):
    path = first_path(
        retrieval.semantic_retrieval(ontology, ["物料", "产品"], heuristics=ALL_OFF)
    )

    assert path["edges"] == ["库存物料", "库存产品"]
    assert path["hops"] < 3


def test_disabling_role_pruning_allows_supplier_to_producer_collapse(retrieval, ontology):
    path = first_path(
        retrieval.semantic_retrieval(ontology, ["供应商资质", "产品"], heuristics=ALL_OFF)
    )

    assert path["edges"] == ["供应商持有资质", "企业经营产品关系"]


def test_disabling_tail_patch_drops_customer_enterprise_hop(retrieval, ontology):
    concepts = ["法人", "企业", "产品", "销售订单"]

    with_patch = first_path(retrieval.semantic_retrieval(ontology, concepts))
    without_patch = first_path(
        retrieval.semantic_retrieval(
            ontology, concepts, heuristics={"sales_order_tail_patch": False, "materialize_roles": False}
        )
    )

    assert with_patch["edges"][-1] == "属于企业客户"
    assert without_patch["edges"][-1] != "属于企业客户"
    assert without_patch["hops"] == with_patch["hops"] - 1


def test_switch_does_not_leak_into_later_default_calls(retrieval, ontology):
    baseline = first_path(retrieval.semantic_retrieval(ontology, ["物料", "产品"]))

    retrieval.semantic_retrieval(ontology, ["物料", "产品"], heuristics=ALL_OFF)
    retrieval.semantic_retrieval(ontology, ["供应商资质", "产品"], heuristics=ALL_OFF)

    assert first_path(retrieval.semantic_retrieval(ontology, ["物料", "产品"])) == baseline


def test_unknown_switch_name_is_rejected(retrieval, ontology):
    with pytest.raises(ValueError):
        retrieval.semantic_retrieval(ontology, ["物料", "产品"], heuristics={"no_such_switch": False})


def test_generate_sql_accepts_the_same_switch_payload():
    backend_path = str(ROOT / "ontology_backend")
    sys.path.insert(0, backend_path)
    try:
        spec = importlib.util.spec_from_file_location(
            "sql_generator_switch", ROOT / "ontology_backend" / "生成sql.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(backend_path)

    request = module.SqlRequest(
        valid_paths=[
            {
                "nodes": [{"name": "企业", "properties": []}, {"name": "产品", "properties": []}],
                "edges": ["企业经营产品关系"],
                "edge_dirs": ["forward"],
            }
        ],
        where=[],
        output=["产品.name"],
        heuristics=ALL_OFF,
    )

    assert module.gen_sql(request)["code"] == 200


def test_materialize_roles_splits_producer_and_customer_company(retrieval, ontology):
    concepts = ["产品", "企业", "销售订单行", "销售订单"]

    path = first_path(retrieval.semantic_retrieval(ontology, concepts))

    assert [n["name"] for n in path["nodes"]].count("企业") == 2
    assert path["edges"][0] == "企业经营产品关系"
    assert path["edges"][-1] == "属于企业客户"
    assert path["path"].startswith("企业1→企业经营产品关系→产品")
    assert path["path"].endswith("→企业2")
    assert path["hops"] == len(path["edges"])

    off = first_path(
        retrieval.semantic_retrieval(ontology, concepts, heuristics={"materialize_roles": False})
    )
    assert [n["name"] for n in off["nodes"]].count("企业") == 1
    assert off["hops"] == len(off["edges"]) == path["hops"] - 1