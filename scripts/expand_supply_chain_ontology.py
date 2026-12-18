# -*- coding: utf-8 -*-
"""将供应链本体幂等扩展到 80 个实体，并同步离线实体清单。"""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY_PATH = ROOT / "ontology_backend" / "SupplyChain（供应链）.json"
ENTITIES_PATH = ROOT / "config" / "entities.json"


def make_object(index, name, table, fields, tags, comment):
    return {
        "id": f"sc_ext_object_{index:03d}",
        "name": name,
        "data_source": {
            "type": "data_view",
            "id": f"sc_ext_source_{index:03d}",
            "name": table,
        },
        "data_properties": [
            {
                "name": field,
                "display_name": label,
                "type": field_type,
                "comment": field_comment,
            }
            for field, label, field_type, field_comment in fields
        ],
        "primary_keys": ["id"],
        "display_key": next((field for field in ("name", "code", "document_no") if any(item[0] == field for item in fields)), "id"),
        "tags": tags,
        "comment": comment,
        "module_type": "object_type",
    }


def make_relation(index, name, source_id, target_id, source_field, target_field, tags, comment):
    return {
        "id": f"sc_ext_relation_{index:03d}",
        "name": name,
        "source_object_type_id": source_id,
        "target_object_type_id": target_id,
        "type": "direct",
        "mapping_rules": [{
            "source_property": {"name": source_field, "display_name": source_field},
            "target_property": {"name": target_field, "display_name": target_field},
        }],
        "tags": tags,
        "comment": comment,
        "module_type": "relation_type",
    }


ID = {
    "企业": "d7as8cns4dvhfhl3jf00", "产品": "d7as8nfs4dvhfhl3jf10",
    "产业": "d7as9ans4dvhfhl3jf20", "销售预测": "d7asfcfs4dvhfhl3jfb0",
    "生产计划": "d7ash5fs4dvhfhl3jfd0", "生产工单": "d7aslbfs4dvhfhl3jfj0",
    "物料清单": "d7ask0fs4dvhfhl3jfh0", "BOM明细": "d7askt7s4dvhfhl3jfi0",
    "工序": "d7asma7s4dvhfhl3jfl0", "工作中心": "d7asmk7s4dvhfhl3jfm0",
    "质量检验": "d7aso3fs4dvhfhl3jfp0", "销售订单行": "d7asp67s4dvhfhl3jfrg",
    "采购订单": "d7asphns4dvhfhl3jfsg", "发货单": "d7asq7ns4dvhfhl3jfug",
    "收货单": "d7asqjvs4dvhfhl3jfvg", "物料": "sc_ext_object_001",
    "仓库": "sc_ext_object_003", "库位": "sc_ext_object_004", "库存": "sc_ext_object_005",
    "批次": "sc_ext_object_007", "承运商": "sc_ext_object_008", "运输任务": "sc_ext_object_009",
    "设备": "sc_ext_object_010", "维护工单": "sc_ext_object_011", "质量缺陷": "sc_ext_object_012",
    "发票": "sc_ext_object_015", "风险事件": "sc_ext_object_017", "退货单": "sc_ext_object_018",
}


