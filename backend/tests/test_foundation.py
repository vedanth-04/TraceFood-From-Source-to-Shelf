from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import timedelta,datetime,timezone
from decimal import Decimal
from uuid import uuid4
import pytest
from sqlalchemy import text,create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from fastapi.testclient import TestClient
from app import services as s, schemas
from app.config import settings
from app.db.fixture import load


def rejected(c,action):
    with pytest.raises((DBAPIError,ValueError)):
        with c.begin_nested():
            action()
            c.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))


def transfer(d,**overrides):
    return dict(batch_id=d['raw']['id'],source_id=d['actors']['farm'],destination_id=d['actors']['retailer2'],quantity=1,unit_price=10,transferred_at=d['t']+timedelta(hours=12),**{}) | overrides


def manufacturing(d,**overrides):
    return dict(facility_id=d['actors']['factory'],recipe_id=d['recipe'],output_quantity=20,produced_at=d['t']+timedelta(hours=12),expires_at=d['t']+timedelta(days=25),inputs=[dict(input_batch_id=d['raw']['id'],quantity_used=10),dict(input_batch_id=d['sugar']['id'],quantity_used=2)]) | overrides


def test_inventory_lineage_and_independent_prefixes(c,data):
    d=data;a=d['actors'];raw=d['raw']['id'];out=d['output']['batch']['id']
    rows=c.execute(text('SELECT participant_id,quantity FROM v_inventory WHERE batch_id=:id'),{'id':raw}).all()
    assert dict(rows)=={a['farm']:10,a['factory']:50,a['warehouse']:10,a['retailer']:20}
    rows=c.execute(text('SELECT participant_id,quantity FROM v_inventory WHERE batch_id=:id'),{'id':out}).all()
    assert dict(rows)=={a['factory']:10,a['retailer']:5,a['retailer2']:5}
    assert set(c.execute(text('SELECT input_batch_id FROM v_batch_lineage WHERE output_batch_id=:id'),{'id':out}).scalars())=={raw,d['sugar']['id']}
    balances={}
    for batch,actor,delta in c.execute(text('SELECT batch_id,participant_id,delta FROM v_inventory_movements ORDER BY occurred_at,delta DESC')):
        key=(batch,actor);balances[key]=balances.get(key,0)+delta
        assert balances[key]>=0
    assert c.execute(text("SELECT count(*) FROM v_material_edges WHERE edge_type='MANUFACTURE' AND target_batch_id=:id AND total_amount IS NULL"),{'id':out}).scalar()==2


@pytest.mark.parametrize('case',['overship','zero','negative','pricezero','self','retailerout','facilityfacility','backdate','equal','expired','future','unknown'])
def test_invalid_transfers(c,data,case):
    d=data;kwargs={
      'overship':{'quantity':11},'zero':{'quantity':0},'negative':{'quantity':-1},'pricezero':{'unit_price':0},
      'self':{'destination_id':d['actors']['farm']},'retailerout':{'source_id':d['actors']['retailer']},
      'facilityfacility':{'source_id':d['actors']['factory'],'destination_id':d['actors']['warehouse']},
      'backdate':{'transferred_at':d['t']},'equal':{'transferred_at':d['t']+timedelta(hours=6)},
      'expired':{'transferred_at':d['raw']['expires_at']},'future':{'transferred_at':datetime.now(timezone.utc)+timedelta(days=1)},
      'unknown':{'batch_id':999999999}}[case]
    before=c.execute(text('SELECT count(*) FROM transfers')).scalar()
    rejected(c,lambda:s.insert(c,'transfers',transfer(d,**kwargs)))
    assert c.execute(text('SELECT count(*) FROM transfers')).scalar()==before


