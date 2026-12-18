# -*- coding: utf-8 -*-
"""根据本体 JSON（SupplyChain（供应链）.json）在本地 MySQL 建演示库。

用法（项目根目录）：python scripts/seed_yuyi_db.py --database yuyi_synth
- 建库并在空库建表；已有表时默认拒绝覆盖，--force-rebuild 才删除重建
- 按 80 个 object_type 的 data_properties 建表
- 为寻源、计划、采购、仓储、物流、生产、质量、设备、服务、财务、合规和风险多跳场景灌入样例数据
- --legacy-baseline 仅用于在独立库复现 2026-09-21 的 120 行历史评测数据
"""
import json
import argparse
import re
import sys
from datetime import timedelta
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "ontology_backend"))
from db_config import get_db_config  # noqa: E402
from extended_supply_chain_seeds import build_extended_seeds  # noqa: E402
from seed_clock import apply_seed, resolve_anchor_date, resolve_anchor_datetime  # noqa: E402

TYPE_MAP = {
    "string": "VARCHAR(255)",
    "decimal": "DECIMAL(18,2)",
    "integer": "INT",
    "datetime": "DATETIME",
    "date": "DATE",
    "text": "TEXT",
}

SEED = apply_seed()
TODAY = resolve_anchor_date()
THIS_MONTH = TODAY.replace(day=5)
LAST_MONTH = (TODAY.replace(day=1) - timedelta(days=1)).replace(day=10)
NOW = resolve_anchor_datetime()


def d(x):
    return x.isoformat()


