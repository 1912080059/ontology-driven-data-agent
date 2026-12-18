"""Remove physical foreign keys while preserving data and lookup indexes.

Preview by default. --apply saves table DDL and the constraint inventory before
ALTER TABLE. MySQL DDL auto-commits; a partially completed run can be repeated.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys

import pymysql

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ontology_backend.db_config import get_db_config


def quote(identifier):
    return '`'+identifier.replace('`','``')+'`'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',help='Defaults to the configured application database')
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    cfg=get_db_config()
    if args.database: cfg['database']=args.database
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',cfg['database']): raise ValueError('Invalid database identifier')
    conn=pymysql.connect(**cfg,charset='utf8mb4',autocommit=True,cursorclass=pymysql.cursors.DictCursor)
    with conn:
        with conn.cursor() as cur:
            cur.execute('SELECT TABLE_NAME,CONSTRAINT_NAME FROM information_schema.referential_constraints WHERE CONSTRAINT_SCHEMA=DATABASE() ORDER BY TABLE_NAME,CONSTRAINT_NAME')
            constraints=list(cur.fetchall())
            report=dict(database=cfg['database'],constraints=constraints,apply=args.apply)
            print(json.dumps(report,ensure_ascii=False))
            if not args.apply or not constraints: return
            report['tables']={}
            for table in sorted({r['TABLE_NAME'] for r in constraints}):
                cur.execute(f'SHOW CREATE TABLE {quote(table)}'); ddl=cur.fetchone()['Create Table']
                cur.execute(f'SELECT COUNT(*) AS n FROM {quote(table)}'); count=cur.fetchone()['n']
                cur.execute(f'SHOW INDEX FROM {quote(table)}'); indexes=list(cur.fetchall())
                report['tables'][table]=dict(ddl=ddl,count=count,indexes=indexes)
            path=ROOT/'logs'/'database_backups'/f'no_foreign_keys_{cfg["database"]}_{datetime.now():%Y%m%d_%H%M%S_%f}.json'
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(report,ensure_ascii=False,default=str,indent=2),encoding='utf-8')
            for row in constraints:
                cur.execute(f'ALTER TABLE {quote(row["TABLE_NAME"])} DROP FOREIGN KEY {quote(row["CONSTRAINT_NAME"])}')
            # Give the two legacy auto-created indexes ordinary index names.
            for table,saved in report['tables'].items():
                names={r['Key_name'] for r in saved['indexes']}
                for field in ('legal_person_id','industry_id'):
                    old='fk_company_'+field; new='idx_'+field
                    if table=='company' and old in names and new not in names:
                        cur.execute(f'ALTER TABLE {quote(table)} RENAME INDEX {quote(old)} TO {quote(new)}')
                cur.execute(f'SELECT COUNT(*) AS n FROM {quote(table)}')
                assert cur.fetchone()['n']==saved['count']
                cur.execute(f'SHOW INDEX FROM {quote(table)}')
                after={(r['Column_name'],r['Seq_in_index'],r['Non_unique']) for r in cur.fetchall()}
                assert {(r['Column_name'],r['Seq_in_index'],r['Non_unique']) for r in saved['indexes']} <= after
            cur.execute('SELECT COUNT(*) AS n FROM information_schema.referential_constraints WHERE CONSTRAINT_SCHEMA=DATABASE()')
            assert cur.fetchone()['n']==0
            print(json.dumps(dict(database=cfg['database'],removed=len(constraints),remaining=0,data_and_indexes_preserved=True,backup=str(path)),ensure_ascii=False))


if __name__=='__main__': main()