@pytest.mark.parametrize('case',['warehouse','noinputs','missingingredient','duplicate','overconsume','finishedinput','badrecipe','badyield','badexpiry','beforearrival'])
def test_atomic_manufacturing_failures(c,data,case):
    d=data
    kwargs={
      'warehouse':{'facility_id':d['actors']['warehouse']},'noinputs':{'inputs':[]},
      'missingingredient':{'inputs':[dict(input_batch_id=d['raw']['id'],quantity_used=10)]},
      'duplicate':{'inputs':[dict(input_batch_id=d['raw']['id'],quantity_used=10)]*2},
      'overconsume':{'inputs':[dict(input_batch_id=d['raw']['id'],quantity_used=999)]},
      'finishedinput':{'inputs':[dict(input_batch_id=d['output']['batch']['id'],quantity_used=1)]},
      'badrecipe':{'recipe_id':999999999},'badyield':{'output_quantity':1000},
      'badexpiry':{'expires_at':d['t']+timedelta(days=1000)},'beforearrival':{'produced_at':d['t']}}[case]
    before=tuple(c.execute(text('SELECT (SELECT count(*) FROM batches),(SELECT count(*) FROM production_events),(SELECT count(*) FROM production_inputs)')).one())
    rejected(c,lambda:s.manufacture(c,manufacturing(d,**kwargs)))
    assert tuple(c.execute(text('SELECT (SELECT count(*) FROM batches),(SELECT count(*) FROM production_events),(SELECT count(*) FROM production_inputs)')).one())==before


def test_successful_manufacture_and_fractional_unit_rejection(c,data):
    out=s.manufacture(c,manufacturing(data))
    assert out['batch']['initial_quantity']==20
    rejected(c,lambda:s.insert(c,'transfers',transfer(data,batch_id=out['batch']['id'],source_id=data['actors']['factory'],quantity=Decimal('0.1'),transferred_at=data['t']+timedelta(hours=13))))


def test_no_orphan_finished_output_and_immutable_facts(c,data):
    rejected(c,lambda:s.insert(c,'batches',dict(product_id=data['products']['Sauce'],created_by_participant_id=data['actors']['factory'],initial_quantity=10,produced_at=data['t'],expires_at=data['t']+timedelta(days=1))))
    rejected(c,lambda:c.execute(text('UPDATE batches SET initial_quantity=999 WHERE id=:id'),{'id':data['raw']['id']}))
    rejected(c,lambda:s.raw_batch(c,dict(product_id=data['products']['Tomato'],created_by_participant_id=data['actors']['retailer'],initial_quantity=10,produced_at=data['t'],expires_at=None)))


def test_prices_and_observation_keys(c,data):
    rows=c.execute(text("SELECT sum(total_amount)/sum(quantity),sum(quantity) FROM v_market_observations WHERE product_id=:id AND basis='TRADE'"),{'id':data['products']['Tomato']}).one()
    assert rows==(Decimal('10.125'),Decimal('100'))
    o={k:v for k,v in data['offer'].items() if k!='id'}
    rejected(c,lambda:s.insert(c,'price_observations',o))
    o['batch_id']=None;o['observed_at']+=timedelta(hours=1)
    s.insert(c,'price_observations',o)
    rejected(c,lambda:s.insert(c,'price_observations',o))
    rejected(c,lambda:s.insert(c,'price_observations',o|{'product_id':data['products']['Sugar'],'batch_id':data['raw']['id']}))


def test_report_resolution_and_alert_reference_constraints(c,data):
    r=dict(batch_id=data['raw']['id'],participant_id=data['actors']['retailer'],reported_at=data['t']+timedelta(days=1),exposure_from=data['t']+timedelta(hours=5),defect_type='Reported concern',description='Synthetic test only')
    row=c.execute(text('INSERT INTO defect_reports(batch_id,participant_id,reported_at,exposure_from,defect_type,description) VALUES(:batch_id,:participant_id,:reported_at,:exposure_from,:defect_type,:description) RETURNING id'),r).scalar()
    rejected(c,lambda:c.execute(text("UPDATE defect_reports SET status='RESOLVED' WHERE id=:id"),{'id':row}))
    c.execute(text("UPDATE defect_reports SET status='RESOLVED',resolved_at=:t WHERE id=:id"),{'id':row,'t':data['t']+timedelta(days=2)})
    rejected(c,lambda:c.execute(text("INSERT INTO anomaly_alerts(alert_type,model_version,score,explanation,detected_at) VALUES('PRICE','test',1,jsonb_build_object('value',1),now())")))


