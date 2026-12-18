# -*- coding: utf-8 -*-
"""等长最短路径的确定性 tie-break 择优：星型事实中心优先于共享维度枢纽。"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
ONTOLOGY_PATH = ROOT / "ontology_backend" / "SupplyChain（供应链）.json"


def load_module():
    backend_path = str(ROOT / "ontology_backend")
    sys.path.insert(0, backend_path)
    try:
        spec = importlib.util.spec_from_file_location(
            "semantic_retrieval_tiebreak", ROOT / "ontology_backend" / "语义检索链路接口.py"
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


def test_star_center_score_marks_star_center_and_hub():
    module = load_module()
    # backward→forward：中间节点在两侧都是 source（星型事实中心）
    assert module._star_center_score(["backward", "forward"]) == 1
    # forward→backward：中间节点在两侧都是 target（共享维度枢纽）
    assert module._star_center_score(["forward", "backward"]) == -1
    # 其他方向组合不加分
    assert module._star_center_score(["forward", "forward"]) == 0
    assert module._star_center_score(["backward", "backward"]) == 0


def test_invoice_payment_prefers_payment_star_center(retrieval, ontology):
    path = first_path(retrieval.semantic_retrieval(ontology, ["发票", "付款", "企业"]))
    assert [n["name"] for n in path["nodes"]] == ["发票", "付款", "企业"]
    assert path["edges"] == ["付款核销发票", "付款往来企业"]
    assert path["edge_dirs"] == ["backward", "forward"]


def test_nonconformance_prefers_nonconformance_star_center(retrieval, ontology):
    path = first_path(
        retrieval.semantic_retrieval(ontology, ["批次", "不合格品", "质量缺陷"])
    )
    assert [n["name"] for n in path["nodes"]] == ["批次", "不合格品", "质量缺陷"]
    assert path["edges"] == ["不合格品关联批次", "不合格品来源质量缺陷"]
    assert path["edge_dirs"] == ["backward", "forward"]


def test_transfer_order_prefers_document_star_center(retrieval, ontology):
    path = first_path(
        retrieval.semantic_retrieval(ontology, ["调拨单", "仓库", "库位"])
    )
    assert [n["name"] for n in path["nodes"]] == ["仓库", "调拨单", "库位"]
    assert path["edges"] == ["调拨单调出仓库", "调拨单调入库位"]
    assert path["edge_dirs"] == ["backward", "forward"]


def test_risk_event_exposes_supplier_and_owner_enterprise_roles(retrieval, ontology):
    path = first_path(retrieval.semantic_retrieval(ontology, ["风险事件", "企业"]))
    names = [n["name"] for n in path["nodes"]]
    assert names.count("企业") == 2
    assert "风险事件责任供应商" in path["edges"]
    assert "企业关联风险事件" in path["edges"]
    # 两条企业关系分别对应 supplier 与 owner 角色
    module = retrieval
    roles = module.ENTERPRISE_RELATION_ROLES
    edge_roles = {roles.get(edge) for edge in path["edges"]}
    assert {"supplier", "owner"} <= edge_roles


def test_continuity_plan_covers_both_enterprise_roles(retrieval, ontology):
    path = first_path(
        retrieval.semantic_retrieval(ontology, ["业务连续性预案", "风险事件", "企业"])
    )
    names = [n["name"] for n in path["nodes"]]
    assert names.count("企业") == 2
    assert "风险事件责任供应商" in path["edges"]
    assert "企业制定连续性预案" in path["edges"]


def test_work_order_to_product_uses_direct_relation(retrieval, ontology):
    path = first_path(
        retrieval.semantic_retrieval(ontology, ["生产工单", "库存预留", "产品"])
    )
    assert path["edges"] == ["库存预留保障生产工单", "生产工单产出产品"]
    assert "库存产品" not in path["edges"]
    assert "库存物料" not in path["edges"]


def test_shipment_transport_carrier_path_avoids_sales_order(retrieval, ontology):
    path = first_path(
        retrieval.semantic_retrieval(
            ontology, ["发货单", "运输任务", "承运商", "企业"]
        )
    )
    names = {n["name"] for n in path["nodes"]}
    assert "销售订单" not in names
    assert "销售订单行" not in names
    assert "发货单生成运输任务" in path["edges"]
    assert "承运商企业主体" in path["edges"]


def test_tiebreak_is_deterministic_across_runs(retrieval, ontology):
    concepts = ["发票", "付款", "企业"]
    first = first_path(retrieval.semantic_retrieval(ontology, concepts))
    second = first_path(retrieval.semantic_retrieval(ontology, concepts))
    assert first == second
