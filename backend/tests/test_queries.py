from fastapi.testclient import TestClient
from app import main
from app.queries import database


def test_live_read_models(c,data):
    main.app.dependency_overrides[database]=lambda:c
    try:
        with TestClient(main.app) as client:
            summary=client.get('/api/ui/summary')
            assert summary.status_code==200,summary.text
            assert summary.json()['batches']>=3
            result=client.get('/api/ui/participants',params={'kind':'FARM','product_id':data['products']['Tomato']})
            assert result.status_code==200,result.text
            assert data['actors']['farm'] in [r['id'] for r in result.json()['items']]
            result=client.get('/api/ui/batches',params={'lineage_id':data['raw']['id']})
            assert result.status_code==200,result.text
            assert {x['id'] for x in result.json()['items']}=={data['raw']['id'],data['output']['batch']['id']}
            assert result.json()['items'][0]['journey']['stages']
            stock=client.get('/api/ui/stock',params={'participant_id':data['actors']['factory'],'eligible':False})
            assert stock.status_code==200,stock.text
            assert any(x['quantity']=='50.000000' for x in stock.json()['items'])
            history=client.get('/api/ui/activity',params={'section':'manufacturing','participant_id':data['actors']['factory']})
            assert history.status_code==200,history.text
            assert len(history.json()['items'][0]['inputs'])==2
            detail=client.get(f'/api/ui/batches/{data["output"]["batch"]["id"]}')
            assert detail.status_code==200,detail.text
            assert len(detail.json()['related'])==2
            assert client.get('/api/ui/options').status_code==200
            record=client.get(f'/api/ui/records/production_events/{data["output"]["event"]["id"]}')
            assert record.status_code==200,record.text
            assert record.json()['record']['unit']=='bottle'
            assert len(record.json()['record']['inputs'])==2
    finally:main.app.dependency_overrides.clear()


def test_search_quote_and_filter_validation(c,data):
    main.app.dependency_overrides[database]=lambda:c
    try:
        with TestClient(main.app) as client:
            result=client.get('/api/ui/search',params={'q':data['raw']['code']})
            assert result.status_code==200,result.text
            assert any(x['href']==f'/batches/{data["raw"]["id"]}' for x in result.json())
            assert client.get('/api/ui/search',params={'q':"' OR 1=1 --"}).json()==[]
            quote=client.post('/api/ui/quote',json={'quantity':'3.125','unit_price':'12.34'})
            assert quote.status_code==200,quote.text
            assert quote.json()['total_amount']=='38.56250'
            assert client.post('/api/ui/quote',json={'quantity':'-1','unit_price':'12'}).status_code==422
            assert client.get('/api/ui/batches',params={'from_date':'2026-11-28','to_date':'2026-01-01'}).status_code==422
            assert client.get('/api/ui/batches/999999999').status_code==404
    finally:main.app.dependency_overrides.clear()