def test_pydantic_time_decimal_and_extra_field_guards():
    base=dict(batch_id=1,source_id=1,destination_id=2,quantity='1',unit_price='2',transferred_at='2026-01-01T01:00:00+05:30')
    assert schemas.Transfer(**base).transferred_at.utcoffset()==timedelta(hours=5,minutes=30)
    for change in [dict(quantity='NaN'),dict(quantity='1.0000001'),dict(quantity='-1'),dict(transferred_at='2026-01-01'),dict(invented=True)]:
        with pytest.raises(ValueError):schemas.Transfer(**(base|change))


@pytest.mark.parametrize('field,value',[('produced_at','-infinity'),('expires_at','infinity')])
def test_infinite_database_dates_rejected(c,data,field,value):
    d=dict(product_id=data['products']['Tomato'],created_by_participant_id=data['actors']['farm'],initial_quantity=1,produced_at=data['t'],expires_at=None)
    rejected(c,lambda:s.raw_batch(c,d|{field:value}))


@pytest.mark.parametrize('mode',['transfer_transfer','transfer_manufacture'])
def test_concurrent_consumption(db,mode):
    with db.begin() as c:
        d=load(c,uuid4().hex)
    barrier=Barrier(2)
    app_url=make_url(settings.database_url).set(database='tracefood_test')
    runtime=create_engine(app_url,hide_parameters=True)
    def worker(index):
        try:
            with runtime.begin() as c:
                barrier.wait(timeout=10)
                if mode=='transfer_manufacture' and index==1:
                    s.manufacture(c,manufacturing(d,output_quantity=100,inputs=[dict(input_batch_id=d['raw']['id'],quantity_used=50),dict(input_batch_id=d['sugar']['id'],quantity_used=10)]))
                else:
                    s.insert(c,'transfers',transfer(d,source_id=d['actors']['factory'],quantity=50))
            return 'ok'
        except DBAPIError:return 'rejected'
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(worker,[0,1]))
        assert sorted(results)==['ok','rejected']
        with db.connect() as c:
            assert c.execute(text('SELECT quantity FROM v_inventory WHERE batch_id=:b AND participant_id=:p'),{'b':d['raw']['id'],'p':d['actors']['factory']}).scalar()==0
    finally:runtime.dispose()


def test_reader_and_runtime_privileges(db):
    for role,url in [('reader',settings.nlp_database_url),('runtime',settings.database_url)]:
        e=create_engine(make_url(url).set(database='tracefood_test'),hide_parameters=True)
        try:
            with e.connect() as c:
                assert not c.execute(text('SELECT rolsuper OR rolcreaterole OR rolcreatedb FROM pg_roles WHERE rolname=current_user')).scalar()
                if role=='reader':
                    c.execute(text('SELECT * FROM nlp.participants LIMIT 1'))
                    c.rollback()
                    rejected(c,lambda:c.execute(text("INSERT INTO public.products(name,category,kind,canonical_unit) VALUES('bad','bad','RAW','kg')")))
                    rejected(c,lambda:c.execute(text('SELECT contact FROM public.participants LIMIT 1')))
                else:
                    rejected(c,lambda:c.execute(text('CREATE TABLE public.forbidden(id int)')))
        finally:e.dispose()


def test_api_real_database_and_refresh(db,monkeypatch):
    from app import main
    runtime=create_engine(make_url(settings.database_url).set(database='tracefood_test'),hide_parameters=True)
    monkeypatch.setattr(main,'engine',runtime)
    try:
        with TestClient(main.app) as client:
            assert client.get('/api/health').json()['database']=='PostgreSQL'
            actor=client.post('/api/participants',json=dict(kind='FARM',name='Synthetic API farm',city='Mysuru',state='Karnataka',postal_code='570001',contact='fictional@example.invalid'))
            assert actor.status_code==201
            aid=actor.json()['id']
            p=client.post('/api/products',json=dict(name='Synthetic API '+uuid4().hex,category='Food',kind='RAW',canonical_unit='kg')).json()
            payload=dict(product_id=p['id'],created_by_participant_id=aid,initial_quantity='10',produced_at='2026-01-01T00:00:00Z',expires_at='2026-01-10T00:00:00Z')
            b=client.post('/api/batches/raw',json=payload)
            assert b.status_code==201
            assert b.json()['initial_quantity']=='10.000000'
            assert client.get(f'/api/batches/{b.json()["id"]}').json()['product_id']==p['id']
            assert client.get(f'/api/participants/{aid}/inventory').json()['items'][0]['quantity']=='10.000000'
            assert client.get('/api/participants',params={'q':'Synthetic API','page_size':1}).status_code==200
            assert client.post('/api/batches/raw',json=payload|{'initial_quantity':'NaN'}).status_code==422
            assert client.get('/api/products/999999999').status_code==404
    finally:runtime.dispose()