# 演示数据：键是表名，值是行 dict 列表；不存在的列会被自动过滤
SEEDS = {
    "industry": [
        {"id": "ind001", "name": "服务器", "parent_id": None},
        {"id": "ind002", "name": "存储", "parent_id": None},
        {"id": "ind003", "name": "物流服务", "parent_id": None},
        {"id": "ind004", "name": "电子制造", "parent_id": None},
        {"id": "ind005", "name": "设备维护服务", "parent_id": None},
        {"id": "ind006", "name": "通信服务", "parent_id": None},
    ],
    "company": [
        {"id": "c001", "name": "超聚变", "fund_trans_3_month": 5000000, "legal_person_id": "per001", "industry_id": "ind001"},
        {"id": "c002", "name": "富士康", "fund_trans_3_month": 3000000, "legal_person_id": "per002", "industry_id": "ind004"},
        {"id": "c003", "name": "顺丰供应链", "fund_trans_3_month": 800000, "legal_person_id": "per003", "industry_id": "ind003"},
        {"id": "c004", "name": "华星电子元器件", "fund_trans_3_month": 1200000, "legal_person_id": "per004", "industry_id": "ind004"},
        {"id": "c005", "name": "精工设备服务", "fund_trans_3_month": 600000, "legal_person_id": "per005", "industry_id": "ind005"},
        {"id": "c010", "name": "中国移动", "fund_trans_3_month": 9000000, "legal_person_id": "per006", "industry_id": "ind006"},
    ],
    "person": [
        {"id": "per001", "name": "张伟", "age": 45, "cert_no": "110101197901010011"},
        {"id": "per002", "name": "演示法人-富士康"},
        {"id": "per003", "name": "演示法人-顺丰供应链"},
        {"id": "per004", "name": "演示法人-华星电子元器件"},
        {"id": "per005", "name": "演示法人-精工设备服务"},
        {"id": "per006", "name": "演示法人-中国移动"},
    ],
    "product": [
        {"id": "p001", "name": "FusionServer 2288", "company_id": "c001", "industry_id": "ind001"},
        {"id": "p002", "name": "OceanStor 5300", "company_id": "c001", "industry_id": "ind002"},
        {"id": "p003", "name": "FusionPoD 液冷机柜", "company_id": "c001", "industry_id": "ind001"},
    ],
    "material": [
        {"id": "m001", "name": "服务器主板", "material_code": "MAT-MB-001", "category": "原材料", "specification": "M8 双路主板", "uom": "块", "standard_cost": 600, "lead_time_days": 20, "safety_stock": 300, "status": "启用"},
        {"id": "m002", "name": "高效电源模块", "material_code": "MAT-PSU-002", "category": "原材料", "specification": "2000W 铂金电源", "uom": "个", "standard_cost": 850, "lead_time_days": 15, "safety_stock": 200, "status": "启用"},
        {"id": "m003", "name": "企业级固态盘", "material_code": "MAT-SSD-003", "category": "原材料", "specification": "3.84TB NVMe", "uom": "块", "standard_cost": 700, "lead_time_days": 28, "safety_stock": 500, "status": "启用"},
    ],
    "bill_of_material": [
        {"id": "bom001", "product_id": "p001", "version": "V1.0", "bom_type": "生产", "effective_date": d(TODAY - timedelta(days=180)), "expiry_date": d(TODAY + timedelta(days=545))},
        {"id": "bom002", "product_id": "p002", "version": "V1.0", "bom_type": "生产", "effective_date": d(TODAY - timedelta(days=180)), "expiry_date": d(TODAY + timedelta(days=545))},
    ],
    "bom_item": [
        {"id": "bi001", "bom_id": "bom001", "material_id": "m001", "operation_id": "op001", "level": 1, "quantity": 1, "uom": "块"},
        {"id": "bi002", "bom_id": "bom001", "material_id": "m002", "operation_id": "op002", "level": 1, "quantity": 2, "uom": "个"},
        {"id": "bi003", "bom_id": "bom002", "material_id": "m003", "operation_id": "op002", "level": 1, "quantity": 12, "uom": "块"},
    ],
    "sales_forecast": [
        {"id": "sf001", "product_id": "p001", "forecast_date": d(THIS_MONTH + timedelta(days=30)), "quantity": 120, "probability": 0.82, "source": "客户需求汇总"},
        {"id": "sf002", "product_id": "p002", "forecast_date": d(THIS_MONTH + timedelta(days=30)), "quantity": 65, "probability": 0.70, "source": "S&OP"},
    ],
    "customer_requirement": [
        {"id": "cr001", "customer_id": "c010", "product_id": "p001", "forecast_id": "sf001", "required_date": d(THIS_MONTH + timedelta(days=35)), "quantity": 80, "priority": "高", "confidence": 0.9, "status": "转预测"},
        {"id": "cr002", "customer_id": "c010", "product_id": "p002", "forecast_id": "sf002", "required_date": d(THIS_MONTH + timedelta(days=45)), "quantity": 30, "priority": "中", "confidence": 0.7, "status": "已确认"},
    ],
    "sales_order": [
        {"id": "so001", "company_id": "c010", "order_date": d(LAST_MONTH), "promised_date": d(LAST_MONTH + timedelta(days=20)), "total_amount": 1200000, "status": "已发货", "priority": "高"},
        {"id": "so002", "company_id": "c010", "order_date": d(THIS_MONTH), "promised_date": d(THIS_MONTH + timedelta(days=25)), "total_amount": 860000, "status": "运输中", "priority": "高"},
        {"id": "so003", "company_id": "c010", "order_date": d(THIS_MONTH + timedelta(days=3)), "promised_date": d(THIS_MONTH + timedelta(days=30)), "total_amount": 450000, "status": "备货中", "priority": "中"},
    ],
    "sales_order_line": [
        # 上月：p001 卖 100 台；本月：p001 只卖 30 台（下滑），p002 平稳
        {"id": "sol001", "sales_order_id": "so001", "product_id": "p001", "quantity": 100, "unit_price": 12000, "amount": 1200000, "status": "已发货"},
        {"id": "sol002", "sales_order_id": "so002", "product_id": "p001", "quantity": 30, "unit_price": 12000, "amount": 360000, "status": "运输中"},
        {"id": "sol003", "sales_order_id": "so002", "product_id": "p002", "quantity": 25, "unit_price": 20000, "amount": 500000, "status": "运输中"},
        {"id": "sol004", "sales_order_id": "so003", "product_id": "p002", "quantity": 22, "unit_price": 20000, "amount": 440000, "status": "备货中"},
    ],
    "shipment": [
        {"id": "sh001", "sales_order_id": "so001", "carrier": "顺丰", "tracking_no": "SF1001", "ship_date": d(LAST_MONTH + timedelta(days=15)), "status": "已签收"},
        {"id": "sh002", "sales_order_id": "so002", "carrier": "德邦", "tracking_no": "DB2002", "ship_date": d(THIS_MONTH + timedelta(days=8)), "status": "运输中-延迟"},
    ],
    "carrier": [
        {"id": "car001", "company_id": "c003", "name": "顺丰供应链", "service_level": "加急", "on_time_rate": 97.5, "damage_rate": 0.2, "status": "合作"},
    ],
    "transport_order": [
        {"id": "to001", "shipment_id": "sh001", "carrier_id": "car001", "origin": "深圳", "destination": "北京", "planned_arrival": THIS_MONTH, "actual_arrival": THIS_MONTH, "distance_km": 2150, "freight_cost": 18000, "status": "已签收"},
        {"id": "to002", "shipment_id": "sh002", "carrier_id": "car001", "origin": "东莞", "destination": "上海", "planned_arrival": THIS_MONTH + timedelta(days=12), "distance_km": 1450, "freight_cost": 12000, "status": "延迟"},
    ],
    "work_order": [
        {"id": "wo001", "product_id": "p001", "sales_order_line_id": "sol002", "planned_qty": 30, "start_date": d(THIS_MONTH), "status": "已完工", "priority": "高", "routing_id": "rt001"},
        {"id": "wo002", "product_id": "p002", "sales_order_line_id": "sol004", "planned_qty": 22, "start_date": d(THIS_MONTH + timedelta(days=4)), "status": "生产中", "priority": "中", "routing_id": "rt002"},
    ],
    "wip": [
        {"id": "wip001", "work_order_id": "wo002", "material_id": "m003", "quantity": 22, "current_operation": "op004", "quality_status": "在检"},
    ],
    "routing": [
        {"id": "rt001", "product_id": "p001", "version": "V1"},
        {"id": "rt002", "product_id": "p002", "version": "V1"},
    ],
    "work_center": [
        {"id": "wc001", "name": "SMT 贴片车间", "capacity": 160, "cost_center": "CC-01", "calendar": "5x8"},
        {"id": "wc002", "name": "整机组装车间", "capacity": 200, "cost_center": "CC-02", "calendar": "6x8"},
    ],
    "equipment": [
        {"id": "eq001", "work_center_id": "wc001", "name": "高速贴片机 A1", "model": "SMT-X900", "serial_no": "EQ-SMT-001", "status": "维护", "oee": 76.5, "install_date": d(TODAY - timedelta(days=900)), "next_maintenance_date": d(TODAY + timedelta(days=7))},
        {"id": "eq002", "work_center_id": "wc002", "name": "自动装配线 B1", "model": "ASM-600", "serial_no": "EQ-ASM-002", "status": "运行", "oee": 88.2, "install_date": d(TODAY - timedelta(days=600)), "next_maintenance_date": d(TODAY + timedelta(days=20))},
    ],
    "maintenance_order": [
        {"id": "mo001", "equipment_id": "eq001", "supplier_id": "c005", "maintenance_type": "故障维修", "fault_level": "严重", "description": "贴装精度偏移导致停线", "opened_at": NOW - timedelta(hours=8), "downtime_hours": 6.5, "cost": 18000, "status": "处理中"},
        {"id": "mo002", "equipment_id": "eq002", "supplier_id": "c005", "maintenance_type": "预防保养", "fault_level": "一般", "description": "季度预防性保养", "opened_at": NOW - timedelta(days=2), "closed_at": NOW - timedelta(days=1), "downtime_hours": 2, "cost": 3500, "status": "已完成"},
    ],
    "quality_inspection": [
        {"id": "qi001", "work_order_id": "wo001", "result": "合格", "defect_rate": 0.5, "inspection_date": d(THIS_MONTH + timedelta(days=6))},
    ],
    "quality_defect": [
        {"id": "qd001", "inspection_id": "qi001", "lot_id": "lot002", "defect_code": "PERF-001", "defect_type": "性能", "severity": "主要", "quantity": 2, "root_cause": "电源模块批次波动", "disposition": "返工", "status": "已关闭"},
    ],
    "finished_goods": [
        {"id": "fg001", "work_order_id": "wo001", "product_id": "p001", "quantity": 30, "warehousing_date": d(THIS_MONTH + timedelta(days=7)), "quality_report_id": "qi001"},
    ],
    "purchase_order": [
        {"id": "po001", "supplier_id": "c002", "order_date": d(LAST_MONTH), "required_date": d(THIS_MONTH), "total_amount": 300000, "status": "已收货"},
        {"id": "po002", "supplier_id": "c002", "order_date": d(THIS_MONTH), "required_date": d(THIS_MONTH + timedelta(days=20)), "total_amount": 150000, "status": "在途"},
    ],
    "supplier_performance": [
        {"id": "sp001", "supplier_id": "c002", "period": THIS_MONTH.strftime("%Y-%m"), "on_time_rate": 92.0, "defect_rate": 1.8, "response_score": 88, "total_score": 89.5, "risk_level": "中", "evaluated_at": NOW},
        {"id": "sp002", "supplier_id": "c004", "period": THIS_MONTH.strftime("%Y-%m"), "on_time_rate": 78.0, "defect_rate": 4.6, "response_score": 65, "total_score": 70.2, "risk_level": "高", "evaluated_at": NOW},
    ],
    "supplier_contract": [
        {"id": "ct001", "contract_no": "SC-2026-001", "supplier_id": "c002", "material_id": "m001", "start_date": d(TODAY - timedelta(days=120)), "end_date": d(TODAY + timedelta(days=245)), "unit_price": 600, "committed_qty": 5000, "payment_terms": "月结60天", "status": "生效"},
        {"id": "ct002", "contract_no": "SC-2026-002", "supplier_id": "c004", "material_id": "m002", "start_date": d(TODAY - timedelta(days=60)), "end_date": d(TODAY + timedelta(days=305)), "unit_price": 850, "committed_qty": 3000, "payment_terms": "月结30天", "status": "生效"},
    ],
    "purchase_order_line": [
        {"id": "pol001", "purchase_order_id": "po001", "material_id": "m001", "quantity": 500, "received_qty": 500, "unit_price": 600, "status": "已收货"},
        {"id": "pol002", "purchase_order_id": "po002", "material_id": "m001", "quantity": 250, "received_qty": 0, "unit_price": 600, "status": "在途"},
    ],
    "receipt": [
        {"id": "rc001", "purchase_order_id": "po001", "receipt_date": d(THIS_MONTH - timedelta(days=2)), "quantity": 500, "quality_status": "合格"},
    ],
    "warehouse": [
        {"id": "wh001", "name": "深圳原材料中心仓", "company_id": "c001", "warehouse_type": "原料仓", "location": "深圳", "capacity": 10000, "used_capacity": 7200, "status": "运营"},
        {"id": "wh002", "name": "东莞成品仓", "company_id": "c001", "warehouse_type": "成品仓", "location": "东莞", "capacity": 5000, "used_capacity": 4100, "status": "运营"},
    ],
    "storage_location": [
        {"id": "loc001", "warehouse_id": "wh001", "location_code": "A-01-01", "zone": "存储区", "capacity": 1000, "temperature_zone": "常温", "status": "占用"},
        {"id": "loc002", "warehouse_id": "wh002", "location_code": "FG-02-03", "zone": "拣选区", "capacity": 500, "temperature_zone": "常温", "status": "占用"},
    ],
    "material_lot": [
        {"id": "lot001", "batch_no": "MB-202608-01", "material_id": "m001", "supplier_id": "c002", "production_date": d(TODAY - timedelta(days=30)), "expiry_date": d(TODAY + timedelta(days=335)), "quality_status": "合格", "trace_code": "TRACE-MB-001"},
        {"id": "lot002", "batch_no": "FG-2288-0801", "product_id": "p001", "production_date": d(TODAY - timedelta(days=5)), "quality_status": "待复核", "trace_code": "TRACE-FG-2288-001"},
    ],
    "inventory": [
        {"id": "inv001", "warehouse_id": "wh001", "location_id": "loc001", "material_id": "m001", "lot_id": "lot001", "quantity": 500, "available_qty": 420, "reserved_qty": 50, "frozen_qty": 30},
        {"id": "inv002", "warehouse_id": "wh002", "location_id": "loc002", "product_id": "p001", "lot_id": "lot002", "quantity": 30, "available_qty": 20, "reserved_qty": 8, "frozen_qty": 2},
    ],
    "inventory_transaction": [
        {"id": "it001", "inventory_id": "inv001", "transaction_type": "采购收货", "quantity": 500, "before_qty": 0, "after_qty": 500, "reference_type": "收货单", "reference_id": "rc001", "occurred_at": NOW - timedelta(days=2)},
        {"id": "it002", "inventory_id": "inv002", "transaction_type": "产成品入库", "quantity": 30, "before_qty": 0, "after_qty": 30, "reference_type": "生产工单", "reference_id": "wo001", "occurred_at": NOW - timedelta(days=1)},
    ],
    "material_requirement": [
        {"id": "mr001", "material_id": "m001", "required_qty": 300, "required_date": d(THIS_MONTH + timedelta(days=15)), "source_order_id": "so003", "plan_id": "pp001"},
    ],
    "production_plan": [
        {"id": "pp001", "plan_type": "MPS", "start_date": d(THIS_MONTH), "end_date": d(THIS_MONTH + timedelta(days=30)), "status": "执行中"},
    ],
    "sop_meeting": [
        {"id": "sop001", "meeting_date": d(THIS_MONTH + timedelta(days=2)), "status": "已结束",
         "participants": "供应链总监,销售VP,生产计划经理",
         "decisions": "关注服务器产品线需求下滑；跟进德邦物流延迟事件 pce001"},
    ],
    "trend": [
        {"id": "tr001", "name": "下行", "parent_id": None},
    ],
    "index": [
        {"id": "idx001", "name": "风险等级-高"},
    ],
    "tax_of_prod_event": [
        {"id": "tpe001", "name": "物流风险", "parent_id": None},
    ],
    "product_chain_event": [
        {"id": "pce001", "name": "德邦华东线路运输延迟(高风险)", "subject_product_id": "p001",
         "tax_of_prod_event_id": "tpe001", "trend_id": "tr001", "index_id": "idx001"},
    ],
    "invoice": [
        {"id": "invc001", "invoice_no": "INV-S-20260801", "invoice_type": "销项", "sales_order_id": "so001", "company_id": "c010", "amount": 1200000, "tax_amount": 156000, "issue_date": d(TODAY - timedelta(days=20)), "due_date": d(TODAY + timedelta(days=40)), "status": "部分结清"},
        {"id": "invc002", "invoice_no": "INV-P-20260802", "invoice_type": "进项", "purchase_order_id": "po001", "company_id": "c002", "amount": 300000, "tax_amount": 39000, "issue_date": d(TODAY - timedelta(days=15)), "due_date": d(TODAY + timedelta(days=45)), "status": "已入账"},
    ],
    "payment": [
        {"id": "pay001", "invoice_id": "invc001", "company_id": "c010", "payment_type": "收款", "amount": 800000, "paid_at": NOW - timedelta(days=3), "method": "银行转账", "transaction_no": "TXN-R-001", "status": "成功"},
        {"id": "pay002", "invoice_id": "invc002", "company_id": "c002", "payment_type": "付款", "amount": 150000, "paid_at": NOW - timedelta(days=1), "method": "银行转账", "transaction_no": "TXN-P-002", "status": "成功"},
    ],
    "risk_event": [
        {"id": "risk001", "name": "主板供应延迟风险", "company_id": "c001", "supplier_id": "c002", "material_id": "m001", "event_type": "供应", "severity": "高", "probability": 0.75, "impact_amount": 850000, "occurred_at": NOW - timedelta(days=2), "mitigation": "启用安全库存并协调替代产能", "status": "处置"},
        {"id": "risk002", "name": "电源模块批次质量波动", "company_id": "c001", "supplier_id": "c004", "material_id": "m002", "event_type": "质量", "severity": "中", "probability": 0.55, "impact_amount": 220000, "occurred_at": NOW - timedelta(days=1), "mitigation": "加严来料检验并冻结问题批次", "status": "监控"},
    ],
    "return_order": [
        {"id": "ro001", "return_no": "RMA-202608-001", "sales_order_id": "so001", "customer_id": "c010", "product_id": "p001", "quantity": 2, "reason": "性能异常", "received_date": d(TODAY - timedelta(days=1)), "disposition": "返修", "refund_amount": 24000, "status": "处置"},
    ],
}

