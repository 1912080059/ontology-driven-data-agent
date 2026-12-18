"""Exercise complete generated business chains, including adversarial corruption."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'scripts'))
from enrich_demo_database import dataset, validate


@pytest.fixture(scope='module')
def demo():
    ontology=json.loads((ROOT/'ontology_backend'/'SupplyChain（供应链）.json').read_text(encoding='utf-8'))
    return ontology,dataset({},groups=2,orders_per_company=24,anchor=date(2026,9,24))


def test_complete_demo_is_connected_and_financially_consistent(demo):
    ontology,rows=demo
    validate(rows,{},ontology)
    assert len(rows)==80
    assert all(rows.values())
    zhang=next(r for r in rows['person'] if r['name']=='张三')
    company=next(r for r in rows['company'] if r['legal_person_id']==zhang['id'])
    assert len([r for r in rows['sales_order'] if r['company_id']==company['id']])==24
    assert len({r['order_date'].strftime('%Y-%m') for r in rows['sales_order']})==12


@pytest.mark.parametrize('corruption',['orphan','total','balance','warehouse','product'])
def test_validation_rejects_inconsistent_business_data(demo,corruption):
    ontology,original=demo
    rows=deepcopy(original)
    if corruption=='orphan': rows['sales_order'][0]['company_id']='missing-company'
    elif corruption=='total': rows['sales_order'][0]['total_amount']+=1
    elif corruption=='balance': rows['account_receivable'][0]['outstanding_amount']+=1
    elif corruption=='warehouse': rows['inventory'][0]['warehouse_id']=rows['warehouse'][1]['id']
    elif corruption=='product': rows['work_order'][0]['product_id']=rows['product'][1]['id']
    with pytest.raises(ValueError): validate(rows,{},ontology)


def test_generation_is_deterministic_and_preserves_existing_inputs():
    existing={'company':[{'id':'existing-company','name':'原企业'}]}
    before=deepcopy(existing)
    first=dataset(existing,groups=2,orders_per_company=4)
    assert first==dataset(existing,groups=2,orders_per_company=4)
    assert existing==before
    # On a second execution, generated companies must not multiply the plan.
    with_generated={t:existing.get(t,[])+rs for t,rs in first.items()}
    assert dataset(with_generated,groups=2,orders_per_company=4)==first
