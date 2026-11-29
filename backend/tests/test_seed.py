from datetime import datetime,timezone,timedelta
from decimal import Decimal
from pathlib import Path
import json
import pytest
from sqlalchemy import text
from app.seed import cell,generate,audit,engine,export,coverage,realism_audit,natural_identity,OUT,TABLES,BAD_NAME
import re


def canonical_rows(c):
    data={t:[dict(row) for row in c.execute(text(f'SELECT * FROM {t} ORDER BY 1,2')).mappings()] for t in TABLES}
    ids={t:{row['id']:i+1 for i,row in enumerate(rows)} for t,rows in data.items() if rows and 'id' in rows[0]}
    foreign={'batches':{'product_id':'products','created_by_participant_id':'participants'},
      'transfers':{'batch_id':'batches','source_id':'participants','destination_id':'participants'},
      'production_events':{'facility_id':'participants','output_batch_id':'batches','recipe_id':'recipes'},
      'production_inputs':{'event_id':'production_events','input_batch_id':'batches'},
      'recipes':{'output_product_id':'products'},'recipe_ingredients':{'recipe_id':'recipes','product_id':'products'},
      'price_observations':{'product_id':'products','participant_id':'participants','batch_id':'batches'}}
    for table,rows in data.items():
        for row in rows:
            row.pop('created_transaction',None)
            if 'id' in row:
                row['id']=ids[table][row['id']]
                if table in ['participants','batches','transfers']:
                    row['code']={'participants':'P','batches':'B','transfers':'T'}[table]+str(row['id'])
            for field,target in foreign.get(table,{}).items():
                if row[field] is not None:row[field]=ids[target][row[field]]
    return data


def test_lossless_excel_values():
    assert cell(Decimal('12345678901234.123456'))=='12345678901234.123456'
    assert cell(Decimal('12.5'))==12.5
    assert cell(9999999999999999)=='9999999999999999'
    assert cell(datetime(2026,1,1,tzinfo=timezone.utc))==datetime(2026,1,1)
    assert cell(datetime(2026,1,1,microsecond=1,tzinfo=timezone.utc)).endswith('+00:00')


def test_nonempty_target_refused(c,data):
    with pytest.raises(ValueError,match='Nonempty'):
        generate(c,1,datetime(2026,1,1,tzinfo=timezone.utc),datetime(2026,1,2,tzinfo=timezone.utc),1,0)


def test_historical_coverage_is_frozen(c):
    with pytest.raises(ValueError,match='frozen'):
        coverage(c,{'seed':20261128})


def test_independent_seed_databases_and_export(tmp_path):
    results=[]
    for database in ['tracefood_commercial_a','tracefood_commercial_b']:
        with engine(database).begin() as c:
            c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            meta=json.loads((OUT/database/'generation.json').read_text())
            assert not any(audit(c)['failures'].values())
            assert not any(realism_audit(c,meta).values())
            results.append(canonical_rows(c))
            for label in meta['labels']:
                assert c.execute(text(f'SELECT count(*) FROM {label["source"]} WHERE id=:id'),{'id':label['id']}).scalar()==1
            archive=export(c,tmp_path/database,meta)
            assert Path(archive).is_file()
    assert results[0]==results[1]


def test_coverage_is_idempotent():
    for database in ['tracefood_commercial_a','tracefood_commercial_b']:
        meta=json.loads((OUT/database/'generation.json').read_text())
        with engine(database).begin() as c:
            coverage(c,meta)
            counts=audit(c)['counts']
            assert coverage(c,meta)=={'catalog_and_farm_batches':0,'new_retailer_receipts':0}
            assert audit(c)['counts']==counts


def test_identity_quality_and_locations():
    records=[natural_identity(group,i) for group,n in [('farm',50),('factory',12),('warehouse',8),('retailer',80)] for i in range(n)]
    assert len({r['name'] for r in records})==150
    assert not any(re.search(BAD_NAME,r['name']+' '+r['contact']) or re.search(r'\d',r['name']) for r in records)
    assert all(r['contact'].endswith('.invalid') for r in records)


def test_realism_audit_rejects_artificial_names():
    from app.services import insert
    meta=json.loads((OUT/'tracefood_commercial_a'/'generation.json').read_text())
    with engine('tracefood_commercial_a').begin() as c:
        with pytest.raises(AssertionError):
            with c.begin_nested():
                insert(c,'participants',dict(kind='FARM',facility_type=None,name='Mock Farm 100',city='Kolar',state='Karnataka',postal_code='563101',contact='orders@nonexistent.invalid'))
                realism_audit(c,meta)


def test_verified_small_scenario_lineage():
    meta=json.loads((OUT/'tracefood_commercial_b'/'generation.json').read_text())
    with engine('tracefood_commercial_b').connect() as c:
        for scenario in meta['scenarios']:
            actual=set(c.execute(text('SELECT output_batch_id FROM v_batch_lineage WHERE input_batch_id=:id'),{'id':scenario['inputs'][0]['batch_id']}).scalars())
            assert actual=={scenario['output'],scenario['second_output']}
        assert c.execute(text("SELECT count(*) FROM transfers t JOIN participants p ON p.id=t.source_id WHERE p.kind='RETAILER'")).scalar()==0