SEEDS.update(build_extended_seeds(TODAY, NOW, THIS_MONTH))


def parse_args():
    parser = argparse.ArgumentParser(description="按本体创建供应链演示数据库")
    parser.add_argument("--database", help="目标数据库；默认使用 ONTOLOGY_DB_NAME")
    parser.add_argument("--force-rebuild", action="store_true", help="允许删除并重建已有的本体表")
    parser.add_argument("--legacy-baseline", action="store_true", help="复现旧版 120 行评测种子；必须指定独立数据库")
    return parser.parse_args()


def main():
    args = parse_args()
    if args.legacy_baseline and (not args.database or args.database == "yuyi"):
        raise ValueError("--legacy-baseline 必须指定非 yuyi 的独立数据库")
    print(f"数据种子 seed={SEED} anchor_date={TODAY.isoformat()} anchor_datetime={NOW.isoformat()}")
    ontology = json.load(open(ROOT / "ontology_backend" / "SupplyChain（供应链）.json", encoding="utf-8"))
    cfg = get_db_config()
    dbname = args.database or cfg.pop("database")
    cfg.pop("database", None)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", dbname):
        raise ValueError("数据库名只能包含英文字母、数字和下划线，且不能以数字开头")
    conn = pymysql.connect(**cfg, charset="utf8mb4", autocommit=True)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=%s", (dbname,))
    existing_tables = cur.fetchone()[0]
    if existing_tables and not args.force_rebuild:
        conn.close()
        raise RuntimeError(
            f"数据库 {dbname} 已有 {existing_tables} 张表；拒绝覆盖。"
            "如确需重建，请显式传入 --force-rebuild。"
        )
    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{dbname}` DEFAULT CHARACTER SET utf8mb4")
    cur.execute(f"USE `{dbname}`")

    table_cols = {}
    for ot in ontology["object_types"]:
        table = ot["data_source"]["name"]
        cols, seen = [], set()
        for p in ot["data_properties"]:
            name = p["name"]
            if name in seen:
                continue
            seen.add(name)
            cols.append((name, TYPE_MAP.get(p["type"], "VARCHAR(255)")))
        pk = ot.get("primary_keys") or []
        col_sql = ", ".join(f"`{n}` {t}" for n, t in cols)
        if pk:
            col_sql += ", PRIMARY KEY (" + ", ".join(f"`{k}`" for k in pk) + ")"
        if args.force_rebuild:
            cur.execute(f"DROP TABLE IF EXISTS `{table}`")
        cur.execute(f"CREATE TABLE `{table}` ({col_sql}) ENGINE=InnoDB")
        table_cols[table] = {n for n, _ in cols}
        print(f"建表 {table} ({len(cols)} 列)")

    seed_sets = {table: [dict(row) for row in rows] for table, rows in SEEDS.items()}
    if args.legacy_baseline:
        seed_sets["industry"] = [row for row in seed_sets["industry"] if row["id"] in {"ind001", "ind002"}]
        seed_sets["person"] = [row for row in seed_sets["person"] if row["id"] == "per001"]
        for row in seed_sets["company"]:
            if row["id"] != "c001":
                row.pop("legal_person_id", None)
                row.pop("industry_id", None)

    total = 0
    for table, rows in seed_sets.items():
        if table not in table_cols:
            print(f"跳过 {table}（本体中无此表）")
            continue
        cols_avail = table_cols[table]
        for row in rows:
            row = {k: v for k, v in row.items() if k in cols_avail}
            if "created_at" in cols_avail:
                row.setdefault("created_at", NOW)
            if "updated_at" in cols_avail:
                row.setdefault("updated_at", NOW)
            keys = list(row)
            sql = f"INSERT INTO `{table}` ({', '.join('`'+k+'`' for k in keys)}) VALUES ({', '.join(['%s']*len(keys))})"
            cur.execute(sql, [row[k] for k in keys])
            total += 1
    print(f"插入样例数据 {total} 行，完成。")

    for field in ("legal_person_id", "industry_id"):
        cur.execute(f"ALTER TABLE company ADD INDEX `idx_{field}` (`{field}`)")
    print("创建企业关联字段普通索引；关联一致性由应用与数据审计维护")

    # undo log 表（harden-write-path）
    cur.execute("""
        CREATE TABLE IF NOT EXISTS action_undo_log (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            action_id VARCHAR(128),
            table_name VARCHAR(128) NOT NULL,
            op_type VARCHAR(16) NOT NULL,
            snapshot_json MEDIUMTEXT NOT NULL,
            request_id VARCHAR(128),
            undone_at DATETIME NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    print("建表 action_undo_log")
    conn.close()


if __name__ == "__main__":
    main()