@pytest.mark.parametrize('change',[{'kind':'UNKNOWN'},{'kind':'FARM','facility_type':'FACTORY'},{'kind':'FACILITY','facility_type':None},{'postal_code':'abc'},{'name':'  '}])
def test_participant_database_checks(c,change):
    base=dict(kind='FARM',facility_type=None,name='Synthetic test',city='Mysuru',state='Karnataka',postal_code='570001',contact='fictional@example.invalid')
    rejected(c,lambda:s.insert(c,'participants',base|change))


def test_direct_event_cannot_manufacture_raw_output(c,data):
    rejected(c,lambda:s.insert(c,'production_events',dict(facility_id=data['actors']['factory'],output_batch_id=data['raw']['id'],recipe_id=data['recipe'],produced_at=data['t'])))


def test_duplicate_product_and_nonfinite_price(c,data):
    rejected(c,lambda:s.insert(c,'products',dict(name=c.execute(text('SELECT name FROM products WHERE id=:id'),{'id':data['products']['Tomato']}).scalar().upper(),category='Food',kind='RAW',canonical_unit='kg')))
    rejected(c,lambda:s.insert(c,'transfers',transfer(data,unit_price=Decimal('NaN'))))


def test_used_recipe_cannot_be_extended(c,data):
    rejected(c,lambda:s.insert(c,'recipe_ingredients',dict(recipe_id=data['recipe'],product_id=data['products']['Sugar'],reference_quantity=1)))


def test_committed_inputs_cannot_be_extended(db):
    with db.begin() as c:d=load(c,uuid4().hex)
    with db.begin() as c:
        # An unused raw batch is otherwise eligible chronologically; rejection must be sealing.
        b=s.raw_batch(c,dict(product_id=d['products']['Tomato'],created_by_participant_id=d['actors']['farm'],initial_quantity=5,produced_at=d['t'],expires_at=d['t']+timedelta(days=10)))
        s.insert(c,'transfers',transfer(d,batch_id=b['id'],destination_id=d['actors']['factory'],quantity=5,transferred_at=d['t']+timedelta(hours=1)))
        rejected(c,lambda:s.insert(c,'production_inputs',dict(event_id=d['output']['event']['id'],input_batch_id=b['id'],quantity_used=1)))


def test_api_manufacture_transfer_and_rollback(db,monkeypatch):
    from app import main
    with db.begin() as c:d=load(c,uuid4().hex)
    runtime=create_engine(make_url(settings.database_url).set(database='tracefood_test'),hide_parameters=True)
    monkeypatch.setattr(main,'engine',runtime)
    try:
        from fastapi.encoders import jsonable_encoder
        with TestClient(main.app) as client:
            before=client.get('/api/batches').json()['total']
            bad=client.post('/api/manufacture',json=jsonable_encoder(manufacturing(d,output_quantity=10000)))
            assert bad.status_code==422
            assert client.get('/api/batches').json()['total']==before
            good=client.post('/api/manufacture',json=jsonable_encoder(manufacturing(d)))
            assert good.status_code==201,good.text
            bid=good.json()['batch']['id']
            tx=client.post('/api/transfers',json=jsonable_encoder(transfer(d,batch_id=bid,source_id=d['actors']['factory'],quantity=5,unit_price='10.125',transferred_at=d['t']+timedelta(hours=13))))
            assert tx.status_code==201,tx.text
            assert Decimal(tx.json()['total_amount'])==Decimal('50.625')
            invalid=client.post('/api/transfers',json=jsonable_encoder(transfer(d,batch_id=bid,source_id=d['actors']['factory'],quantity=99,transferred_at=d['t']+timedelta(hours=14))))
            assert invalid.status_code==422
            assert client.get(f'/api/transfers/{tx.json()["id"]}').json()['batch_id']==bid
    finally:runtime.dispose()
