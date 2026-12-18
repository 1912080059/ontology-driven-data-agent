# -*- coding: utf-8 -*-
"""增量种子数据：补齐外键关联 + 填充空表，构建可多跳查询的演示数据集。

原则：
- 只 UPDATE 为 NULL 的外键列、只 INSERT 不存在的 id（幂等，可重复执行）
- 不改动已有行的非空字段，不影响回归基线（超聚变/张伟/测试公司等）

关联链条（补齐后可走通）：
  person ←legal_person_id─ company ─industry_id→ industry
  company ←company_id─ product / sales_order
  sales_order ←─ sales_order_line ─product_id→ product
  sales_order_line ←─ work_order ─routing_id→ routing ←─ operation ─→ work_center
  work_order ←─ wip / quality_inspection / finished_goods
  product ←─ bill_of_material ←─ bom_item
  purchase_order(supplier_id→company) ←─ purchase_order_line / receipt
  product ←─ sales_forecast；production_plan ←─ material_requirement
"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ontology_backend"))

import pymysql  # noqa: E402
from db_config import get_db_config  # noqa: E402


def upsert(cur, table: str, rows: list[dict]) -> int:
    """按 id 幂等插入：已存在则跳过。返回实际插入行数。"""
    n = 0
    for row in rows:
        cur.execute(f"select 1 from `{table}` where id=%s", (row["id"],))
        if cur.fetchone():
            continue
        cols = ", ".join(f"`{c}`" for c in row)
        marks = ", ".join(["%s"] * len(row))
        cur.execute(f"insert into `{table}` ({cols}) values ({marks})", list(row.values()))
        n += 1
    return n


def fill_null(cur, table: str, col: str, mapping: dict[str, str]) -> int:
    """仅当该行外键列为 NULL 时回填。返回更新行数。"""
    n = 0
    for row_id, fk in mapping.items():
        cur.execute(f"update `{table}` set `{col}`=%s where id=%s and `{col}` is null", (fk, row_id))
        n += cur.rowcount
    return n


def main() -> None:
    conn = pymysql.connect(**get_db_config(), autocommit=False)
    cur = conn.cursor()
    report: list[str] = []

    # ── 1. 人员与行业 ──
    report.append(f"person +{upsert(cur, 'person', [
        {'id': 'per002', 'name': '李娜', 'age': 41, 'cert_no': '310101198301020022'},
        {'id': 'per003', 'name': '王强', 'age': 52, 'cert_no': '440101197401030033'},
        {'id': 'per004', 'name': '赵敏', 'age': 38, 'cert_no': '110108198601040044'},
    ])}")
    report.append(f"industry +{upsert(cur, 'industry', [
        {'id': 'ind003', 'name': '供应链物流', 'parent_id': None},
        {'id': 'ind004', 'name': '电子制造', 'parent_id': None},
    ])}")

    # ── 2. 回填 company 外键（张伟 → 超聚变）──
    report.append(f"company.legal_person_id ~{fill_null(cur, 'company', 'legal_person_id', {
        'c001': 'per001', 'c002': 'per002', 'c003': 'per003', 'comp_test_001': 'per004'})}")
    report.append(f"company.industry_id ~{fill_null(cur, 'company', 'industry_id', {
        'c001': 'ind001', 'c002': 'ind004', 'c003': 'ind003', 'comp_test_001': 'ind004'})}")

    # ── 3. 生产资源链：work_center → operation → routing ──
    report.append(f"work_center +{upsert(cur, 'work_center', [
        {'id': 'wc001', 'name': 'SMT 贴片车间', 'capacity': 160, 'cost_center': 'CC-01', 'calendar': '5x8'},
        {'id': 'wc002', 'name': '整机组装车间', 'capacity': 200, 'cost_center': 'CC-02', 'calendar': '6x8'},
        {'id': 'wc003', 'name': '整机测试车间', 'capacity': 120, 'cost_center': 'CC-03', 'calendar': '5x8'},
    ])}")
    report.append(f"operation +{upsert(cur, 'operation', [
        {'id': 'op001', 'routing_id': 'rt001', 'work_center_id': 'wc001', 'sequence': 10,
         'description': '主板贴片', 'setup_time': 30, 'runtime': 12},
        {'id': 'op002', 'routing_id': 'rt001', 'work_center_id': 'wc002', 'sequence': 20,
         'description': '整机组装', 'setup_time': 15, 'runtime': 25},
        {'id': 'op003', 'routing_id': 'rt001', 'work_center_id': 'wc003', 'sequence': 30,
         'description': '出厂测试', 'setup_time': 10, 'runtime': 40},
        {'id': 'op004', 'routing_id': 'rt002', 'work_center_id': 'wc002', 'sequence': 10,
         'description': '存储组装', 'setup_time': 20, 'runtime': 30},
        {'id': 'op005', 'routing_id': 'rt002', 'work_center_id': 'wc003', 'sequence': 20,
         'description': '存储老化测试', 'setup_time': 10, 'runtime': 60},
    ])}")
    report.append(f"capacity_plan +{upsert(cur, 'capacity_plan', [
        {'id': 'cp001', 'work_center_id': 'wc001', 'plan_date': '2026-07-20', 'available_hours': 160, 'utilized_hours': 130},
        {'id': 'cp002', 'work_center_id': 'wc002', 'plan_date': '2026-07-20', 'available_hours': 200, 'utilized_hours': 185},
        {'id': 'cp003', 'work_center_id': 'wc003', 'plan_date': '2026-07-20', 'available_hours': 120, 'utilized_hours': 96},
    ])}")

    # ── 4. BOM 链：bill_of_material → bom_item ──
    report.append(f"bill_of_material +{upsert(cur, 'bill_of_material', [
        {'id': 'bom001', 'product_id': 'p001', 'version': 'V1.0', 'bom_type': '生产',
         'effective_date': '2026-01-01', 'expiry_date': '2027-12-31'},
        {'id': 'bom002', 'product_id': 'p002', 'version': 'V1.0', 'bom_type': '生产',
         'effective_date': '2026-01-01', 'expiry_date': '2027-12-31'},
    ])}")
    report.append(f"bom_item +{upsert(cur, 'bom_item', [
        {'id': 'bi001', 'bom_id': 'bom001', 'material_id': 'm001', 'level': 1,
         'operation_id': 'op001', 'quantity': 1, 'uom': '块'},
        {'id': 'bi002', 'bom_id': 'bom001', 'material_id': 'm002', 'level': 1,
         'operation_id': 'op002', 'quantity': 2, 'uom': '个'},
        {'id': 'bi003', 'bom_id': 'bom002', 'material_id': 'm003', 'level': 1,
         'operation_id': 'op004', 'quantity': 12, 'uom': '块'},
    ])}")

    # ── 5. 采购链：purchase_order → line / receipt ──
    report.append(f"purchase_order +{upsert(cur, 'purchase_order', [
        {'id': 'po003', 'supplier_id': 'c002', 'order_date': '2026-07-01', 'required_date': '2026-07-20',
         'status': '部分收货', 'total_amount': 260000},
    ])}")
    report.append(f"purchase_order_line +{upsert(cur, 'purchase_order_line', [
        {'id': 'pol003', 'purchase_order_id': 'po003', 'material_id': 'm001', 'quantity': 500,
         'received_qty': 300, 'unit_price': 400, 'status': '部分收货'},
        {'id': 'pol004', 'purchase_order_id': 'po003', 'material_id': 'm003', 'quantity': 200,
         'received_qty': 0, 'unit_price': 700, 'status': '待收货'},
    ])}")
    report.append(f"receipt +{upsert(cur, 'receipt', [
        {'id': 'rc002', 'purchase_order_id': 'po003', 'receipt_date': '2026-07-15', 'quantity': 300,
         'quality_status': '合格'},
    ])}")

    # ── 6. 生产执行链：wip / quality_inspection / finished_goods ──
    report.append(f"wip +{upsert(cur, 'wip', [
        {'id': 'wip001', 'work_order_id': 'wo002', 'material_id': 'm003', 'quantity': 22,
         'current_operation': 'op004', 'quality_status': '在检'},
    ])}")
    report.append(f"quality_inspection +{upsert(cur, 'quality_inspection', [
        {'id': 'qi002', 'work_order_id': 'wo002', 'operation_id': 'op005', 'inspection_date': '2026-07-18',
         'result': '合格', 'defect_rate': 0.8},
    ])}")
    report.append(f"finished_goods +{upsert(cur, 'finished_goods', [
        {'id': 'fg002', 'work_order_id': 'wo001', 'product_id': 'p001', 'quantity': 30,
         'warehousing_date': '2026-07-20', 'quality_report_id': 'qi002'},
    ])}")

    # ── 7. 计划与预测：sales_forecast / material_requirement ──
    report.append(f"sales_forecast +{upsert(cur, 'sales_forecast', [
        {'id': 'sf001', 'product_id': 'p001', 'forecast_date': '2026-08-01', 'quantity': 120,
         'probability': 0.8, 'source': 'S&OP'},
        {'id': 'sf002', 'product_id': 'p002', 'forecast_date': '2026-08-01', 'quantity': 60,
         'probability': 0.7, 'source': 'S&OP'},
        {'id': 'sf003', 'product_id': 'p003', 'forecast_date': '2026-08-01', 'quantity': 15,
         'probability': 0.6, 'source': '销售提报'},
    ])}")
    report.append(f"material_requirement +{upsert(cur, 'material_requirement', [
        {'id': 'mr002', 'plan_id': 'pp001', 'material_id': 'm001', 'required_date': '2026-07-25',
         'required_qty': 200, 'requirement_type': '生产', 'source_order_id': 'wo002'},
    ])}")

    # ── 8. 事件链：company_event / product_chain_event 的分类树 ──
    report.append(f"tax_of_company_event +{upsert(cur, 'tax_of_company_event', [
        {'id': 'tce001', 'name': '融资事件', 'parent_id': None},
        {'id': 'tce002', 'name': '经营异常', 'parent_id': None},
    ])}")
    report.append(f"company_event +{upsert(cur, 'company_event', [
        {'id': 'ce001', 'name': '超聚变获得战略融资', 'subject_company_id': 'c001',
         'tax_of_company_event_id': 'tce001', 'index_id': 'idx001', 'trend_id': 'td001'},
    ])}")

    # ── 9. 客户企业 + 发给客户的销售订单（支撑「订单发给哪些客户」5 跳查询）──
    # 说明：sales_order.company_id 经「属于企业客户」映射到客户企业；
    #   so001-003 保持 company_id=c001 不动（TC002 基线依赖），此处只新增客户与订单。
    report.append(f"company(客户) +{upsert(cur, 'company', [
        {'id': 'c010', 'name': '中国移动', 'fund_trans_3_month': 9000000, 'industry_id': 'ind001'},
        {'id': 'c011', 'name': '中国电信', 'fund_trans_3_month': 7000000, 'industry_id': 'ind002'},
        {'id': 'c012', 'name': '招商银行', 'fund_trans_3_month': 6000000, 'industry_id': 'ind002'},
    ])}")
    report.append(f"sales_order(发给客户) +{upsert(cur, 'sales_order', [
        {'id': 'so010', 'company_id': 'c010', 'order_date': '2026-07-05', 'promised_date': '2026-07-28',
         'total_amount': 600000, 'status': '已发货', 'priority': '高'},
        {'id': 'so011', 'company_id': 'c011', 'order_date': '2026-07-08', 'promised_date': '2026-08-01',
         'total_amount': 400000, 'status': '运输中', 'priority': '中'},
        {'id': 'so012', 'company_id': 'c012', 'order_date': '2026-07-12', 'promised_date': '2026-08-05',
         'total_amount': 330000, 'status': '备货中', 'priority': '高'},
    ])}")
    report.append(f"sales_order_line(客户订单行) +{upsert(cur, 'sales_order_line', [
        {'id': 'sol010', 'sales_order_id': 'so010', 'product_id': 'p001', 'quantity': 50,
         'unit_price': 12000, 'amount': 600000, 'status': '已发货'},
        {'id': 'sol011', 'sales_order_id': 'so011', 'product_id': 'p002', 'quantity': 20,
         'unit_price': 20000, 'amount': 400000, 'status': '运输中'},
        {'id': 'sol012', 'sales_order_id': 'so012', 'product_id': 'p001', 'quantity': 15,
         'unit_price': 12000, 'amount': 180000, 'status': '备货中'},
        {'id': 'sol013', 'sales_order_id': 'so012', 'product_id': 'p003', 'quantity': 5,
         'unit_price': 30000, 'amount': 150000, 'status': '备货中'},
    ])}")

    # ── 10. 李娜→富士康(c002) 平行链：产品 + 发给客户的订单（支撑换人短路演示）──
    report.append(f"product(富士康) +{upsert(cur, 'product', [
        {'id': 'p010', 'name': '服务器主板 M8', 'company_id': 'c002', 'industry_id': 'ind004'},
        {'id': 'p011', 'name': '高速连接器 HSC', 'company_id': 'c002', 'industry_id': 'ind004'},
    ])}")
    report.append(f"sales_order(富士康发客户) +{upsert(cur, 'sales_order', [
        {'id': 'so020', 'company_id': 'c010', 'order_date': '2026-07-06', 'promised_date': '2026-07-26',
         'total_amount': 800000, 'status': '已发货', 'priority': '高'},
        {'id': 'so021', 'company_id': 'c012', 'order_date': '2026-07-09', 'promised_date': '2026-08-02',
         'total_amount': 250000, 'status': '运输中', 'priority': '中'},
    ])}")
    report.append(f"sales_order_line(富士康订单行) +{upsert(cur, 'sales_order_line', [
        {'id': 'sol020', 'sales_order_id': 'so020', 'product_id': 'p010', 'quantity': 200,
         'unit_price': 4000, 'amount': 800000, 'status': '已发货'},
        {'id': 'sol021', 'sales_order_id': 'so021', 'product_id': 'p011', 'quantity': 500,
         'unit_price': 500, 'amount': 250000, 'status': '运输中'},
    ])}")

    conn.commit()
    print("\n".join(report))

    # ── 验证：多跳链路各走一遍 ──
    checks = {
        "张伟名下企业": "select c.name from company c join person p on c.legal_person_id=p.id where p.name='张伟'",
        "销售订单→工单→质检": ("select so.id, wo.id, qi.result from sales_order so "
                          "join sales_order_line sol on sol.sales_order_id=so.id "
                          "join work_order wo on wo.sales_order_line_id=sol.id "
                          "left join quality_inspection qi on qi.work_order_id=wo.id"),
        "张伟名下企业产品→订单→客户(5跳)": ("select distinct cust.name from person p "
                          "join company c on c.legal_person_id=p.id "
                          "join product pr on pr.company_id=c.id "
                          "join sales_order_line sol on sol.product_id=pr.id "
                          "join sales_order so on sol.sales_order_id=so.id "
                          "join company cust on so.company_id=cust.id "
                          "where p.name='张伟'"),
        "李娜名下企业产品→订单→客户(5跳)": ("select distinct cust.name from person p "
                          "join company c on c.legal_person_id=p.id "
                          "join product pr on pr.company_id=c.id "
                          "join sales_order_line sol on sol.product_id=pr.id "
                          "join sales_order so on sol.sales_order_id=so.id "
                          "join company cust on so.company_id=cust.id "
                          "where p.name='李娜'"),
        "工艺路线→工序→工作中心": ("select r.id, o.description, wc.name from routing r "
                           "join operation o on o.routing_id=r.id "
                           "join work_center wc on o.work_center_id=wc.id limit 5"),
        "采购订单→收货": ("select po.id, pol.material_id, rc.quality_status from purchase_order po "
                     "join purchase_order_line pol on pol.purchase_order_id=po.id "
                     "left join receipt rc on rc.purchase_order_id=po.id"),
    }
    print("\n── 多跳验证 ──")
    for label, sql in checks.items():
        cur.execute(sql)
        rows = cur.fetchall()
        print(f"{label}: {len(rows)} 行 → {rows[:3]}")
    conn.close()


if __name__ == "__main__":
    main()