OBJECTS = [
    make_object(19, "供应商资质", "supplier_qualification", [
        ("id", "资质ID", "string", "资质记录唯一标识"), ("supplier_id", "供应商ID", "string", "供应商企业"),
        ("qualification_type", "资质类型", "string", "质量、环保、行业或安全认证"), ("certificate_no", "证书编号", "string", "认证证书编号"),
        ("issuer", "发证机构", "string", "资质签发机构"), ("valid_from", "生效日期", "date", "资质生效日期"),
        ("valid_to", "到期日期", "date", "资质到期日期"), ("status", "状态", "string", "有效、预警、过期或吊销"),
    ], ["采购", "合规"], "供应商准入所需资质证书"),
    make_object(20, "询价单", "request_for_quotation", [
        ("id", "询价单ID", "string", "询价单唯一标识"), ("document_no", "询价单号", "string", "询价业务编号"),
        ("buyer_company_id", "采购企业ID", "string", "发起询价的企业"), ("material_id", "物料ID", "string", "询价物料"),
        ("quantity", "询价数量", "decimal", "计划采购数量"), ("required_date", "需求日期", "date", "期望到货日期"),
        ("deadline", "报价截止时间", "datetime", "供应商报价截止时间"), ("status", "状态", "string", "草拟、发布、评审或关闭"),
    ], ["采购", "寻源"], "采购寻源询价单"),
    make_object(21, "供应商报价", "supplier_quote", [
        ("id", "报价ID", "string", "供应商报价唯一标识"), ("rfq_id", "询价单ID", "string", "对应询价单"),
        ("supplier_id", "供应商ID", "string", "报价供应商"), ("unit_price", "报价单价", "decimal", "供应商报价单价"),
        ("lead_time_days", "交付周期", "integer", "承诺交付天数"), ("minimum_order_qty", "最小起订量", "decimal", "最小采购数量"),
        ("valid_to", "报价有效期", "date", "报价有效截止日"), ("score", "评审得分", "decimal", "商务技术综合得分"),
        ("status", "状态", "string", "已提交、入围、中选或淘汰"),
    ], ["采购", "寻源"], "供应商对询价单的商务报价"),
    make_object(22, "采购申请", "purchase_requisition", [
        ("id", "采购申请ID", "string", "采购申请唯一标识"), ("document_no", "申请单号", "string", "采购申请编号"),
        ("plan_id", "生产计划ID", "string", "需求来源生产计划"), ("material_id", "物料ID", "string", "申请采购物料"),
        ("quantity", "申请数量", "decimal", "申请采购数量"), ("required_date", "需求日期", "date", "要求到货日期"),
        ("requester", "申请人", "string", "采购申请人"), ("priority", "优先级", "string", "普通、加急或紧急"),
        ("status", "状态", "string", "草拟、审批、已转订单或关闭"),
    ], ["采购", "计划"], "从生产和库存需求形成的采购申请"),
    make_object(23, "到货预约", "inbound_appointment", [
        ("id", "预约ID", "string", "到货预约唯一标识"), ("purchase_order_id", "采购订单ID", "string", "对应采购订单"),
        ("warehouse_id", "仓库ID", "string", "计划收货仓库"), ("vehicle_no", "车牌号", "string", "送货车辆号牌"),
        ("driver_name", "司机", "string", "送货司机姓名"), ("appointment_time", "预约时间", "datetime", "计划到仓时间"),
        ("dock_no", "月台号", "string", "预约卸货月台"), ("status", "状态", "string", "预约、到场、卸货或完成"),
    ], ["采购", "仓储"], "采购到货月台预约"),
    make_object(24, "入库单", "warehouse_receipt", [
        ("id", "入库单ID", "string", "仓库入库单唯一标识"), ("document_no", "入库单号", "string", "入库业务编号"),
        ("appointment_id", "预约ID", "string", "对应到货预约"), ("receipt_id", "收货单ID", "string", "对应采购收货单"),
        ("warehouse_id", "仓库ID", "string", "实际入库仓库"), ("received_at", "入库时间", "datetime", "实物入库时间"),
        ("operator", "操作人", "string", "入库操作人员"), ("status", "状态", "string", "待上架、上架中或完成"),
    ], ["仓储", "入库"], "采购收货后的仓库入库单"),
    make_object(25, "出库单", "warehouse_issue", [
        ("id", "出库单ID", "string", "仓库出库单唯一标识"), ("document_no", "出库单号", "string", "出库业务编号"),
        ("shipment_id", "发货单ID", "string", "对应销售发货单"), ("warehouse_id", "仓库ID", "string", "发货仓库"),
        ("issued_at", "出库时间", "datetime", "实物出库时间"), ("picker", "拣货人", "string", "拣货操作人员"),
        ("package_count", "包装件数", "integer", "出库包装件数"), ("status", "状态", "string", "待拣货、复核、装车或完成"),
    ], ["仓储", "出库"], "销售履约仓库出库单"),
    make_object(26, "调拨单", "stock_transfer", [
        ("id", "调拨单ID", "string", "库存调拨唯一标识"), ("document_no", "调拨单号", "string", "调拨业务编号"),
        ("source_warehouse_id", "来源仓库ID", "string", "调出仓库"), ("target_location_id", "目标库位ID", "string", "调入目标库位"),
        ("material_id", "物料ID", "string", "调拨物料"), ("quantity", "调拨数量", "decimal", "计划调拨数量"),
        ("planned_date", "计划日期", "date", "计划调拨日期"), ("status", "状态", "string", "申请、审批、在途、完成或取消"),
    ], ["仓储", "库存"], "跨仓或跨库位库存调拨"),
    make_object(27, "盘点任务", "cycle_count", [
        ("id", "盘点任务ID", "string", "盘点任务唯一标识"), ("warehouse_id", "仓库ID", "string", "盘点仓库"),
        ("location_id", "库位ID", "string", "盘点库位"), ("count_type", "盘点类型", "string", "循环、抽盘或全盘"),
        ("planned_date", "计划盘点日", "date", "计划盘点日期"), ("book_qty", "账面数量", "decimal", "系统库存数量"),
        ("counted_qty", "实盘数量", "decimal", "现场盘点数量"), ("variance_qty", "差异数量", "decimal", "盘盈盘亏数量"),
        ("status", "状态", "string", "计划、盘点中、复核或完成"),
    ], ["仓储", "库存"], "库存周期盘点与差异复核"),
    make_object(28, "库存预留", "inventory_reservation", [
        ("id", "预留ID", "string", "库存预留唯一标识"), ("inventory_id", "库存ID", "string", "被预留库存"),
        ("sales_order_line_id", "销售订单行ID", "string", "销售需求来源"), ("work_order_id", "生产工单ID", "string", "生产需求来源"),
        ("quantity", "预留数量", "decimal", "锁定库存数量"), ("reserved_at", "预留时间", "datetime", "库存锁定时间"),
        ("expires_at", "失效时间", "datetime", "预留自动释放时间"), ("status", "状态", "string", "有效、已消耗、已释放或过期"),
    ], ["库存", "履约"], "销售或生产需求的库存锁定"),
    make_object(29, "需求计划", "demand_plan", [
        ("id", "需求计划ID", "string", "需求计划唯一标识"), ("product_id", "产品ID", "string", "计划产品"),
        ("forecast_id", "销售预测ID", "string", "来源销售预测"), ("period", "计划周期", "string", "周、月或季度"),
        ("gross_demand", "毛需求", "decimal", "未经抵扣的需求量"), ("confirmed_demand", "确认需求", "decimal", "已确认客户需求量"),
        ("net_demand", "净需求", "decimal", "库存与在途抵扣后需求"), ("status", "状态", "string", "草拟、评审、冻结或发布"),
    ], ["计划", "需求"], "预测与订单合并后的需求计划"),
    make_object(30, "主生产计划", "master_production_schedule", [
        ("id", "主生产计划ID", "string", "MPS 唯一标识"), ("demand_plan_id", "需求计划ID", "string", "来源需求计划"),
        ("production_plan_id", "生产计划ID", "string", "对应生产计划"), ("period", "计划周期", "string", "主计划时间桶"),
        ("planned_qty", "计划产量", "decimal", "主生产计划数量"), ("available_to_promise", "可承诺量", "decimal", "ATP 可承诺数量"),
        ("frozen_until", "冻结日期", "date", "计划冻结区截止日"), ("status", "状态", "string", "草拟、确认、冻结或执行"),
    ], ["计划", "生产"], "需求驱动的主生产计划"),
    make_object(31, "排产任务", "production_schedule", [
        ("id", "排产任务ID", "string", "排产任务唯一标识"), ("mps_id", "主生产计划ID", "string", "来源主生产计划"),
        ("work_order_id", "生产工单ID", "string", "执行生产工单"), ("work_center_id", "工作中心ID", "string", "排产工作中心"),
        ("scheduled_start", "计划开始", "datetime", "计划开工时间"), ("scheduled_end", "计划结束", "datetime", "计划完工时间"),
        ("sequence", "排程序号", "integer", "资源上的加工顺序"), ("status", "状态", "string", "已排程、已下达、执行中或完成"),
    ], ["生产", "排程"], "工单到工作中心的有限能力排程"),
    make_object(32, "生产报工", "production_report", [
        ("id", "报工ID", "string", "生产报工唯一标识"), ("work_order_id", "生产工单ID", "string", "报工生产工单"),
        ("operation_id", "工序ID", "string", "报工工序"), ("equipment_id", "设备ID", "string", "实际加工设备"),
        ("reported_qty", "报工数量", "decimal", "本次完成数量"), ("scrap_qty", "报废数量", "decimal", "本次报废数量"),
        ("labor_hours", "人工工时", "decimal", "实际人工小时"), ("machine_hours", "机器工时", "decimal", "实际机器小时"),
        ("reported_at", "报工时间", "datetime", "生产报工时间"), ("operator", "操作人", "string", "报工人员"),
    ], ["生产", "执行"], "工单工序的产量与工时反馈"),
    make_object(33, "停机事件", "downtime_event", [
        ("id", "停机事件ID", "string", "停机事件唯一标识"), ("equipment_id", "设备ID", "string", "停机设备"),
        ("work_order_id", "生产工单ID", "string", "受影响生产工单"), ("reason_code", "原因代码", "string", "故障、换线、缺料或计划停机"),
        ("started_at", "开始时间", "datetime", "停机开始时间"), ("ended_at", "结束时间", "datetime", "停机结束时间"),
        ("duration_minutes", "停机分钟", "integer", "停机持续分钟数"), ("production_loss", "产量损失", "decimal", "停机造成的产量损失"),
        ("status", "状态", "string", "发生中、已恢复或待分析"),
    ], ["生产", "设备"], "设备停机及生产影响记录"),
    make_object(34, "设备点检", "equipment_inspection", [
        ("id", "点检ID", "string", "设备点检唯一标识"), ("equipment_id", "设备ID", "string", "被点检设备"),
        ("maintenance_order_id", "维护工单ID", "string", "异常转维护工单"), ("inspection_type", "点检类型", "string", "日检、周检或专项点检"),
        ("inspected_at", "点检时间", "datetime", "实际点检时间"), ("inspector", "点检人", "string", "执行点检人员"),
        ("result", "点检结果", "string", "正常、关注或异常"), ("meter_reading", "仪表读数", "decimal", "关键监测读数"),
        ("remarks", "备注", "text", "点检异常说明"),
    ], ["设备", "维护"], "设备预防性点检记录"),
    make_object(35, "备件", "spare_part", [
        ("id", "备件ID", "string", "备件唯一标识"), ("name", "备件名称", "string", "设备备件名称"),
        ("material_id", "物料ID", "string", "对应物料主数据"), ("equipment_id", "适用设备ID", "string", "主要适用设备"),
        ("part_number", "零件号", "string", "制造商备件号"), ("criticality", "关键度", "string", "一般、重要或关键"),
        ("unit_cost", "单位成本", "decimal", "备件标准成本"), ("lead_time_days", "采购提前期", "integer", "备件采购提前期"),
        ("status", "状态", "string", "启用、替代或停用"),
    ], ["设备", "备件"], "生产设备维修备件目录"),
    make_object(36, "备件库存", "spare_part_inventory", [
        ("id", "备件库存ID", "string", "备件库存唯一标识"), ("spare_part_id", "备件ID", "string", "库存备件"),
        ("warehouse_id", "仓库ID", "string", "备件存放仓库"), ("quantity", "现有数量", "decimal", "备件当前库存"),
        ("reserved_qty", "预留数量", "decimal", "维护工单预留数量"), ("reorder_point", "再订货点", "decimal", "触发补货库存水平"),
        ("max_stock", "最高库存", "decimal", "备件最大库存"), ("updated_at", "更新时间", "datetime", "库存更新时间"),
    ], ["设备", "库存"], "维修备件库存与补货参数"),
    make_object(37, "不合格品", "nonconformance", [
        ("id", "不合格品ID", "string", "不合格记录唯一标识"), ("defect_id", "质量缺陷ID", "string", "来源质量缺陷"),
        ("lot_id", "批次ID", "string", "不合格批次"), ("document_no", "不合格单号", "string", "NCR 业务编号"),
        ("quantity", "不合格数量", "decimal", "不合格品数量"), ("disposition", "处置决定", "string", "返工、返修、报废、退货或让步"),
        ("responsible_dept", "责任部门", "string", "问题责任部门"), ("created_at", "创建时间", "datetime", "不合格记录时间"),
        ("status", "状态", "string", "隔离、评审、处置或关闭"),
    ], ["质量", "追溯"], "质量缺陷形成的不合格品处置记录"),
    make_object(38, "纠正预防措施", "corrective_action", [
        ("id", "措施ID", "string", "CAPA 唯一标识"), ("nonconformance_id", "不合格品ID", "string", "来源不合格记录"),
        ("inspection_id", "质量检验ID", "string", "关联质量检验"), ("action_type", "措施类型", "string", "纠正、预防或纠正预防"),
        ("root_cause", "根因", "text", "根因分析结论"), ("action_plan", "行动计划", "text", "具体整改行动"),
        ("owner", "责任人", "string", "措施负责人"), ("due_date", "完成期限", "date", "计划完成日期"),
        ("effectiveness", "有效性", "string", "待验证、有效或无效"), ("status", "状态", "string", "制定、执行、验证或关闭"),
    ], ["质量", "改进"], "不合格问题的纠正与预防措施"),
    make_object(39, "供应商整改", "supplier_corrective_action", [
        ("id", "整改ID", "string", "供应商整改唯一标识"), ("capa_id", "措施ID", "string", "关联内部 CAPA"),
        ("supplier_id", "供应商ID", "string", "整改责任供应商"), ("request_no", "整改要求编号", "string", "SCAR 业务编号"),
        ("problem_statement", "问题描述", "text", "要求供应商整改的问题"), ("response_due", "回复期限", "date", "供应商回复截止日期"),
        ("response", "整改回复", "text", "供应商提交的整改方案"), ("verified_at", "验证时间", "datetime", "整改效果验证时间"),
        ("status", "状态", "string", "已发出、待回复、验证中或关闭"),
    ], ["质量", "供应商"], "供应商质量问题整改闭环"),
    make_object(40, "客户投诉", "customer_complaint", [
        ("id", "投诉ID", "string", "客户投诉唯一标识"), ("customer_id", "客户ID", "string", "投诉客户企业"),
        ("product_id", "产品ID", "string", "投诉产品"), ("return_order_id", "退货单ID", "string", "关联退货单"),
        ("complaint_no", "投诉编号", "string", "客户投诉业务编号"), ("complaint_type", "投诉类型", "string", "质量、交付、服务或账务"),
        ("severity", "严重度", "string", "一般、重要或重大"), ("description", "投诉描述", "text", "客户反馈详情"),
        ("received_at", "受理时间", "datetime", "投诉受理时间"), ("status", "状态", "string", "受理、调查、处理、回访或关闭"),
    ], ["客户", "质量"], "客户产品与服务投诉"),
    make_object(41, "服务工单", "service_order", [
        ("id", "服务工单ID", "string", "售后服务工单唯一标识"), ("complaint_id", "投诉ID", "string", "来源客户投诉"),
        ("product_id", "产品ID", "string", "服务产品"), ("service_type", "服务类型", "string", "远程支持、现场维修、换货或巡检"),
        ("assigned_to", "处理人", "string", "服务工程师"), ("opened_at", "开单时间", "datetime", "服务工单创建时间"),
        ("resolved_at", "解决时间", "datetime", "问题解决时间"), ("sla_hours", "SLA小时", "integer", "承诺解决时长"),
        ("customer_rating", "客户评分", "decimal", "服务满意度评分"), ("status", "状态", "string", "待派单、处理中、待确认或关闭"),
    ], ["客户", "服务"], "客户投诉派生的售后服务任务"),
    make_object(42, "物流节点", "tracking_event", [
        ("id", "物流节点ID", "string", "物流轨迹事件唯一标识"), ("transport_order_id", "运输任务ID", "string", "所属运输任务"),
        ("event_type", "节点类型", "string", "提货、到站、离站、派送、签收或异常"), ("location", "位置", "string", "事件发生地点"),
        ("event_time", "发生时间", "datetime", "轨迹事件时间"), ("status_code", "状态代码", "string", "承运商状态码"),
        ("temperature", "温度", "decimal", "冷链监控温度"), ("exception_code", "异常代码", "string", "延误、破损或温控异常"),
        ("description", "节点说明", "text", "物流事件详情"),
    ], ["物流", "追踪"], "运输任务的时间序列轨迹节点"),
    make_object(43, "运输路线", "transport_route", [
        ("id", "路线ID", "string", "运输路线唯一标识"), ("transport_order_id", "运输任务ID", "string", "采用该路线的运输任务"),
        ("carrier_id", "承运商ID", "string", "运营路线的承运商"), ("route_code", "路线编码", "string", "物流路线业务编码"),
        ("origin", "起点", "string", "路线起运地"), ("destination", "终点", "string", "路线目的地"),
        ("distance_km", "距离", "decimal", "路线里程"), ("standard_hours", "标准时长", "decimal", "标准运输小时数"),
        ("risk_level", "路线风险", "string", "路线综合风险等级"), ("status", "状态", "string", "启用、受限或停用"),
    ], ["物流", "网络"], "承运商运输路线与时效基线"),
    make_object(44, "预算", "budget", [
        ("id", "预算ID", "string", "预算唯一标识"), ("company_id", "企业ID", "string", "预算责任企业"),
        ("budget_type", "预算类型", "string", "采购、生产、物流、维护或质量"), ("fiscal_year", "财年", "integer", "预算所属财年"),
        ("period", "期间", "string", "月度、季度或年度"), ("budget_amount", "预算金额", "decimal", "批准预算金额"),
        ("committed_amount", "承诺金额", "decimal", "已承诺未发生金额"), ("actual_amount", "实际金额", "decimal", "实际发生金额"),
        ("status", "状态", "string", "草拟、批准、执行或关闭"),
    ], ["财务", "预算"], "供应链业务预算控制"),
    make_object(45, "成本记录", "cost_record", [
        ("id", "成本记录ID", "string", "成本记录唯一标识"), ("budget_id", "预算ID", "string", "归属预算"),
        ("work_order_id", "生产工单ID", "string", "生产成本对象"), ("maintenance_order_id", "维护工单ID", "string", "维护成本对象"),
        ("cost_type", "成本类型", "string", "材料、人工、制造、物流、质量或维护"), ("amount", "金额", "decimal", "实际成本金额"),
        ("occurred_date", "发生日期", "date", "成本发生日期"), ("cost_center", "成本中心", "string", "财务成本中心"),
        ("source_document", "来源单据", "string", "成本来源业务单据"),
    ], ["财务", "成本"], "生产与供应链活动实际成本"),
    make_object(46, "应收账款", "account_receivable", [
        ("id", "应收ID", "string", "应收账款唯一标识"), ("invoice_id", "发票ID", "string", "对应销项发票"),
        ("customer_id", "客户ID", "string", "应收客户企业"), ("original_amount", "原始金额", "decimal", "初始应收金额"),
        ("outstanding_amount", "未收金额", "decimal", "当前未结清金额"), ("due_date", "到期日", "date", "约定收款日期"),
        ("aging_days", "账龄天数", "integer", "应收账龄"), ("risk_level", "信用风险", "string", "低、中、高风险"),
        ("status", "状态", "string", "未到期、逾期、部分收款或结清"),
    ], ["财务", "应收"], "销售发票形成的客户应收账款"),
    make_object(47, "应付账款", "account_payable", [
        ("id", "应付ID", "string", "应付账款唯一标识"), ("invoice_id", "发票ID", "string", "对应进项发票"),
        ("supplier_id", "供应商ID", "string", "应付供应商企业"), ("original_amount", "原始金额", "decimal", "初始应付金额"),
        ("outstanding_amount", "未付金额", "decimal", "当前未结清金额"), ("due_date", "到期日", "date", "约定付款日期"),
        ("aging_days", "账龄天数", "integer", "应付账龄"), ("payment_priority", "付款优先级", "string", "普通、优先或冻结"),
        ("status", "状态", "string", "未到期、到期、部分付款或结清"),
    ], ["财务", "应付"], "采购发票形成的供应商应付账款"),
    make_object(48, "合规要求", "compliance_requirement", [
        ("id", "合规要求ID", "string", "合规要求唯一标识"), ("industry_id", "产业ID", "string", "适用产业"),
        ("code", "要求编码", "string", "法规或标准条款编码"), ("name", "要求名称", "string", "法规标准名称"),
        ("requirement_type", "要求类型", "string", "质量、环保、贸易、安全或数据"), ("jurisdiction", "适用地区", "string", "国家或地区"),
        ("effective_date", "生效日期", "date", "要求生效日期"), ("mandatory", "强制性", "string", "强制或推荐"),
        ("status", "状态", "string", "草案、生效、修订或废止"),
    ], ["合规", "风险"], "供应链适用法规与行业标准"),
    make_object(49, "合规评估", "compliance_assessment", [
        ("id", "评估ID", "string", "合规评估唯一标识"), ("requirement_id", "合规要求ID", "string", "评估依据要求"),
        ("company_id", "企业ID", "string", "被评估企业"), ("assessment_date", "评估日期", "date", "合规评估日期"),
        ("assessor", "评估人", "string", "评估责任人或机构"), ("score", "得分", "decimal", "合规评估得分"),
        ("finding_count", "问题数", "integer", "发现不符合项数量"), ("result", "评估结论", "string", "通过、有条件通过或不通过"),
        ("next_review_date", "复评日期", "date", "下一次评估日期"), ("status", "状态", "string", "计划、执行、整改或关闭"),
    ], ["合规", "评估"], "企业或供应商合规评估结果"),
    make_object(50, "业务连续性预案", "continuity_plan", [
        ("id", "预案ID", "string", "业务连续性预案唯一标识"), ("company_id", "企业ID", "string", "预案责任企业"),
        ("risk_event_id", "风险事件ID", "string", "触发或覆盖的风险事件"), ("code", "预案编码", "string", "BCP 预案编号"),
        ("name", "预案名称", "string", "连续性预案名称"), ("scenario", "适用场景", "string", "供应中断、物流中断、停产、灾害或系统故障"),
        ("recovery_time_hours", "恢复时间目标", "integer", "RTO 小时数"), ("minimum_capacity_rate", "最低产能比例", "decimal", "应急最低保障产能"),
        ("last_drill_date", "最近演练日", "date", "最近一次演练日期"), ("owner", "负责人", "string", "预案负责人"),
        ("status", "状态", "string", "草拟、批准、启用或失效"),
    ], ["风险", "连续性"], "重大供应链中断应急与恢复预案"),
]


