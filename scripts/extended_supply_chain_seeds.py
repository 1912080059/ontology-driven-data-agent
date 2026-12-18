# -*- coding: utf-8 -*-
"""80 实体供应链场景的第二批跨域演示数据。"""
from datetime import timedelta


def build_extended_seeds(today, now, this_month):
    day = lambda value: value.isoformat()
    return {
        "supplier_qualification": [
            {"id": "sq001", "supplier_id": "c002", "qualification_type": "质量认证", "certificate_no": "ISO9001-C002", "issuer": "国际认证中心", "valid_from": day(today - timedelta(days=300)), "valid_to": day(today + timedelta(days=65)), "status": "预警"},
            {"id": "sq002", "supplier_id": "c004", "qualification_type": "环保认证", "certificate_no": "ISO14001-C004", "issuer": "绿色制造联盟", "valid_from": day(today - timedelta(days=120)), "valid_to": day(today + timedelta(days=610)), "status": "有效"},
        ],
        "request_for_quotation": [
            {"id": "rfq001", "document_no": "RFQ-2026-001", "buyer_company_id": "c001", "material_id": "m001", "quantity": 1200, "required_date": day(today + timedelta(days=30)), "deadline": now + timedelta(days=3), "status": "评审"},
        ],
        "supplier_quote": [
            {"id": "quote001", "rfq_id": "rfq001", "supplier_id": "c002", "unit_price": 590, "lead_time_days": 18, "minimum_order_qty": 300, "valid_to": day(today + timedelta(days=20)), "score": 91.5, "status": "中选"},
            {"id": "quote002", "rfq_id": "rfq001", "supplier_id": "c004", "unit_price": 575, "lead_time_days": 26, "minimum_order_qty": 500, "valid_to": day(today + timedelta(days=20)), "score": 84.0, "status": "入围"},
        ],
        "purchase_requisition": [
            {"id": "pr001", "document_no": "PR-2026-001", "plan_id": "pp001", "material_id": "m001", "quantity": 800, "required_date": day(today + timedelta(days=25)), "requester": "计划部", "priority": "加急", "status": "审批"},
        ],
        "inbound_appointment": [
            {"id": "ia001", "purchase_order_id": "po001", "warehouse_id": "wh001", "vehicle_no": "粤B-A2601", "driver_name": "陈师傅", "appointment_time": now + timedelta(days=1), "dock_no": "D03", "status": "预约"},
        ],
        "warehouse_receipt": [
            {"id": "wr001", "document_no": "WR-2026-001", "appointment_id": "ia001", "receipt_id": "rc001", "warehouse_id": "wh001", "received_at": now - timedelta(days=2), "operator": "仓管员A", "status": "完成"},
        ],
        "warehouse_issue": [
            {"id": "wi001", "document_no": "WI-2026-001", "shipment_id": "sh001", "warehouse_id": "wh002", "issued_at": now - timedelta(days=5), "picker": "拣货员B", "package_count": 10, "status": "完成"},
        ],
        "stock_transfer": [
            {"id": "st001", "document_no": "ST-2026-001", "source_warehouse_id": "wh001", "target_location_id": "loc002", "material_id": "m001", "quantity": 100, "planned_date": day(today + timedelta(days=2)), "status": "审批"},
        ],
        "cycle_count": [
            {"id": "cc001", "warehouse_id": "wh001", "location_id": "loc001", "count_type": "循环盘点", "planned_date": day(today), "book_qty": 500, "counted_qty": 497, "variance_qty": -3, "status": "复核"},
        ],
        "inventory_reservation": [
            {"id": "ir001", "inventory_id": "inv001", "sales_order_line_id": "sol002", "work_order_id": "wo001", "quantity": 50, "reserved_at": now - timedelta(hours=4), "expires_at": now + timedelta(days=3), "status": "有效"},
        ],
        "demand_plan": [
            {"id": "dp001", "product_id": "p001", "forecast_id": "sf001", "period": this_month.strftime("%Y-%m"), "gross_demand": 150, "confirmed_demand": 80, "net_demand": 120, "status": "发布"},
        ],
        "master_production_schedule": [
            {"id": "mps001", "demand_plan_id": "dp001", "production_plan_id": "pp001", "period": this_month.strftime("%Y-%m"), "planned_qty": 120, "available_to_promise": 35, "frozen_until": day(today + timedelta(days=7)), "status": "冻结"},
        ],
        "production_schedule": [
            {"id": "ps001", "mps_id": "mps001", "work_order_id": "wo001", "work_center_id": "wc001", "scheduled_start": now + timedelta(days=1), "scheduled_end": now + timedelta(days=3), "sequence": 10, "status": "已下达"},
        ],
        "operation": [
            {"id": "op001", "routing_id": "rt001", "work_center_id": "wc001", "sequence": 10, "description": "主板贴片", "setup_time": 30, "runtime": 12},
            {"id": "op002", "routing_id": "rt001", "work_center_id": "wc002", "sequence": 20, "description": "整机组装", "setup_time": 15, "runtime": 25},
        ],
        "production_report": [
            {"id": "rep001", "work_order_id": "wo001", "operation_id": "op001", "equipment_id": "eq001", "reported_qty": 28, "scrap_qty": 2, "labor_hours": 16, "machine_hours": 12.5, "reported_at": now - timedelta(hours=2), "operator": "班组A"},
        ],
        "downtime_event": [
            {"id": "dt001", "equipment_id": "eq001", "work_order_id": "wo001", "reason_code": "设备故障", "started_at": now - timedelta(hours=10), "ended_at": now - timedelta(hours=4), "duration_minutes": 360, "production_loss": 8, "status": "已恢复"},
        ],
        "equipment_inspection": [
            {"id": "ei001", "equipment_id": "eq001", "maintenance_order_id": "mo001", "inspection_type": "日检", "inspected_at": now - timedelta(hours=12), "inspector": "设备员A", "result": "异常", "meter_reading": 8.6, "remarks": "贴装精度偏移"},
        ],
        "spare_part": [
            {"id": "sp001", "name": "贴片机吸嘴组件", "material_id": "m002", "equipment_id": "eq001", "part_number": "NZ-X900-01", "criticality": "关键", "unit_cost": 3200, "lead_time_days": 45, "status": "启用"},
        ],
        "spare_part_inventory": [
            {"id": "spi001", "spare_part_id": "sp001", "warehouse_id": "wh001", "quantity": 2, "reserved_qty": 1, "reorder_point": 2, "max_stock": 6, "updated_at": now},
        ],
        "nonconformance": [
            {"id": "nc001", "defect_id": "qd001", "lot_id": "lot002", "document_no": "NCR-2026-001", "quantity": 2, "disposition": "返工", "responsible_dept": "制造部", "created_at": now - timedelta(days=1), "status": "处置"},
        ],
        "corrective_action": [
            {"id": "capa001", "nonconformance_id": "nc001", "inspection_id": "qi001", "action_type": "纠正预防", "root_cause": "电源模块波动与测试覆盖不足", "action_plan": "加严来料抽检并增加老化测试", "owner": "质量经理", "due_date": day(today + timedelta(days=14)), "effectiveness": "待验证", "status": "执行"},
        ],
        "supplier_corrective_action": [
            {"id": "scar001", "capa_id": "capa001", "supplier_id": "c002", "request_no": "SCAR-2026-001", "problem_statement": "主板批次性能波动", "response_due": day(today + timedelta(days=7)), "response": "调整制程参数并增加全检", "status": "验证中"},
        ],
        "customer_complaint": [
            {"id": "cmp001", "customer_id": "c010", "product_id": "p001", "return_order_id": "ro001", "complaint_no": "CMP-2026-001", "complaint_type": "质量", "severity": "重要", "description": "高负载下出现性能异常", "received_at": now - timedelta(days=3), "status": "处理"},
        ],
        "service_order": [
            {"id": "srv001", "complaint_id": "cmp001", "product_id": "p001", "service_type": "现场维修", "assigned_to": "工程师李", "opened_at": now - timedelta(days=2), "sla_hours": 48, "customer_rating": 4.5, "status": "处理中"},
        ],
        "tracking_event": [
            {"id": "te001", "transport_order_id": "to001", "event_type": "提货", "location": "深圳", "event_time": now - timedelta(days=5), "status_code": "PICKED", "description": "货物已提取"},
            {"id": "te002", "transport_order_id": "to001", "event_type": "签收", "location": "北京", "event_time": now - timedelta(days=3), "status_code": "DELIVERED", "description": "客户已签收"},
        ],
        "transport_route": [
            {"id": "route001", "transport_order_id": "to001", "carrier_id": "car001", "route_code": "SZX-BJS-01", "origin": "深圳", "destination": "北京", "distance_km": 2150, "standard_hours": 48, "risk_level": "中", "status": "启用"},
        ],
        "budget": [
            {"id": "bud001", "company_id": "c001", "budget_type": "生产维护", "fiscal_year": today.year, "period": "年度", "budget_amount": 5000000, "committed_amount": 1200000, "actual_amount": 980000, "status": "执行"},
        ],
        "cost_record": [
            {"id": "cost001", "budget_id": "bud001", "work_order_id": "wo001", "maintenance_order_id": "mo001", "cost_type": "维护", "amount": 18000, "occurred_date": day(today), "cost_center": "CC-01", "source_document": "mo001"},
        ],
        "account_receivable": [
            {"id": "ar001", "invoice_id": "invc001", "customer_id": "c010", "original_amount": 1356000, "outstanding_amount": 556000, "due_date": day(today + timedelta(days=40)), "aging_days": 20, "risk_level": "中", "status": "部分收款"},
        ],
        "account_payable": [
            {"id": "ap001", "invoice_id": "invc002", "supplier_id": "c002", "original_amount": 339000, "outstanding_amount": 189000, "due_date": day(today + timedelta(days=45)), "aging_days": 15, "payment_priority": "优先", "status": "部分付款"},
        ],
        "compliance_requirement": [
            {"id": "comp001", "industry_id": "ind001", "code": "ISO-28000", "name": "供应链安全管理体系", "requirement_type": "安全", "jurisdiction": "全球", "effective_date": day(today - timedelta(days=365)), "mandatory": "推荐", "status": "生效"},
        ],
        "compliance_assessment": [
            {"id": "ca001", "requirement_id": "comp001", "company_id": "c001", "assessment_date": day(today - timedelta(days=10)), "assessor": "内审组", "score": 86.5, "finding_count": 3, "result": "有条件通过", "next_review_date": day(today + timedelta(days=90)), "status": "整改"},
        ],
        "continuity_plan": [
            {"id": "bcp001", "company_id": "c001", "risk_event_id": "risk001", "code": "BCP-SUP-001", "name": "关键主板断供应急预案", "scenario": "供应中断", "recovery_time_hours": 72, "minimum_capacity_rate": 60, "last_drill_date": day(today - timedelta(days=30)), "owner": "供应链总监", "status": "批准"},
        ],
    }