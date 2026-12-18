"""Repair two verified defects in the original demo fixtures; preview by default."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

import pymysql

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ontology_backend.db_config import get_db_config


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    conn=pymysql.connect(**get_db_config(),charset='utf8mb4',autocommit=False,cursorclass=pymysql.cursors.DictCursor)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM sales_order WHERE id='so003' FOR UPDATE")
            order=cur.fetchone()
            cur.execute("SELECT SUM(amount) AS amount, COUNT(*) AS count FROM sales_order_line WHERE sales_order_id='so003'")
            total=cur.fetchone()
            cur.execute("SELECT * FROM operation WHERE id='op004'")
            operation=cur.fetchone()
            cur.execute("SELECT w.id,w.current_operation,o.routing_id FROM wip w JOIN work_order o ON w.work_order_id=o.id WHERE w.id='wip001'")
            wip=cur.fetchone()
            repair_amount=bool(order and total['count'] and order['total_amount']!=total['amount'])
            repair_operation=bool(not operation and wip and wip['current_operation']=='op004' and wip['routing_id']=='rt002')
            plan=dict(order_before=order,detail_total=total,operation_before=operation,wip=wip,repair_amount=repair_amount,repair_operation=repair_operation,apply=args.apply)
            print(json.dumps(plan,ensure_ascii=False,default=str))
            if not args.apply or not (repair_amount or repair_operation): return
            backup=ROOT/'logs'/'database_backups'/f'legacy_repairs_{datetime.now():%Y%m%d_%H%M%S_%f}.json'
            backup.parent.mkdir(parents=True,exist_ok=True)
            backup.write_text(json.dumps(plan,ensure_ascii=False,default=str,indent=2),encoding='utf-8')
            if repair_amount:
                cur.execute("UPDATE sales_order SET total_amount=%s WHERE id='so003' AND total_amount=%s",(total['amount'],order['total_amount']))
                assert cur.rowcount==1
            if repair_operation:
                cur.execute("SELECT id FROM work_center WHERE id='wc002'")
                assert cur.fetchone(), 'Expected assembly work center is missing'
                cur.execute("INSERT INTO operation (id,routing_id,work_center_id,sequence,description,setup_time,runtime) VALUES ('op004','rt002','wc002',10,'存储设备组装（补齐历史演示工序）',15,25)")
            conn.commit()
            print(json.dumps(dict(committed=True,backup=str(backup)),ensure_ascii=False))
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__=='__main__': main()
