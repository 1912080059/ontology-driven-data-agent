"""Read-only acceptance of the live demo database and ontology HTTP chain."""
import argparse
from datetime import date
import json
from pathlib import Path
import sys

import pymysql
import requests

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'scripts'))
from enrich_demo_database import PREFIX, read_tables, validate
from ontology_backend.db_config import get_db_config
from config.backend_config import get_backend_headers


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',default='http://127.0.0.1:8000')
    args=parser.parse_args()
    ontology=json.loads((ROOT/'ontology_backend'/'SupplyChain（供应链）.json').read_text(encoding='utf-8'))
    cfg=get_db_config()
    conn=pymysql.connect(**cfg,charset='utf8mb4',cursorclass=pymysql.cursors.DictCursor)
    with conn:
        with conn.cursor() as cur:
            rows=read_tables(cur,[o['data_source']['name'] for o in ontology['object_types']])
            demo={t:[r for r in rs if r['id'].startswith(PREFIX)] for t,rs in rows.items()}
            validate(demo,rows,ontology)
            checks={
                'sales_order_amount_mismatches':"SELECT o.id,o.total_amount,SUM(l.amount) AS line_total FROM sales_order o JOIN sales_order_line l ON l.sales_order_id=o.id GROUP BY o.id,o.total_amount HAVING o.total_amount<>SUM(l.amount)",
                'unresolved_wip_operations':"SELECT w.id,w.current_operation FROM wip w LEFT JOIN operation o ON w.current_operation=o.id WHERE w.current_operation IS NOT NULL AND o.id IS NULL",
                'meetings_without_plan':"SELECT id FROM sop_meeting WHERE production_plan_id IS NULL",
                'products_without_inventory':"SELECT p.id FROM product p LEFT JOIN inventory i ON p.id=i.product_id WHERE i.id IS NULL",
                'companies_without_sales_orders':"SELECT c.id FROM company c LEFT JOIN sales_order s ON s.company_id=c.id WHERE s.id IS NULL",
            }
            legacy={}
            for name,sql in checks.items():
                cur.execute(sql); found=list(cur.fetchall()); legacy[name]=found
                if any(r['id'].startswith(PREFIX) for r in found): raise AssertionError((name,found[:3]))
            cur.execute('SELECT status,COUNT(*) AS count FROM sales_order GROUP BY status'); statuses=list(cur.fetchall())
            cur.execute("SELECT DATE_FORMAT(order_date,'%Y-%m') AS month,COUNT(*) AS count FROM sales_order GROUP BY month ORDER BY month"); months=list(cur.fetchall())
    report=dict(database=cfg['database'],total_rows=sum(map(len,rows.values())),counts={t:len(rs) for t,rs in rows.items()},generated_rows=sum(map(len,demo.values())),generated_business_validation='passed',legacy_gaps=legacy,order_statuses=statuses,order_months=months,http_checks=[])
    headers=get_backend_headers()
    http=requests.Session()
    def post(path,body):
        response=http.post(args.url+'/ontology/'+path,json=body,headers=headers,timeout=30)
        response.raise_for_status()
        value=response.json()
        if value.get('success') is False or value.get('code',200)!=200: raise AssertionError(value)
        return value
    cases=[
        ('张三客户企业订单',['法人','销售订单'],[dict(key='法人.name',operator='=',value='张三')],['法人.name','企业.name','销售订单.id','销售订单.total_amount'],24),
        ('中国移动订单',['企业','销售订单'],[dict(key='企业.name',operator='=',value='中国移动')],['企业.name','销售订单.id'],27),
        ('供应商采购订单',['采购订单','企业'],[dict(key='企业.name',operator='=',value='华辰精密制造（演示）')],['采购订单.id','企业.name'],14),
        ('会议生产计划',['S&OP产销协同会议','生产计划'],[],['S&OP产销协同会议.id','生产计划.id'],12),
        ('产品库存',['产品','库存'],[],['产品.id','库存.id','库存.available_qty'],None),
    ]
    for name,entities,where,output,expected in cases:
        paths=post('semantic-retrieval',dict(entities=entities))['data']['valid_paths']
        compiled=post('generate-sql',dict(valid_paths=paths,where=where,output=output,request_type='read'))
        result=post('execute-sql',dict(sql=compiled['sql']))
        if expected is not None: assert result['count']==expected,(name,result['count'],expected)
        else: assert result['count']>0,name
        report['http_checks'].append(dict(name=name,count=result['count'],path=paths[0]['path'],sql=compiled['sql']))
        print(name,result['count'],paths[0]['path'])
    destination=ROOT/'logs'/'database_acceptance_report.json'
    destination.write_text(json.dumps(report,ensure_ascii=False,default=str,indent=2),encoding='utf-8')
    print(json.dumps(dict(total_rows=report['total_rows'],http_checks=len(cases),report=str(destination),legacy_gap_counts={k:len(v) for k,v in legacy.items()}),ensure_ascii=False))


if __name__=='__main__': main()