for obj in OBJECTS:
    ID[obj["name"]] = obj["id"]


RELATION_SPECS = [
    (40, "供应商持有资质", "供应商资质", "企业", "supplier_id", "id", ["采购", "合规"]),
    (41, "询价单询购物料", "询价单", "物料", "material_id", "id", ["采购", "寻源"]),
    (42, "企业发起询价", "企业", "询价单", "id", "buyer_company_id", ["采购", "寻源"]),
    (43, "询价单收到报价", "询价单", "供应商报价", "id", "rfq_id", ["采购", "寻源"]),
    (44, "报价来自供应商", "供应商报价", "企业", "supplier_id", "id", ["采购", "寻源"]),
    (45, "采购申请对应物料", "采购申请", "物料", "material_id", "id", ["采购", "计划"]),
    (46, "采购申请来源生产计划", "采购申请", "生产计划", "plan_id", "id", ["采购", "计划"]),
    (47, "到货预约对应采购订单", "到货预约", "采购订单", "purchase_order_id", "id", ["采购", "仓储"]),
    (48, "到货预约进入仓库", "到货预约", "仓库", "warehouse_id", "id", ["采购", "仓储"]),
    (49, "入库单来源预约", "入库单", "到货预约", "appointment_id", "id", ["仓储", "入库"]),
    (50, "入库单进入仓库", "入库单", "仓库", "warehouse_id", "id", ["仓储", "入库"]),
    (51, "入库单对应收货单", "入库单", "收货单", "receipt_id", "id", ["仓储", "采购"]),
    (52, "出库单对应发货单", "出库单", "发货单", "shipment_id", "id", ["仓储", "出库"]),
    (53, "出库单来自仓库", "出库单", "仓库", "warehouse_id", "id", ["仓储", "出库"]),
    (54, "调拨单调出仓库", "调拨单", "仓库", "source_warehouse_id", "id", ["仓储", "库存"]),
    (55, "调拨单调入库位", "调拨单", "库位", "target_location_id", "id", ["仓储", "库存"]),
    (56, "盘点任务检查仓库", "盘点任务", "仓库", "warehouse_id", "id", ["仓储", "库存"]),
    (57, "盘点任务检查库位", "盘点任务", "库位", "location_id", "id", ["仓储", "库存"]),
    (58, "库存产生预留", "库存", "库存预留", "id", "inventory_id", ["库存", "履约"]),
    (59, "库存预留保障销售订单行", "库存预留", "销售订单行", "sales_order_line_id", "id", ["库存", "销售"]),
    (60, "库存预留保障生产工单", "库存预留", "生产工单", "work_order_id", "id", ["库存", "生产"]),
    (61, "需求计划对应产品", "需求计划", "产品", "product_id", "id", ["计划", "需求"]),
    (62, "需求计划汇总销售预测", "需求计划", "销售预测", "forecast_id", "id", ["计划", "需求"]),
    (63, "主生产计划承接需求计划", "主生产计划", "需求计划", "demand_plan_id", "id", ["计划", "生产"]),
    (64, "主生产计划细化生产计划", "主生产计划", "生产计划", "production_plan_id", "id", ["计划", "生产"]),
    (65, "排产任务来源主生产计划", "排产任务", "主生产计划", "mps_id", "id", ["生产", "排程"]),
    (66, "排产任务安排生产工单", "排产任务", "生产工单", "work_order_id", "id", ["生产", "排程"]),
    (67, "排产任务占用工作中心", "排产任务", "工作中心", "work_center_id", "id", ["生产", "排程"]),
    (68, "生产报工反馈工单", "生产报工", "生产工单", "work_order_id", "id", ["生产", "执行"]),
    (69, "生产报工反馈工序", "生产报工", "工序", "operation_id", "id", ["生产", "执行"]),
    (70, "生产报工使用设备", "生产报工", "设备", "equipment_id", "id", ["生产", "设备"]),
    (71, "停机事件发生于设备", "停机事件", "设备", "equipment_id", "id", ["生产", "设备"]),
    (72, "停机事件影响工单", "停机事件", "生产工单", "work_order_id", "id", ["生产", "设备"]),
    (73, "设备接受点检", "设备", "设备点检", "id", "equipment_id", ["设备", "维护"]),
    (74, "设备点检触发维护", "设备点检", "维护工单", "maintenance_order_id", "id", ["设备", "维护"]),
    (75, "备件对应物料", "备件", "物料", "material_id", "id", ["设备", "备件"]),
    (76, "备件适配设备", "备件", "设备", "equipment_id", "id", ["设备", "备件"]),
    (77, "备件拥有库存", "备件", "备件库存", "id", "spare_part_id", ["设备", "库存"]),
    (78, "备件库存存放仓库", "备件库存", "仓库", "warehouse_id", "id", ["设备", "库存"]),
    (79, "不合格品来源质量缺陷", "不合格品", "质量缺陷", "defect_id", "id", ["质量", "追溯"]),
    (80, "不合格品关联批次", "不合格品", "批次", "lot_id", "id", ["质量", "追溯"]),
    (81, "纠正预防措施处理不合格品", "纠正预防措施", "不合格品", "nonconformance_id", "id", ["质量", "改进"]),
    (82, "纠正预防措施关联检验", "纠正预防措施", "质量检验", "inspection_id", "id", ["质量", "改进"]),
    (83, "供应商整改承接措施", "供应商整改", "纠正预防措施", "capa_id", "id", ["质量", "供应商"]),
    (84, "供应商整改责任企业", "供应商整改", "企业", "supplier_id", "id", ["质量", "供应商"]),
    (85, "客户提出投诉", "客户投诉", "企业", "customer_id", "id", ["客户", "质量"]),
    (86, "客户投诉涉及产品", "客户投诉", "产品", "product_id", "id", ["客户", "质量"]),
    (87, "客户投诉产生退货", "客户投诉", "退货单", "return_order_id", "id", ["客户", "质量"]),
    (88, "服务工单处理投诉", "服务工单", "客户投诉", "complaint_id", "id", ["客户", "服务"]),
    (89, "服务工单服务产品", "服务工单", "产品", "product_id", "id", ["客户", "服务"]),
    (90, "运输任务产生物流节点", "运输任务", "物流节点", "id", "transport_order_id", ["物流", "追踪"]),
    (91, "运输路线由承运商运营", "运输路线", "承运商", "carrier_id", "id", ["物流", "网络"]),
    (92, "运输路线用于运输任务", "运输路线", "运输任务", "transport_order_id", "id", ["物流", "网络"]),
    (93, "企业编制预算", "企业", "预算", "id", "company_id", ["财务", "预算"]),
    (94, "成本记录归属预算", "成本记录", "预算", "budget_id", "id", ["财务", "成本"]),
    (95, "成本记录归集生产工单", "成本记录", "生产工单", "work_order_id", "id", ["财务", "生产"]),
    (96, "成本记录归集维护工单", "成本记录", "维护工单", "maintenance_order_id", "id", ["财务", "维护"]),
    (97, "应收账款来源发票", "应收账款", "发票", "invoice_id", "id", ["财务", "应收"]),
    (98, "应收账款对应客户", "应收账款", "企业", "customer_id", "id", ["财务", "客户"]),
    (99, "应付账款来源发票", "应付账款", "发票", "invoice_id", "id", ["财务", "应付"]),
    (100, "应付账款对应供应商", "应付账款", "企业", "supplier_id", "id", ["财务", "供应商"]),
    (101, "产业适用合规要求", "产业", "合规要求", "id", "industry_id", ["合规", "风险"]),
    (102, "合规评估依据要求", "合规评估", "合规要求", "requirement_id", "id", ["合规", "评估"]),
    (103, "合规评估检查企业", "合规评估", "企业", "company_id", "id", ["合规", "评估"]),
    (104, "企业制定连续性预案", "业务连续性预案", "企业", "company_id", "id", ["风险", "连续性"]),
    (105, "连续性预案应对风险", "业务连续性预案", "风险事件", "risk_event_id", "id", ["风险", "连续性"]),
    (106, "物料清单对应产品", "物料清单", "产品", "product_id", "id", ["产品", "BOM"]),
    (107, "BOM明细分配工序", "BOM明细", "工序", "operation_id", "id", ["生产", "BOM"]),
    (108, "调拨单调拨物料", "调拨单", "物料", "material_id", "id", ["仓储", "库存"]),
]


