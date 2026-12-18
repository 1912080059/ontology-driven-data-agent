"""Append a reproducible, connected demo dataset to the configured database.

Default is a read-only preview. --apply backs up all tables before inserting;
existing rows are never updated. All new IDs use demo26_ and are intentionally
visible to the normal UI, unlike bulk syn_ stress-test rows. No real people or
business transactions are represented by these fixtures.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from ontology_backend.db_config import get_db_config
from seed_yuyi_db import SEEDS, TODAY

PREFIX = "demo26_"
BRANDS = ["华辰", "云启", "星瀚", "启明", "远景", "智联", "天衡", "海川", "恒信", "博远", "睿达", "新程"]
ROLES = ["计算科技", "精密制造", "物流服务", "电子元件", "设备维护", "数智通信"]
PEOPLE = ["张三", "李四", "王五", "赵六", "陈晨", "刘洋", "林涛", "杨帆", "周宁", "吴越", "徐明", "孙悦"]


def sid(group, original):
    return f"{PREFIX}g{group:02d}_{original}"


def moment(day):
    return datetime.combine(day, time(9))


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"))


def dataset(existing, groups=12, orders_per_company=24, anchor=date(2026, 9, 24)):
    """Pure deterministic generator. Existing rows are reference targets only."""
    result = defaultdict(list)
    # The source fixture contains events up to month-end. Keep those events
    # historical relative to the new snapshot instead of future-dating receipts.
    delta = anchor - TODAY - timedelta(days=30)
    template_ids = {row['id'] for rows in SEEDS.values() for row in rows}
    for group in range(1, groups + 1):
        brand = BRANDS[(group - 1) % len(BRANDS)] + (str(group) if group > len(BRANDS) else "")
        local = {}
        for table, rows in SEEDS.items():
            local[table] = deepcopy(rows)
            for row in local[table]:
                for key, value in list(row.items()):
                    if isinstance(value, str) and value in template_ids:
                        row[key] = sid(group, value)
                    elif isinstance(value, (date, datetime)):
                        row[key] = value + delta
                    elif isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                        row[key] = date.fromisoformat(value) + delta
                if 'name' in row and table != 'person':
                    row['name'] = f"{brand}{row['name']}（演示）"
        for i, row in enumerate(local['company']):
            row['name'] = f"{brand}{ROLES[i]}（演示）"
        for i, row in enumerate(local['person']):
            row['name'] = PEOPLE[i] if group == 1 else f"{PEOPLE[(group+i-1)%12]}·演示{group:02d}{i+1}"
            row['age'] = 30 + (group * 3 + i) % 25
            row['cert_no'] = f"DEMO-NOT-REAL-{group:02d}-{i:02d}"
        local['operation'].append(dict(id=sid(group,'op003'),routing_id=sid(group,'rt002'),work_center_id=sid(group,'wc002'),sequence=10,description='存储设备组装（演示）',setup_time=15,runtime=25))
        local['wip'][0]['current_operation'] = sid(group, 'op003')
        local['sop_meeting'][0].update(production_plan_id=sid(group,'pp001'), decisions='演示决议：落实关联生产计划，复核供应、库存和交付风险。')
        local['capacity_plan'] = [dict(id=sid(group,f'cap{i:03d}'),work_center_id=sid(group,wc),plan_date=anchor-timedelta(days=day),available_hours=160,utilized_hours=100+day%40) for i,(wc,day) in enumerate(((w,d) for w in ('wc001','wc002') for d in range(0,360,30)),1)]
        local['tax_of_company_event'] = [dict(id=sid(group,'tce001'),name='供应与履约风险（演示）',parent_id=None)]
        local['company_event'] = [dict(id=sid(group,'ce001'),name=f'{brand}交付复核（演示）',subject_company_id=sid(group,'c001'),tax_of_company_event_id=sid(group,'tce001'),index_id=sid(group,'idx001'),trend_id=sid(group,'tr001'))]
        for rows in local.values():
            for row in rows:
                for key in ('document_no','invoice_no','contract_no','return_no','tracking_no','batch_no','trace_code','serial_no','certificate_no','transaction_no','complaint_no','request_no'):
                    if row.get(key):
                        row[key] = f"DEMO-{group:02d}-{row[key]}"
        for table, rows in local.items():
            result[table].extend(rows)

    # Existing companies get orders too; new documents keep deterministic IDs.
    companies = sorted([r for r in existing.get('company',[]) if not r['id'].startswith(('syn_',PREFIX))] + result['company'], key=lambda r:r['id'])
    for ci, company in enumerate(companies):
        group = ci % groups + 1
        # A different manufacturer supplies the customer company.
        if company['id'] == sid(group,'c001'):
            group = group % groups + 1
        token = hashlib.sha256(company['id'].encode()).hexdigest()[:12]
        for n in range(orders_per_company):
            ident = f"{PREFIX}s_{token}_{n:03d}"
            ordered = anchor - timedelta(days=(orders_per_company-1-n)*15)
            recent = (anchor-ordered).days < 30
            status = (['待确认','生产中','备货中','运输中','已完成','已取消'][(ci+n)%6] if recent else ('已取消' if n%13==0 else '已完成'))
            shipped = status in ('运输中','已完成')
            dispatch_day = min(ordered+timedelta(days=7),anchor)
            arrival_day = min(dispatch_day+timedelta(days=3),anchor)
            lines = []
            for j in range(3):
                qty = 2 + (ci*7+n*3+j*5)%60
                price = money([12000,20000,48000][j] * (Decimal('0.95') + Decimal((ci+n)%6)/100))
                line = dict(id=f'{ident}_l{j}',sales_order_id=ident,product_id=sid(group,f'p00{j+1}'),quantity=qty,unit_price=price,amount=qty*price,status=status)
                lines.append(line)
            total = sum(r['amount'] for r in lines)
            result['sales_order'].append(dict(id=ident,company_id=company['id'],order_date=ordered,required_date=ordered+timedelta(days=21),promised_date=ordered+timedelta(days=18),status=status,priority=['低','中','高','紧急'][n%4],total_amount=total,created_at=moment(ordered),updated_at=moment(anchor if recent else arrival_day)))
            result['sales_order_line'].extend(lines)
            if status not in ('已取消','待确认'):
                # One production chain per order; three products retain distinct lines.
                line=lines[0]; wo=ident+'_wo'; complete=line['quantity'] if shipped else line['quantity']//2
                result['work_order'].append(dict(id=wo,product_id=line['product_id'],sales_order_line_id=line['id'],routing_id=sid(group,'rt001'),planned_qty=line['quantity'],completed_qty=complete,start_date=ordered,end_date=dispatch_day if shipped else ordered+timedelta(days=16),priority='中',status='已完工' if shipped else '生产中'))
                result['production_report'].append(dict(id=ident+'_rep',work_order_id=wo,operation_id=sid(group,'op001'),equipment_id=sid(group,'eq001'),reported_qty=complete,scrap_qty=0,labor_hours=complete*2,machine_hours=complete,reported_at=moment(dispatch_day),operator='演示生产班组'))
                result['production_schedule'].append(dict(id=ident+'_sched',mps_id=sid(group,'mps001'),work_order_id=wo,work_center_id=sid(group,'wc001'),scheduled_start=moment(ordered),scheduled_end=moment(dispatch_day),sequence=n+1,status='已完成' if shipped else '执行中'))
                result['quality_inspection'].append(dict(id=ident+'_qi',work_order_id=wo,operation_id=sid(group,'op001'),result='合格',defect_rate=0,inspection_date=dispatch_day))
                if shipped:
                    result['finished_goods'].append(dict(id=ident+'_fg',work_order_id=wo,product_id=line['product_id'],quality_report_id=ident+'_qi',quantity=complete,warehousing_date=dispatch_day))
            if shipped:
                shipment=ident+'_sh'; transport=ident+'_to'
                result['shipment'].append(dict(id=shipment,sales_order_id=ident,carrier=f'{BRANDS[(group-1)%12]}物流（演示）',tracking_no='DEMO-'+ident,ship_date=dispatch_day,status='已签收' if status=='已完成' else '运输中'))
                result['transport_order'].append(dict(id=transport,shipment_id=shipment,carrier_id=sid(group,'car001'),origin='深圳',destination=['北京','上海','成都','武汉','杭州','西安'][ci%6],planned_arrival=moment(dispatch_day+timedelta(days=3)),actual_arrival=moment(arrival_day) if status=='已完成' else None,distance_km=500+(ci%6)*220,freight_cost=500+n*20,status='已签收' if status=='已完成' else '运输中'))
                result['warehouse_issue'].append(dict(id=ident+'_issue',document_no='DEMO-'+ident,shipment_id=shipment,warehouse_id=sid(group,'wh002'),issued_at=moment(dispatch_day),picker='演示仓管员',package_count=sum(x['quantity'] for x in lines),status='完成'))
                result['tracking_event'].append(dict(id=ident+'_track',transport_order_id=transport,event_type='签收' if status=='已完成' else '揽收',location='目的地' if status=='已完成' else '深圳',event_time=moment(arrival_day if status=='已完成' else dispatch_day),status_code='DELIVERED' if status=='已完成' else 'IN_TRANSIT',temperature=22,exception_code=None,description='演示物流节点'))
                result['transport_route'].append(dict(id=ident+'_route',transport_order_id=transport,carrier_id=sid(group,'car001'),route_code='DEMO-'+ident,origin='深圳',destination=['北京','上海','成都','武汉','杭州','西安'][ci%6],distance_km=500+(ci%6)*220,standard_hours=48,risk_level='低',status='启用'))
                add_invoice(result,ident,company['id'],total,dispatch_day,anchor,False,n)

    for group in range(1,groups+1):
        for n in range(24):
            ident=f'{PREFIX}p_g{group:02d}_{n:03d}'; ordered=anchor-timedelta(days=(23-n)*15)
            delivered=n<22; supplier=sid(group,'c002' if n%2==0 else 'c004')
            lines=[dict(id=f'{ident}_l{j}',purchase_order_id=ident,material_id=sid(group,f'm00{j+1}'),quantity=100+n*10+j*20,received_qty=(100+n*10+j*20) if delivered else 0,unit_price=money([600,850,700][j]),status='已收货' if delivered else '在途') for j in range(3)]
            total=sum(x['quantity']*x['unit_price'] for x in lines)
            result['purchase_order'].append(dict(id=ident,supplier_id=supplier,total_amount=total,order_date=ordered,required_date=ordered+timedelta(days=18),status='已收货' if delivered else '在途'))
            result['purchase_order_line'].extend(lines)
            if delivered:
                day=ordered+timedelta(days=12)
                result['receipt'].append(dict(id=ident+'_rc',purchase_order_id=ident,receipt_date=day,quantity=sum(x['quantity'] for x in lines),quality_status='合格'))
                result['inbound_appointment'].append(dict(id=ident+'_ap',purchase_order_id=ident,warehouse_id=sid(group,'wh001'),vehicle_no='DEMO-VEHICLE',driver_name='演示司机',appointment_time=moment(day),dock_no='D01',status='完成'))
                result['warehouse_receipt'].append(dict(id=ident+'_wr',document_no='DEMO-'+ident,appointment_id=ident+'_ap',receipt_id=ident+'_rc',warehouse_id=sid(group,'wh001'),received_at=moment(day),operator='演示仓管员',status='完成'))
                add_invoice(result,ident,supplier,total,day,anchor,True,n)
        # Twelve comparable monthly forecast / supplier performance snapshots.
        for n in range(12):
            day=anchor-timedelta(days=n*30)
            result['sales_forecast'].append(dict(id=f'{PREFIX}g{group:02d}_forecast{n:02d}',product_id=sid(group,'p001'),source='演示月度需求计划',quantity=100+group*5+(11-n)*8,probability=Decimal('0.85'),forecast_date=day))
            result['supplier_performance'].append(dict(id=f'{PREFIX}g{group:02d}_perf{n:02d}',supplier_id=sid(group,'c002'),period=day.strftime('%Y-%m'),on_time_rate=90+(n+group)%10,defect_rate=Decimal('0.5')+Decimal(n%4)/10,response_score=85+n%10,total_score=88+n%8,risk_level='低' if n%4 else '中',evaluated_at=moment(day)))
    add_stock_snapshots(result,existing,anchor)
    normalize(result,anchor)
    return dict(result)


def add_stock_snapshots(rows,existing,anchor):
    """Give every product/material a traceable stock snapshot, not a fake ledger."""
    warehouses={}
    for table in ('product','material'):
        entities=sorted([r for r in existing.get(table,[]) if not r['id'].startswith(('syn_',PREFIX))]+rows[table],key=lambda r:r['id'])
        for n,entity in enumerate(entities):
            group_match=re.match(r'demo26_g(\d+)_',entity['id'])
            owner=entity.get('company_id') or (sid(int(group_match[1]),'c001') if group_match else 'c001')
            token=hashlib.sha256((table+':'+entity['id']).encode()).hexdigest()[:12]
            ident=f'{PREFIX}stock_{token}'
            wid=f'{PREFIX}wh_'+hashlib.sha256(owner.encode()).hexdigest()[:12]
            warehouses.setdefault(wid,dict(id=wid,name='综合库存快照仓（演示）',company_id=owner,warehouse_type='综合仓',location='深圳',capacity=100000,used_capacity=0,status='运营'))
            quantity=200+(n%12)*50
            warehouses[wid]['used_capacity']+=quantity
            fields={table+'_id':entity['id']}
            rows['storage_location'].append(dict(id=ident+'_loc',warehouse_id=wid,location_code='DEMO-'+token,zone='成品区' if table=='product' else '原料区',capacity=2000,temperature_zone='常温',status='启用'))
            rows['material_lot'].append(dict(id=ident+'_lot',batch_no='DEMO-'+token,production_date=anchor-timedelta(days=20),expiry_date=anchor+timedelta(days=345),quality_status='合格',trace_code='DEMO-TRACE-'+token,**fields))
            rows['inventory'].append(dict(id=ident,warehouse_id=wid,location_id=ident+'_loc',lot_id=ident+'_lot',quantity=quantity,available_qty=quantity,reserved_qty=0,frozen_qty=0,updated_at=moment(anchor),**fields))
            rows['cycle_count'].append(dict(id=ident+'_count',warehouse_id=wid,location_id=ident+'_loc',count_type='期初盘点（演示）',planned_date=anchor,book_qty=quantity,counted_qty=quantity,variance_qty=0,status='完成'))
            rows['inventory_transaction'].append(dict(id=ident+'_opening',inventory_id=ident,transaction_type='期初入账',quantity=quantity,before_qty=0,after_qty=quantity,reference_type='期初盘点',reference_id=ident+'_count',occurred_at=moment(anchor)))
    rows['warehouse'].extend(warehouses.values())


def add_invoice(rows,order_id,company_id,total,issued,anchor,purchase,n):
    invoice=order_id+'_invoice'; due=issued+timedelta(days=30)
    paid=money(total * [Decimal('1'),Decimal('0.5'),Decimal('0')][n%3])
    state='已结清' if paid==total else ('部分结清' if paid else '未结清')
    rows['invoice'].append(dict(id=invoice,invoice_no='DEMO-'+invoice,invoice_type='进项' if purchase else '销项',purchase_order_id=order_id if purchase else None,sales_order_id=None if purchase else order_id,company_id=company_id,amount=total,tax_amount=money(total*Decimal('0.13')),issue_date=issued,due_date=due,status=state))
    if paid:
        rows['payment'].append(dict(id=order_id+'_pay',invoice_id=invoice,company_id=company_id,payment_type='付款' if purchase else '收款',amount=paid,paid_at=moment(min(issued+timedelta(days=15),anchor)),method='银行转账（演示）',transaction_no='DEMO-'+order_id,status='成功'))
    balance=total-paid; aging=max((anchor-due).days,0) if balance else 0
    row=dict(id=order_id+'_account',invoice_id=invoice,original_amount=total,outstanding_amount=balance,due_date=due,aging_days=aging,status=state)
    row['supplier_id' if purchase else 'customer_id']=company_id
    row['payment_priority' if purchase else 'risk_level']='高' if aging>90 else ('中' if aging else '低')
    rows['account_payable' if purchase else 'account_receivable'].append(row)


def normalize(rows,anchor):
    """Reconcile reused scenario fixtures as well as newly generated documents."""
    sales=defaultdict(Decimal); purchases=defaultdict(Decimal)
    for r in rows['sales_order_line']:
        r['amount']=money(r['quantity'])*money(r['unit_price']); sales[r['sales_order_id']]+=r['amount']
    for r in rows['purchase_order_line']:
        purchases[r['purchase_order_id']]+=money(r['quantity'])*money(r['unit_price'])
    for r in rows['sales_order']: r['total_amount']=sales[r['id']]
    for r in rows['purchase_order']: r['total_amount']=purchases[r['id']]
    invoices={r['id']:r for r in rows['invoice']}
    paid=defaultdict(Decimal)
    for r in rows['invoice']:
        r['amount']=(sales[r['sales_order_id']] if r.get('sales_order_id') else purchases[r['purchase_order_id']])
        r['tax_amount']=money(r['amount']*Decimal('0.13'))
    for r in rows['payment']:
        r['amount']=min(money(r['amount']),invoices[r['invoice_id']]['amount'])
        r['company_id']=invoices[r['invoice_id']]['company_id']; paid[r['invoice_id']]+=r['amount']
    for r in rows['invoice']:
        r['status']='已结清' if paid[r['id']]==r['amount'] else ('部分结清' if paid[r['id']] else '未结清')
    for table,field in [('account_receivable','customer_id'),('account_payable','supplier_id')]:
        for r in rows[table]:
            inv=invoices[r['invoice_id']]; r['original_amount']=inv['amount']; r['outstanding_amount']=inv['amount']-paid[inv['id']]
            r[field]=inv['company_id']; r['due_date']=inv['due_date']; r['status']=inv['status']
            r['aging_days']=max((anchor-r['due_date']).days,0) if r['outstanding_amount'] else 0
    for r in rows['work_order']:
        r.setdefault('completed_qty',r['planned_qty'] if r['status']=='已完工' else 0)
    for r in rows['inventory']:
        r['quantity']=sum(money(r.get(k,0)) for k in ('available_qty','reserved_qty','frozen_qty'))
    lookup={t:{r['id']:r for r in rs} for t,rs in rows.items()}
    for r in rows['work_order']:
        order=lookup['sales_order'][lookup['sales_order_line'][r['sales_order_line_id']]['sales_order_id']]
        r['start_date']=max(r['start_date'],order['order_date'])
        r.setdefault('end_date',min(r['start_date']+timedelta(days=5),anchor) if r['status']=='已完工' else r['start_date']+timedelta(days=14))
    for r in rows['production_report']:
        wo=lookup['work_order'][r['work_order_id']]
        r['reported_at']=max(r['reported_at'],moment(wo['start_date']))
    for r in rows['quality_inspection']:
        wo=lookup['work_order'][r['work_order_id']]
        r['inspection_date']=max(r['inspection_date'],wo['start_date'])
    for r in rows['finished_goods']:
        qi=lookup['quality_inspection'][r['quality_report_id']]
        r['warehousing_date']=max(r['warehousing_date'],qi['inspection_date'])


def foreign_keys(ontology):
    objects={o['id']:o['data_source']['name'] for o in ontology['object_types']}
    keys=set()
    for rel in ontology['relation_types']:
        for rule in rel['mapping_rules']:
            s,t=objects[rel['source_object_type_id']],objects[rel['target_object_type_id']]
            a,b=rule['source_property']['name'],rule['target_property']['name']
            if a.endswith('_id') and b=='id': keys.add((s,a,t))
            elif b.endswith('_id') and a=='id': keys.add((t,b,s))
    keys.update({('purchase_order','supplier_id','company'),('sop_meeting','production_plan_id','production_plan'),('risk_event','supplier_id','company'),('material_requirement','source_order_id','sales_order'),('work_order','routing_id','routing'),('finished_goods','work_order_id','work_order'),('finished_goods','quality_report_id','quality_inspection'),('wip','current_operation','operation')})
    for t in ('industry','trend','tax_of_company_event','tax_of_prod_event'): keys.add((t,'parent_id',t))
    return sorted(keys)


def validate(rows,existing,ontology):
    errors=[]
    available={t:{r['id'] for r in existing.get(t,[])}|{r['id'] for r in rs} for t,rs in rows.items()}
    for table,rs in rows.items():
        if len(rs)!=len({r['id'] for r in rs}): errors.append(('duplicate',table))
    for child,field,parent in foreign_keys(ontology):
        for row in rows.get(child,[]):
            if row.get(field) is not None and row[field] not in available.get(parent,set()): errors.append(('orphan',child,row['id'],field,row[field],parent))
    for table in ('sales_order','purchase_order'):
        totals=defaultdict(Decimal)
        for row in rows[table+'_line']: totals[row[table+'_id']]+=money(row['quantity'])*money(row['unit_price'])
        for row in rows[table]:
            if totals[row['id']]!=money(row['total_amount']): errors.append(('amount',table,row['id']))
    for row in rows['inventory']:
        parts=[money(row.get(k,0)) for k in ('available_qty','reserved_qty','frozen_qty')]
        if sum(parts)!=money(row['quantity']) or min(parts)<0: errors.append(('inventory',row['id']))
    lookup={t:{r['id']:r for r in existing.get(t,[])+rs} for t,rs in rows.items()}
    paid=defaultdict(Decimal)
    for r in rows['payment']: paid[r['invoice_id']]+=money(r['amount'])
    for table,field in [('account_receivable','customer_id'),('account_payable','supplier_id')]:
        for r in rows[table]:
            inv=lookup['invoice'][r['invoice_id']]
            if (money(r['original_amount'])!=money(inv['amount']) or money(r['outstanding_amount'])+paid[inv['id']]!=money(inv['amount']) or r[field]!=inv['company_id'] or money(r['outstanding_amount'])<0): errors.append(('account_balance',table,r['id']))
    for r in rows['inventory']:
        location=lookup['storage_location'][r['location_id']]
        lot=lookup['material_lot'][r['lot_id']]
        if location['warehouse_id']!=r['warehouse_id']: errors.append(('warehouse_location',r['id']))
        for field in ('product_id','material_id'):
            if r.get(field)!=lot.get(field): errors.append(('inventory_lot',r['id'],field))
    for r in rows['work_order']:
        line=lookup['sales_order_line'][r['sales_order_line_id']]
        route=lookup['routing'][r['routing_id']]
        if r['product_id']!=line['product_id'] or r['product_id']!=route['product_id']: errors.append(('production_product',r['id']))
        if not 0<=r['completed_qty']<=r['planned_qty']: errors.append(('production_quantity',r['id']))
    for r in rows['production_report']:
        wo=lookup['work_order'][r['work_order_id']]; op=lookup['operation'][r['operation_id']]; eq=lookup['equipment'][r['equipment_id']]
        if op['routing_id']!=wo['routing_id'] or op['work_center_id']!=eq['work_center_id']: errors.append(('production_operation',r['id']))
    for r in rows['sales_order']:
        for field in ('required_date','promised_date'):
            if r.get(field) and r[field]<r['order_date']: errors.append(('order_date',r['id'],field))
    if errors: raise ValueError(json.dumps(errors[:30],ensure_ascii=False))


def read_tables(cur,tables):
    result={}
    for table in tables:
        cur.execute(f'SELECT * FROM `{table}` ORDER BY id')
        result[table]=list(cur.fetchall())
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--groups',type=int,default=12)
    parser.add_argument('--orders-per-company',type=int,default=24)
    parser.add_argument('--anchor-date',type=date.fromisoformat,default=date(2026,9,24))
    args=parser.parse_args()
    if not 1<=args.groups<=100 or not 1<=args.orders_per_company<=120: raise ValueError('Invalid dataset size')
    ont=json.loads((ROOT/'ontology_backend'/'SupplyChain（供应链）.json').read_text(encoding='utf-8'))
    tables=[o['data_source']['name'] for o in ont['object_types']]
    cfg=get_db_config()
    conn=pymysql.connect(**cfg,charset='utf8mb4',autocommit=False,cursorclass=pymysql.cursors.DictCursor)
    try:
        with conn.cursor() as cur:
            existing=read_tables(cur,tables)
            planned=dataset(existing,args.groups,args.orders_per_company,args.anchor_date)
            validate(planned,existing,ont)
            missing={t:[r for r in planned[t] if r['id'] not in {x['id'] for x in existing[t]}] for t in tables}
            report=dict(database=cfg['database'],anchor_date=str(args.anchor_date),demo_prefix=PREFIX,before={t:len(existing[t]) for t in tables},planned={t:len(planned[t]) for t in tables},inserted={t:len(missing[t]) for t in tables},validation='passed',apply=args.apply)
            print(json.dumps(dict(database=cfg['database'],tables=len(tables),existing_rows=sum(report['before'].values()),planned_rows=sum(report['planned'].values()),new_rows=sum(report['inserted'].values()),sales_orders=len(planned['sales_order']),order_lines=len(planned['sales_order_line']),apply=args.apply),ensure_ascii=False))
            if not args.apply: return
            stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            backup=ROOT/'logs'/'database_backups'/f'{cfg["database"]}_{stamp}'
            backup.mkdir(parents=True)
            cur.execute('SHOW TABLES'); all_tables=[next(iter(r.values())) for r in cur.fetchall()]
            # Consistent transaction snapshot, including non-ontology application tables.
            for t in all_tables:
                cur.execute(f'SHOW CREATE TABLE `{t}`'); ddl=cur.fetchone()['Create Table']
                cur.execute(f'SELECT * FROM `{t}`'); saved=list(cur.fetchall())
                (backup/f'{t}.json').write_text(json.dumps(dict(ddl=ddl,rows=saved),ensure_ascii=False,default=str,indent=2),encoding='utf-8')
            (backup/'manifest.json').write_text(json.dumps(dict(database=cfg['database'],tables=all_tables,created_at=stamp),ensure_ascii=False,indent=2),encoding='utf-8')
            (backup/'ontology.json').write_text(json.dumps(ont,ensure_ascii=False,indent=2),encoding='utf-8')
            conn.commit()
            cur.execute("SELECT COLUMN_NAME FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='sop_meeting' AND column_name='production_plan_id'")
            if not cur.fetchone(): cur.execute('ALTER TABLE sop_meeting ADD COLUMN production_plan_id VARCHAR(255) NULL COMMENT \'关联生产计划ID\'')
            # Write referenced entities first; consistency is validated in Python.
            ordered=['industry','person']+[t for t in tables if t not in ('industry','person')]
            for t in ordered:
                cur.execute(f'SHOW COLUMNS FROM `{t}`'); cols={r['Field'] for r in cur.fetchall()}
                for row in missing[t]:
                    row=dict(row)
                    for field in ('created_at','updated_at'):
                        if field in cols: row.setdefault(field,moment(args.anchor_date))
                    unknown=set(row)-cols
                    if unknown: raise ValueError(f'{t}: unknown columns {unknown}')
                    keys=list(row)
                    sql=f'INSERT INTO `{t}` ('+','.join(f'`{k}`' for k in keys)+') VALUES ('+','.join(['%s']*len(keys))+')'
                    cur.execute(sql,[row[k] for k in keys])
            after=read_tables(cur,tables)
            for t in tables:
                actual={r['id']:r for r in after[t]}
                for original in existing[t]:
                    if any(actual[original['id']][k]!=v for k,v in original.items()): raise ValueError(f'Existing row changed: {t} {original["id"]}')
            validate({t:[r for r in after[t] if r['id'].startswith(PREFIX)] for t in tables},after,ont)
            conn.commit()
            report.update(after={t:len(after[t]) for t in tables},backup=str(backup),existing_rows_unchanged=True)
            path=ROOT/'logs'/'database_enrichment_report.json'
            path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(dict(committed=True,total_rows=sum(report['after'].values()),backup=str(backup),report=str(path)),ensure_ascii=False))
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__=='__main__': main()
