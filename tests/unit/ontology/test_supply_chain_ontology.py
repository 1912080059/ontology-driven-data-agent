import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ONTOLOGY_PATH = ROOT / "ontology_backend" / "SupplyChain（供应链）.json"
ENTITIES_PATH = ROOT / "config" / "entities.json"


def load_documents():
    ontology = json.loads(ONTOLOGY_PATH.read_text(encoding="utf-8"))
    entities = json.loads(ENTITIES_PATH.read_text(encoding="utf-8"))
    return ontology, entities


def load_seeds():
    scripts_path = str(ROOT / "scripts")
    sys.path.insert(0, scripts_path)
    try:
        spec = importlib.util.spec_from_file_location("seed_yuyi_db", ROOT / "scripts" / "seed_yuyi_db.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.SEEDS
    finally:
        sys.path.remove(scripts_path)


def load_sql_generator():
    backend_path = str(ROOT / "ontology_backend")
    sys.path.insert(0, backend_path)
    try:
        spec = importlib.util.spec_from_file_location("sql_generator", ROOT / "ontology_backend" / "生成sql.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(backend_path)


def load_semantic_retrieval_module():
    spec = importlib.util.spec_from_file_location(
        "semantic_retrieval_api", ROOT / "ontology_backend" / "语义检索链路接口.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_semantic_retrieval():
    return load_semantic_retrieval_module().semantic_retrieval


def test_ontology_has_target_scale_and_unique_identifiers():
    ontology, _ = load_documents()

    assert len(ontology["object_types"]) == 80
    assert len(ontology["relation_types"]) == 146

    value_groups = [
        [item["id"] for item in ontology["object_types"]],
        [item["name"] for item in ontology["object_types"]],
        [item["data_source"]["name"] for item in ontology["object_types"]],
        [item["id"] for item in ontology["relation_types"]],
        [item["name"] for item in ontology["relation_types"]],
    ]
    for values in value_groups:
        assert not [value for value, count in Counter(values).items() if count > 1]


def test_all_relation_mappings_reference_existing_fields():
    ontology, _ = load_documents()
    objects = {item["id"]: item for item in ontology["object_types"]}

    for relation in ontology["relation_types"]:
        source = objects[relation["source_object_type_id"]]
        target = objects[relation["target_object_type_id"]]
        rule = relation["mapping_rules"][0]

        assert rule["source_property"]["name"] in {item["name"] for item in source["data_properties"]}
        assert rule["target_property"]["name"] in {item["name"] for item in target["data_properties"]}


def test_fallback_entities_match_authoritative_ontology():
    ontology, entities = load_documents()

    assert [item["name"] for item in entities["object_types"]] == [
        item["name"] for item in ontology["object_types"]
    ]


def test_every_extended_object_is_connected():
    ontology, _ = load_documents()
    connected_ids = {
        object_id
        for relation in ontology["relation_types"]
        for object_id in (relation["source_object_type_id"], relation["target_object_type_id"])
    }

    extended_ids = {
        item["id"] for item in ontology["object_types"] if item["id"].startswith("sc_ext_object_")
    }
    assert extended_ids <= connected_ids


def test_second_batch_relations_have_joinable_seed_data():
    ontology, _ = load_documents()
    seeds = load_seeds()
    objects = {item["id"]: item for item in ontology["object_types"]}

    for relation in ontology["relation_types"]:
        if not relation["id"].startswith("sc_ext_relation_") or int(relation["id"][-3:]) < 40:
            continue

        source = objects[relation["source_object_type_id"]]
        target = objects[relation["target_object_type_id"]]
        rule = relation["mapping_rules"][0]
        source_values = {
            row.get(rule["source_property"]["name"])
            for row in seeds.get(source["data_source"]["name"], [])
        } - {None}
        target_values = {
            row.get(rule["target_property"]["name"])
            for row in seeds.get(target["data_source"]["name"], [])
        } - {None}

        assert source_values & target_values, relation["name"]


def test_baseline_seeds_link_zhang_wei_products_to_external_customers():
    seeds = load_seeds()
    people = {row["name"]: row["id"] for row in seeds["person"]}
    companies = {row["id"]: row for row in seeds["company"]}
    producer_ids = {row["company_id"] for row in seeds["product"]}

    assert companies["c001"]["legal_person_id"] == people["张伟"]
    assert all(order["company_id"] not in producer_ids for order in seeds["sales_order"])


def test_demo_companies_have_resolvable_legal_person_and_industry():
    seeds = load_seeds()
    people = {row["id"] for row in seeds["person"]}
    industries = {row["id"] for row in seeds["industry"]}

    for company in seeds["company"]:
        assert company["legal_person_id"] in people, company["id"]
        assert company["industry_id"] in industries, company["id"]


def test_legal_person_product_orders_materialize_customer_company_role():
    ontology, _ = load_documents()
    semantic_retrieval = load_semantic_retrieval()
    sql_generator = load_sql_generator()

    result = semantic_retrieval(ontology, ["法人", "企业", "产品", "销售订单"])
    path = result["valid_paths"][0]

    assert [node["name"] for node in path["nodes"]] == [
        "法人", "企业", "产品", "销售订单行", "销售订单", "企业"
    ]
    assert path["edges"][-1] == "属于企业客户"

    request = sql_generator.SqlRequest(
        valid_paths=[path],
        where=[{"key": "法人.name", "operator": "=", "value": "张伟"}],
        output=["企业1.name", "产品.name", "销售订单.id", "企业2.name"],
    )
    sql = sql_generator.gen_sql(request)["sql"]

    assert "t1.name" in sql
    assert "t5.name" in sql
    assert "INNER JOIN company AS t5 ON t4.company_id = t5.id" in sql
    assert "t0.name = '张伟'" in sql


def test_person_customer_orders_use_direct_identity_path():
    ontology, _ = load_documents()
    result = load_semantic_retrieval()(ontology, ["法人", "销售订单"])
    path = result['valid_paths'][0]
    assert [n['name'] for n in path['nodes']] == ['法人', '企业', '销售订单']
    assert path['edges'] == ['企业法人代表关系', '属于企业客户']


def test_purchase_supplier_and_meeting_plan_use_reference_columns():
    ontology, _ = load_documents()
    relations = {r['name']: r for r in ontology['relation_types']}
    assert relations['属于供应商']['mapping_rules'][0]['source_property']['name'] == 'supplier_id'
    assert relations['生产计划_关系']['mapping_rules'][0]['source_property']['name'] == 'production_plan_id'


def test_new_foreign_key_relations_are_modeled_on_real_columns():
    ontology, _ = load_documents()
    relations = {r['name']: r for r in ontology['relation_types']}

    expected = {
        '风险事件责任供应商': (
            'sc_ext_object_017', 'd7as8cns4dvhfhl3jf00', 'supplier_id', 'id',
        ),
        '生产工单产出产品': (
            'd7aslbfs4dvhfhl3jfj0', 'd7as8nfs4dvhfhl3jf10', 'product_id', 'id',
        ),
        '发货单所属销售订单': (
            'd7asq7ns4dvhfhl3jfug', 'd7asoh7s4dvhfhl3jfq0', 'sales_order_id', 'id',
        ),
        '生产工单采用工艺路线': (
            'd7aslbfs4dvhfhl3jfj0', 'd7aslofs4dvhfhl3jfk0', 'routing_id', 'id',
        ),
        '产成品入库来源于工单': (
            'd7asnnns4dvhfhl3jfo0', 'd7aslbfs4dvhfhl3jfj0', 'work_order_id', 'id',
        ),
    }

    objects = {item['id']: item for item in ontology['object_types']}
    for name, (source_id, target_id, source_field, target_field) in expected.items():
        rel = relations[name]
        assert rel['source_object_type_id'] == source_id
        assert rel['target_object_type_id'] == target_id
        rule = rel['mapping_rules'][0]
        assert rule['source_property']['name'] == source_field
        assert rule['target_property']['name'] == target_field
        assert rel.get('optional_target') is False
        assert source_field in {p['name'] for p in objects[source_id]['data_properties']}
        assert target_field in {p['name'] for p in objects[target_id]['data_properties']}


def test_risk_event_supplier_relation_maps_to_supplier_role():
    module = load_semantic_retrieval_module()
    assert module.ENTERPRISE_RELATION_ROLES['风险事件责任供应商'] == 'supplier'
    # 既有发货（销售订单行→发货单）关系保持原样，不被新直连关系覆盖
    relations = {r['name']: r for r in json.loads(
        ONTOLOGY_PATH.read_text(encoding='utf-8')
    )['relation_types']}
    legacy = relations['发货']
    rule = legacy['mapping_rules'][0]
    assert rule['source_property']['name'] == 'sales_order_id'
    assert rule['target_property']['name'] == 'sales_order_id'


def test_shipment_relation_joins_on_sales_order_id_and_filters_synthetic_rows():
    module = load_sql_generator()
    request = module.SqlRequest(
        valid_paths=[{
            "nodes": [{"name": "销售订单行"}, {"name": "发货单"}],
            "edge_dirs": ["forward"],
        }],
        where=[],
        output=["销售订单行.id", "发货单.id"],
    )

    sql = module.gen_sql(request)["sql"]

    assert "t0.sales_order_id = t1.sales_order_id" in sql
    assert "t0.id NOT LIKE 'syn\\_%'" in sql
    assert "t1.id NOT LIKE 'syn\\_%'" in sql


def test_optional_tracking_event_uses_left_join_without_losing_transport_order():
    module = load_sql_generator()
    request = module.SqlRequest(
        valid_paths=[{
            "nodes": [{"name": "运输任务"}, {"name": "物流节点"}],
            "edge_dirs": ["forward"],
        }],
        where=[{"key": "运输任务.status", "operator": "=", "value": "延迟"}],
        output=["运输任务.id", "物流节点.id"],
    )

    sql = module.gen_sql(request)["sql"]

    assert "LEFT JOIN tracking_event AS t1" in sql
    assert "t1.id NOT LIKE 'syn\\_%'" in sql.split(" WHERE ", 1)[0]
    assert "WHERE t0.id NOT LIKE 'syn\\_%' AND t0.status = '延迟'" in sql


def test_generate_sql_can_explicitly_include_synthetic_rows():
    module = load_sql_generator()
    request = module.SqlRequest(
        valid_paths=[{
            "nodes": [{"name": "运输任务"}, {"name": "物流节点"}],
            "edge_dirs": ["forward"],
        }],
        where=[],
        output=["运输任务.id", "物流节点.id"],
        include_synthetic=True,
    )

    sql = module.gen_sql(request)["sql"]

    assert "NOT LIKE 'syn" not in sql


def test_generate_sql_rejects_field_names_with_comment_suffix():
    module = load_sql_generator()
    request = module.SqlRequest(
        valid_paths=[{
            "nodes": [{"name": "运输任务"}, {"name": "物流节点"}],
            "edge_dirs": ["forward"],
        }],
        where=[],
        output=["运输任务.status(状态)"],
    )

    result = module.gen_sql(request)

    assert result["code"] == 500
    assert "运输任务.status(状态) 不存在" in result["error"]
    assert "可用字段" in result["error"]


def test_generate_sql_rejects_unknown_where_field():
    module = load_sql_generator()
    request = module.SqlRequest(
        valid_paths=[{
            "nodes": [{"name": "运输任务"}, {"name": "物流节点"}],
            "edge_dirs": ["forward"],
        }],
        where=[{"key": "运输任务.stauts", "operator": "=", "value": "延迟"}],
        output=["运输任务.id"],
    )

    result = module.gen_sql(request)

    assert result["code"] == 500
    assert "运输任务.stauts 不存在" in result["error"]


def test_supplier_path_cannot_switch_to_owner_role_at_enterprise():
    ontology, _ = load_documents()
    semantic_retrieval = load_semantic_retrieval()

    result = semantic_retrieval(ontology, ["供应商资质", "产品"])

    path = result["valid_paths"][0]
    assert path["hops"] > 2
    assert path["edges"][0] == "供应商持有资质"
    assert path["edges"][1] in {"供应合同签约供应商", "批次来源供应商"}
    assert "企业经营产品关系" not in path["edges"]
    assert {"BOM明细使用物料", "包含", "物料清单对应产品"}.issubset(path["edges"])


def test_material_to_product_requires_bom_instead_of_inventory_shortcut():
    ontology, _ = load_documents()
    semantic_retrieval = load_semantic_retrieval()

    result = semantic_retrieval(ontology, ["物料", "产品"])

    path = result["valid_paths"][0]
    assert path["edges"] == ["BOM明细使用物料", "包含", "物料清单对应产品"]
    assert "库存物料" not in path["edges"]
    assert "库存产品" not in path["edges"]


def test_risk_event_to_product_requires_material_and_bom_evidence():
    ontology, _ = load_documents()
    semantic_retrieval = load_semantic_retrieval()

    result = semantic_retrieval(ontology, ["风险事件", "产品"])

    path = result["valid_paths"][0]
    assert {
        "风险事件影响物料",
        "BOM明细使用物料",
        "包含",
        "物料清单对应产品",
    }.issubset(path["edges"])
    assert "企业关联风险事件" not in path["edges"]
    assert "企业经营产品关系" not in path["edges"]


def test_downtime_to_product_requires_impacted_work_order_evidence():
    ontology, _ = load_documents()
    semantic_retrieval = load_semantic_retrieval()

    result = semantic_retrieval(ontology, ["停机事件", "产品"])

    path = result["valid_paths"][0]
    assert path["edges"] == ["停机事件影响工单", "触发销售订单", "销售产品"]


def test_equipment_to_product_requires_reported_work_order_evidence():
    ontology, _ = load_documents()
    semantic_retrieval = load_semantic_retrieval()

    result = semantic_retrieval(ontology, ["设备", "产品"])

    path = result["valid_paths"][0]
    assert {
        "生产报工使用设备",
        "生产报工反馈工单",
        "触发销售订单",
        "销售产品",
    }.issubset(path["edges"])


def test_customer_relations_can_still_cross_enterprise_with_same_role():
    ontology, _ = load_documents()
    semantic_retrieval = load_semantic_retrieval()

    result = semantic_retrieval(ontology, ["客户需求", "应收账款"])

    path = result["valid_paths"][0]
    assert path["edges"] == ["客户提出需求", "应收账款对应客户"]


def test_generate_sql_adds_traceable_source_ids_for_every_path_node():
    module = load_sql_generator()
    request = module.SqlRequest(
        valid_paths=[{
            "nodes": [{"name": "运输任务"}, {"name": "物流节点"}],
            "edge_dirs": ["forward"],
        }],
        where=[],
        output=["运输任务.status"],
    )

    sql = module.gen_sql(request)["sql"]

    assert "t0.id AS `__source_t0_运输任务_id`" in sql
    assert "t1.id AS `__source_t1_物流节点_id`" in sql


def test_system_rules_require_dimension_decomposition_and_evidence_ids():
    from config.prompt_config import build_system_prompt

    prompt = build_system_prompt("")

    assert "按维度拆成独立证据链" in prompt
    assert "禁止仅因共享“企业”节点" in prompt
    assert "__source_tN_实体_id" in prompt
    assert "至少 3 个时间点" in prompt
    assert "MPS planned_qty" in prompt
    assert "单一“预警”状态" in prompt
    assert "停机事件→生产工单←销售订单行→产品" in prompt
    assert "数据库事实”“计算结论”“待核实假设" in prompt


def test_tool_descriptions_match_query_planning_and_sql_backend():
    from skills.registry import get_tools_list

    descriptions = {
        tool["function"]["name"]: tool["function"]["description"]
        for tool in get_tools_list()
    }

    assert "全部本体实体类型" in descriptions["semantic_retrieval"]
    assert "禁止拆成多组" not in descriptions["semantic_retrieval"]
    assert "MySQL" in descriptions["query_data"]
    assert "NebulaGraph" not in descriptions["query_data"]


def test_unconnected_wide_retrieval_returns_structured_decomposition():
    ontology, _ = load_documents()
    semantic_retrieval = load_semantic_retrieval()

    result = semantic_retrieval(ontology, ["产品", "供应商资质", "应收账款"], max_hops=1)

    assert result["valid_paths"] == []
    assert result["decomposition_required"] is True
    assert result["suggested_pairs"] == [["产品", "供应商资质"], ["产品", "应收账款"]]


def test_routing_retrieval_covers_all_requested_entities_at_once():
    ontology, _ = load_documents()
    retrieve = load_semantic_retrieval()
    concepts = ["产品", "工艺路线", "工序", "工作中心"]
    result = retrieve(ontology, concepts)
    assert len(result["valid_paths"]) == 1
    path = result["valid_paths"][0]
    assert set(concepts) <= {node["name"] for node in path["nodes"]}
    assert "包含工序" in path["edges"]
    # 在更小的跳数预算内不能覆盖全部必经实体。
    assert not retrieve(ontology, concepts, max_hops=path["hops"] - 1)["valid_paths"]


def test_required_middle_entity_prevents_shortcut():
    # A-D 是首尾捷径，但用户要求 B 和 C 时必须选择 A-B-C-D。
    ontology = {
        "object_types": [{"id": name, "name": name, "data_properties": []} for name in "ABCD"],
        "relation_types": [
            {"name": a + b, "source_object_type_id": a, "target_object_type_id": b}
            for a, b in [("A", "D"), ("A", "B"), ("B", "C"), ("C", "D")]
        ],
    }
    retrieve = load_semantic_retrieval()
    assert retrieve(ontology, ["A", "D"])["valid_paths"][0]["hops"] == 1
    path = retrieve(ontology, ["A", "B", "C", "D"])["valid_paths"][0]
    assert path["hops"] == 3
    assert {node["name"] for node in path["nodes"]} == set("ABCD")