RELATIONS = [
    make_relation(index, name, ID[source], ID[target], source_field, target_field, tags, name)
    for index, name, source, target, source_field, target_field, tags in RELATION_SPECS
]
for relation in RELATIONS:
    if relation["id"] == "sc_ext_relation_090":
        relation["optional_target"] = True


def upsert_by_id(existing, additions):
    additions_by_id = {item["id"]: item for item in additions}
    result = [additions_by_id.pop(item["id"], item) for item in existing]
    result.extend(additions_by_id.values())
    return result


def main():
    ontology = json.loads(ONTOLOGY_PATH.read_text(encoding="utf-8"))
    obsolete_relation_ids = {"d7av467s4dvhfhl3jgc0", "d7av72ns4dvhfhl3jgf0", "d7avh07s4dvhfhl3jgv0"}
    ontology["relation_types"] = [
        relation for relation in ontology["relation_types"] if relation["id"] not in obsolete_relation_ids
    ]
    ontology["object_types"] = upsert_by_id(ontology["object_types"], OBJECTS)
    ontology["relation_types"] = upsert_by_id(ontology["relation_types"], RELATIONS)
    for relation in ontology["relation_types"]:
        if relation["id"] == "d7avep7s4dvhfhl3jgq0":
            relation["mapping_rules"][0]["source_property"]["name"] = "sales_order_id"
    ONTOLOGY_PATH.write_text(json.dumps(ontology, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    entities = json.loads(ENTITIES_PATH.read_text(encoding="utf-8"))
    entities["id"] = ontology.get("id", entities.get("id"))
    entities["name"] = ontology.get("name", entities.get("name"))
    entities["object_types"] = [{"name": item["name"]} for item in ontology["object_types"]]
    ENTITIES_PATH.write_text(json.dumps(entities, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"objects={len(ontology['object_types'])} relations={len(ontology['relation_types'])}")


if __name__ == "__main__":
    main()