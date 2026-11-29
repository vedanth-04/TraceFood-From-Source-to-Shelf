from datetime import datetime,timedelta,timezone
from uuid import uuid4
import asyncio,time
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from app import main
from app.config import settings
from app.db.fixture import load
from app.assistant import validate_sql,read,offline,Question,Intent,interpret

@pytest.fixture
def assistant_db(db,monkeypatch):
    with db.begin() as c:d=load(c,uuid4().hex,datetime.now(timezone.utc)-timedelta(days=2))
    writer=create_engine(make_url(settings.database_url).set(database='tracefood_test'),hide_parameters=True)
    monkeypatch.setattr(main,'engine',writer)
    monkeypatch.setattr(settings,'nlp_database_url',make_url(settings.nlp_database_url).set(database='tracefood_test').render_as_string(hide_password=False))
    monkeypatch.setattr(settings,'llm_base_url','')
    yield d,writer
    writer.dispose()

@pytest.mark.parametrize('sql',[
 'DELETE FROM participants','SELECT * INTO stolen FROM participants','SELECT * FROM participants FOR UPDATE',
 'SELECT * FROM public.participants','SELECT * FROM pg_catalog.pg_class','SELECT * FROM information_schema.tables',
 'SELECT pg_sleep(10) FROM participants','SELECT current_setting(\'DATABASE_URL\') FROM participants',
 "SELECT set_config('search_path','public',false) FROM participants",'SELECT * FROM generate_series(1,10000000)',
 "SELECT CAST('participants' AS regclass)",'SELECT * FROM participants; DROP TABLE participants',
 'WITH market AS(SELECT * FROM participants) SELECT * FROM market','WITH x AS(DELETE FROM participants RETURNING *) SELECT * FROM x',
 "SELECT dblink('x','select 1')",'WITH RECURSIVE x AS(SELECT 1 UNION ALL SELECT * FROM x) SELECT * FROM x',
 "SELECT repeat('x',1000000000)","SELECT * FROM nlp.participants WHERE id IN(SELECT oid FROM pg_class)",
 'COPY participants TO STDOUT',"SELECT pg_read_file('/etc/passwd')",'SELECT * FROM nlp.defect_reports',
 "SELECT xpath('//x', xmlparse(document '<x/>')) FROM participants",
])
def test_adversarial_sql_rejected(sql):
    with pytest.raises(Exception):validate_sql(sql)

def test_real_reader_queries_bounds_privileges_and_cleanup(assistant_db):
    d,_=assistant_db
    assert read('SELECT count(*) FROM participants')['rows'][0]['count']>=6
    assert read('WITH totals AS(SELECT kind,count(*) AS n FROM participants GROUP BY kind) SELECT * FROM totals')['rows']
    assert read("SELECT CURRENT_TIMESTAMP-INTERVAL '3 months' AS start_at")['rows'][0]['start_at']
    question=offline(Question(message='How many tomatoes were sold in last 3 months?',context={'product_id':d['products']['Tomato']}))
    assert question.kind=='query' and "basis='TRADE'" in question.sql and 'GROUP BY stage,unit' in question.sql
    result=read(f'SELECT id FROM products WHERE id={d["products"]["Tomato"]}')
    assert result['rows']==[{'id':d['products']['Tomato']}]
    assert len(read('SELECT * FROM market LIMIT 999999')['rows'])<=200
    assert read('SELECT id FROM products WHERE id=-1')['rows']==[]
    started=time.monotonic()
    with pytest.raises(HTTPException):read('SELECT count(*) FROM market a CROSS JOIN market b CROSS JOIN market c')
    assert time.monotonic()-started<5
    assert read('SELECT count(*) FROM products')['rows']
    engine=create_engine(settings.nlp_database_url,hide_parameters=True)
    for sql in ["INSERT INTO public.participants(name) VALUES('Forbidden')",'SELECT * FROM public.participants','SET ROLE tracefood_app']:
        with pytest.raises(DBAPIError),engine.begin() as c:c.execute(text(sql))
    engine.dispose()

