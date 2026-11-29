from datetime import timedelta
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text,create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from app import services as s,main
from app.config import settings
from app.db.fixture import load
from app.queries import database
from app.traceability import material,impacts,scope,Scope,node_id

def branches(c,d):
    t=d['t'];a=d['actors']
    s.insert(c,'transfers',dict(batch_id=d['raw']['id'],source_id=a['farm'],destination_id=a['factory'],quantity=2,unit_price=10,transferred_at=t+timedelta(hours=10)))
    def manufacture(raw,hour):
        return s.manufacture(c,dict(facility_id=a['factory'],recipe_id=d['recipe'],output_quantity=10,produced_at=t+timedelta(hours=hour),expires_at=t+timedelta(days=20),inputs=[dict(input_batch_id=raw,quantity_used=5),dict(input_batch_id=d['sugar']['id'],quantity_used=1)]))['batch']
    second=manufacture(d['raw']['id'],12)
    s.insert(c,'transfers',dict(batch_id=second['id'],source_id=a['factory'],destination_id=a['retailer'],quantity=4,unit_price=20,transferred_at=t+timedelta(hours=13)))
    unrelated=s.raw_batch(c,dict(product_id=d['products']['Tomato'],created_by_participant_id=a['farm'],initial_quantity=10,produced_at=t,expires_at=t+timedelta(days=10)))
    s.insert(c,'transfers',dict(batch_id=unrelated['id'],source_id=a['farm'],destination_id=a['factory'],quantity=10,unit_price=10,transferred_at=t+timedelta(hours=1)))
    other=manufacture(unrelated['id'],14)
    return second,unrelated,other

def effect(c,d,participant,at=None):
    source=scope(c,Scope(batch_id=d['raw']['id'],participant_id=d['actors'][participant],exposure_from=at))
    n,e=material(c);return impacts(n,e,[dict(source,id=1)])

def ids(impact):return {r['id'] for r in impact['nodes']}

def test_global_branches_chronology_and_units(c,data):
    d=data;a=d['actors'];second,unrelated,other=branches(c,d)
    factory=effect(c,d,'factory')
    assert ids(factory)=={node_id(d['raw']['id'],a['factory']),node_id(d['output']['batch']['id'],a['factory']),node_id(d['output']['batch']['id'],a['retailer']),node_id(d['output']['batch']['id'],a['retailer2']),node_id(second['id'],a['factory']),node_id(second['id'],a['retailer'])}
    assert not any(x.startswith(str(d['sugar']['id'])+':') or x.startswith(str(other['id'])+':') for x in ids(factory))
    assert factory['summary']['batches']==3
    assert factory['summary']['retail_transfers'][0]['quantity']==14
    farm=effect(c,d,'farm')
    assert node_id(d['raw']['id'],a['warehouse']) in ids(farm)
    assert node_id(d['raw']['id'],a['retailer']) in ids(farm)
    assert {x['unit']:x['quantity'] for x in farm['summary']['retail_transfers']}=={'kg':20,'bottle':14}
    assert node_id(unrelated['id'],a['farm']) not in ids(farm)
    later=effect(c,d,'factory',d['t']+timedelta(hours=11))
    assert {x.split(':')[0] for x in ids(later)}=={str(d['raw']['id']),str(second['id'])}
    local=effect(c,d,'retailer')
    assert ids(local)=={node_id(d['raw']['id'],a['retailer'])}
    assert local['edges']==[]
    # Finished output source cannot go back into its raw co-inputs.
    n,e=material(c)
    finished=impacts(n,e,[dict(id=2,batch_id=d['output']['batch']['id'],participant_id=a['factory'],exposure_from=d['t']+timedelta(hours=3))])
    assert len(finished['nodes'])==3
    assert {x.split(':')[0] for x in ids(finished)}=={str(d['output']['batch']['id'])}

def test_multi_report_provenance_merge_and_resolve(c,data):
    d=data;a=d['actors'];branches(c,d);n,e=material(c)
    sources=[dict(scope(c,Scope(batch_id=d['raw']['id'],participant_id=a[p])),id=i) for i,p in enumerate(['farm','factory'],1)]
    union=impacts(n,e,sources)
    r=next(x for x in union['nodes'] if x['id']==node_id(d['output']['batch']['id'],a['retailer']))
    assert r['report_ids']==['1','2']
    only=impacts(n,e,[sources[1]])
    assert ids(only)<=ids(union)
    # Each path/retail transfer counted once despite overlapping reports and receipts.
    assert union['summary']['retail_transfers']==impacts(n,e,[sources[0]])['summary']['retail_transfers']
    assert len(union['edges'])==len({x['id'] for x in union['edges']})

