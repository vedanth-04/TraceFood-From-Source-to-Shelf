import csv,io
from datetime import timedelta
from decimal import Decimal
from fastapi.testclient import TestClient
from app import main,services as s
from app.queries import database

def test_comparable_weighted_prices_offers_gaps_and_csv(c,data):
    d=data;a=d['actors'];product=d['products']['Tomato'];t=d['t']+timedelta(days=1)
    raw=s.raw_batch(c,dict(product_id=product,created_by_participant_id=a['farm'],initial_quantity=10,produced_at=t,expires_at=t+timedelta(days=5)))
    s.insert(c,'transfers',dict(batch_id=raw['id'],source_id=a['farm'],destination_id=a['retailer'],quantity=10,unit_price=30,transferred_at=t+timedelta(hours=1)))
    s.insert(c,'price_observations',dict(product_id=product,participant_id=a['retailer'],batch_id=None,observed_at=t+timedelta(hours=2),unit_price=40,price_basis='RETAIL_OFFER'))
    main.app.dependency_overrides[database]=lambda:c
    try:
        with TestClient(main.app) as client:
            params=dict(product_id=product,from_date='2026-01-01',to_date='2026-01-03')
            r=client.get('/api/market/summary',params=params);assert r.status_code==200,r.text
            row=r.json()['items'][0]
            assert Decimal(row['trade']['transfer_volume'])==110
            assert Decimal(row['trade']['transfer_amount'])==Decimal('1312.5')
            assert abs(Decimal(row['trade']['average_price'])-Decimal('1312.5')/110)<Decimal('.000000000001')
            assert Decimal(row['offer']['average_price'])==29
            assert row['offer']['transfer_volume'] is None
            assert row['trade']['change_percent'] is None
            farm=client.get('/api/market/summary',params={**params,'stage':'FARM'}).json()['items'][0]
            assert Decimal(farm['trade']['average_price'])==Decimal('12.1125')
            assert Decimal(farm['trade']['median'])==Decimal('10.125')
            assert farm['offer'] is None
            series=client.get('/api/market/series',params=params).json()
            assert series['items'][-1]['trade_price'] is None and series['items'][-1]['offer_price'] is None
            assert {r['stage'] for r in series['stages']}=={'FARM','FACILITY','RETAILER'}
            for extra in ({'city':'No such city'},{'unit':'litre'},{'stage':'RETAILER'}):
                r=client.get('/api/market/summary',params={**params,**extra}).json()['items']
                if extra.get('stage'):assert r[0]['trade'] is None
                else:assert r==[]
            export=client.get('/api/market/export.csv',params=params)
            assert export.status_code==200,export.text
            rows=list(csv.DictReader(io.StringIO(export.text.lstrip('\ufeff'))))
            assert len(rows)==7
            assert all(r['quantity']=='' for r in rows if r['basis']=='RETAIL_OFFER')
            change=client.get('/api/market/summary',params={**params,'stage':'FARM','from_date':'2026-01-02','to_date':'2026-01-02'}).json()['items'][0]['trade']['change_percent']
            assert abs(Decimal(change)-(Decimal(30)/Decimal('10.125')-1)*100)<Decimal('.000000000001')
            assert client.get('/api/market/series').status_code==422
            assert client.get('/api/market/summary',params={'from_date':'2026-02-01','to_date':'2026-01-01'}).status_code==422
    finally:main.app.dependency_overrides.clear()