def test_confirmed_typed_write_conversion_tamper_replay_and_refresh(assistant_db):
    d,writer=assistant_db
    body=dict(source_id=d['actors']['factory'],destination_id=d['actors']['retailer'],batch_id=d['output']['batch']['id'],quantity='2',unit='kg',unit_price='30')
    with TestClient(main.app) as client:
        with writer.connect() as c:before=c.execute(text('SELECT count(*) FROM transfers WHERE batch_id=:id'),{'id':body['batch_id']}).scalar_one()
        preview=client.post('/api/assistant/transfer/preview',json=body);assert preview.status_code==200,preview.text
        assert float(preview.json()['summary']['quantity'])==5
        assert float(preview.json()['summary']['total_amount'])==150
        with writer.connect() as c:assert c.execute(text('SELECT count(*) FROM transfers WHERE batch_id=:id'),{'id':body['batch_id']}).scalar_one()==before
        assert client.post('/api/assistant/transfer/preview',json={**body,'quantity':'1'}).status_code==422
        assert client.post('/api/assistant/transfer/preview',json={**body,'quantity':'100'}).status_code==422
        token=preview.json()['token']
        assert client.post('/api/assistant/transfer/confirm',json={'token':token+'tampered'}).status_code==422
        saved=client.post('/api/assistant/transfer/confirm',json={'token':token});assert saved.status_code==200,saved.text
        again=client.post('/api/assistant/transfer/confirm',json={'token':token});assert again.json()['replayed'] is True
        assert again.json()['transfer']['id']==saved.json()['transfer']['id']
        stock=client.get('/api/ui/stock',params={'participant_id':body['source_id'],'batch_id':body['batch_id']}).json()
        assert float(stock['items'][0]['quantity'])==5
        with writer.connect() as c:assert c.execute(text('SELECT count(*) FROM transfers WHERE batch_id=:id'),{'id':body['batch_id']}).scalar_one()==before+1
        answer=client.post('/api/assistant/ask',json={'message':'How many farms are registered?','mode':'built-in'})
        assert answer.status_code==200,answer.text
        assert answer.json()['kind']=='query'
        origin=client.post('/api/assistant/ask',json={'message':'Where did B'+str(body['batch_id'])+' originate?','mode':'built-in'})
        assert origin.status_code==200 and origin.json()['links']

def test_provider_failure_and_untrusted_sql_never_write(assistant_db,monkeypatch):
    d,writer=assistant_db
    import app.assistant as a
    async def malicious(_):return Intent(kind='query',sql='DELETE FROM participants'),'configured provider'
    monkeypatch.setattr(a,'interpret',malicious)
    with TestClient(main.app) as client:
        assert client.post('/api/assistant/ask',json={'message':'Count farms'}).status_code==422
    monkeypatch.setattr(settings,'llm_base_url','http://127.0.0.1:1/v1');monkeypatch.setattr(settings,'llm_model','unavailable')
    with pytest.raises(HTTPException) as exc:asyncio.run(interpret(Question(message='A broad comparison request')))
    assert exc.value.status_code==503


def test_count_location_grouping_and_unsupported_qualifiers(assistant_db):
    _,writer=assistant_db
    with TestClient(main.app) as client,writer.connect() as c:
        expected=c.execute(text("SELECT count(*) FROM participants WHERE kind='FARM' AND city='Mysuru'")).scalar_one()
        answer=client.post('/api/assistant/ask',json={'message':'How many farms are registered in Mysuru?','mode':'built-in'}).json()
        assert answer['kind']=='query' and answer['rows']==[{'count':expected}]
        assert answer['parameters']=={'city':'Mysuru'} and ':city' in answer['sql']
        grouped=client.post('/api/assistant/ask',json={'message':'Count farms by city','mode':'built-in'}).json()
        wanted=[dict(r) for r in c.execute(text("SELECT city,count(*) AS count FROM participants WHERE kind='FARM' GROUP BY city ORDER BY city")).mappings()]
        assert grouped['rows']==wanted
        # An unhandled qualification must never silently become a global count.
        for question in ['How many farms grew tomatoes last month?','Count farms and retailers','How many farms sold tomatoes last month?']:
            result=client.post('/api/assistant/ask',json={'message':question,'mode':'built-in'}).json()
            assert result['kind']=='unsupported'
        for question in ['How many farms in an unknown region?','Count batches in Mysuru']:
            assert client.post('/api/assistant/ask',json={'message':question,'mode':'built-in'}).json()['kind']=='clarify'


def test_named_stock_filters_product_city_and_overrides_stale_context(assistant_db):
    d,writer=assistant_db
    with writer.connect() as c:
        name=c.execute(text('SELECT name FROM products WHERE id=:id'),{'id':d['products']['Tomato']}).scalar_one()
    with TestClient(main.app) as client:
        answer=client.post('/api/assistant/ask',json={'message':'Show stock for '+name+' in Mysuru','mode':'built-in','context':{'product_id':d['products']['Sugar']}}).json()
        assert answer['kind']=='query' and answer['rows']
        assert {r['product_name'] for r in answer['rows']}=={name}
        assert answer['parameters']=={'city':'Mysuru'}
        assert {r['batch_id'] for r in answer['rows']}=={d['raw']['id']}
        assert client.post('/api/assistant/ask',json={'message':'Show stock for nonexistent groceries','mode':'built-in'}).json()['kind']=='clarify'