def test_simulation_snapshot_and_graph_bounds(c,data):
    branches(c,data)
    tables=['participants','products','batches','transfers','production_events','production_inputs','recipes','recipe_ingredients','price_observations','defect_reports','anomaly_alerts']
    def snapshot():return {t:sorted(c.execute(text(f'SELECT to_jsonb(r)::text FROM {t} r')).scalars()) for t in tables}
    before=snapshot();main.app.dependency_overrides[database]=lambda:c
    try:
        with TestClient(main.app) as client:
            body={'batch_id':data['raw']['id'],'participant_id':data['actors']['farm']}
            simulated=client.post('/api/trace/simulate',json=body)
            assert simulated.status_code==200,simulated.text
            full=client.get(f'/api/trace/graph/{data["raw"]["id"]}?limit=500').json()
            small=client.get(f'/api/trace/graph/{data["raw"]["id"]}?limit=1').json()
            assert small['truncated'] and len(small['nodes'])==1
            assert small['impact']==full['impact']
            finished=client.get(f'/api/trace/graph/{data["output"]["batch"]["id"]}?limit=500&mode=complete').json()
            assert {n['batch_id'] for n in finished['nodes']}=={data['raw']['id'],data['sugar']['id'],data['output']['batch']['id']}
            journey=client.get(f'/api/trace/graph/{data["output"]["batch"]["id"]}').json()
            assert {n['batch_id'] for n in journey['nodes']}=={data['output']['batch']['id']}
            # A raw batch follows its own outputs, without pulling in co-input
            # warehouses, retailers or other products via an undirected walk.
            assert data['sugar']['id'] not in {n['batch_id'] for n in full['nodes']}
            assert client.post('/api/trace/simulate',json={**body,'participant_id':data['actors']['farm2']}).status_code==422
            assert client.post('/api/trace/simulate',json={**body,'exposure_from':(data['t']-timedelta(hours=1)).isoformat()}).status_code==422
        assert snapshot()==before
    finally:main.app.dependency_overrides.clear()

def test_report_api_persistence_resolution_and_fresh_downstream(db,monkeypatch):
    with db.begin() as c:d=load(c,uuid4().hex)
    writer=create_engine(make_url(settings.database_url).set(database='tracefood_test'),hide_parameters=True)
    monkeypatch.setattr(main,'engine',writer)
    with TestClient(main.app) as client:
        body=dict(batch_id=d['raw']['id'],participant_id=d['actors']['factory'],defect_type='Packaging concern',description='Isolated test concern')
        first=client.post('/api/trace/reports',json=body);assert first.status_code==201,first.text
        rid=first.json()['report']['id']
        affected=client.get('/api/ui/batches?risk=affected&page_size=100').json()
        assert d['output']['batch']['id'] in {b['id'] for b in affected['items']}
        source=client.get('/api/ui/batches?risk=source&page_size=100').json()
        assert d['raw']['id'] in {b['id'] for b in source['items']}
        assert d['output']['batch']['id'] not in {b['id'] for b in source['items']}
        second=client.post('/api/trace/reports',json=body);assert second.status_code==201
    # New client represents a new API session; there is no process-local risk state.
    with db.begin() as c:
        s.insert(c,'transfers',dict(batch_id=d['output']['batch']['id'],source_id=d['actors']['factory'],destination_id=d['actors']['retailer2'],quantity=1,unit_price=10,transferred_at=d['t']+timedelta(hours=10)))
    with TestClient(main.app) as client:
        history=client.get(f'/api/trace/reports?batch_id={d["output"]["batch"]["id"]}').json()
        assert rid in {r['id'] for r in history['items']}
        resolved=client.post(f'/api/trace/reports/{rid}/resolve');assert resolved.status_code==200,resolved.text
        affected=next(n for n in resolved.json()['impact']['nodes'] if n['id']==node_id(d['output']['batch']['id'],d['actors']['retailer2']))
        assert str(rid) not in affected['report_ids'] and str(second.json()['report']['id']) in affected['report_ids']
        assert 'T' in ''.join(e['id'] for e in resolved.json()['impact']['edges'])
        assert client.post(f'/api/trace/reports/{rid}/resolve').status_code==409
        client.post(f'/api/trace/reports/{second.json()["report"]["id"]}/resolve')
    with pytest.raises(DBAPIError),writer.begin() as c:
        c.execute(text('UPDATE defect_reports SET description=\'Unauthorized\' WHERE id=:id'),{'id':rid})
    with pytest.raises(DBAPIError),writer.begin() as c:
        c.execute(text("UPDATE defect_reports SET status='OPEN',resolved_at=NULL WHERE id=:id"),{'id':rid})
    writer.dispose()

def test_database_terminal_resolution_and_scope_immutable(c,data):
    r=c.execute(text('''INSERT INTO defect_reports(batch_id,participant_id,reported_at,exposure_from,defect_type,description)
        VALUES(:b,:p,statement_timestamp(),:t,'Concern','Test') RETURNING id'''),{'b':data['raw']['id'],'p':data['actors']['farm'],'t':data['t']}).scalar_one()
    with pytest.raises(DBAPIError),c.begin_nested():c.execute(text('UPDATE defect_reports SET description=\'Changed\' WHERE id=:id'),{'id':r})
    c.execute(text("UPDATE defect_reports SET status='RESOLVED',resolved_at=statement_timestamp() WHERE id=:id"),{'id':r})
    with pytest.raises(DBAPIError),c.begin_nested():c.execute(text("UPDATE defect_reports SET status='OPEN',resolved_at=NULL WHERE id=:id"),{'id':r})
