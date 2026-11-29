from datetime import datetime,timedelta,timezone
from decimal import Decimal
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from app import main
from app.ml import features,fit,boundaries,partition,metrics,source_data,unit_mass
from app.queries import database

def observations(n=180):
    start=datetime(2025,1,1,tzinfo=timezone.utc)
    return [dict(id=i,source='transfers',observed_at=start+timedelta(days=i),group=(1,'TRADE','FARM','kg','Mysuru'),value=Decimal('30') if i%19==0 else Decimal(str(10+.1*np.sin(i)))) for i in range(n)]

def test_past_only_ties_sparse_history_and_missing_conversion():
    raw=observations(20);raw.append({**raw[10],'id':1000,'value':Decimal(100)})
    prepared=features(raw,'PRICE')
    assert sum('feature_values' not in r for r in prepared)==8
    for r in prepared:
        if 'feature_values' in r:assert r['history_until']<r['observed_at']
    tied=[r for r in prepared if r['observed_at']==raw[10]['observed_at']]
    assert tied[0]['baseline_median']==tied[1]['baseline_median']
    assert tied[0]['history_count']==tied[1]['history_count']
    modified=[dict(r) for r in raw];modified[-2]['value']=Decimal(10000)
    changed=features(modified,'PRICE')
    assert prepared[9]['feature_values']==changed[9]['feature_values']
    assert unit_mass(dict(canonical_unit='kg',net_weight_kg_per_unit=None))==1
    assert unit_mass(dict(canonical_unit='litre',net_weight_kg_per_unit=None)) is None

def test_frozen_train_preprocessing_temporal_split_and_reproducibility():
    raw=observations();labels={('transfers',r['id']) for r in raw if r['id']%19==0}
    m,prepared,report,manifest=fit(raw,'PRICE',labels)
    cuts=boundaries(raw);train=[r for r in prepared if 'feature_values' in r and partition(r,cuts)=='train']
    np.testing.assert_allclose(m.named_steps['scale'].mean_,np.mean([r['feature_values'] for r in train],axis=0))
    assert max(r['observed_at'] for r in raw if partition(r,cuts)=='train')<min(r['observed_at'] for r in raw if partition(r,cuts)=='validation')
    future=[dict(r,value=r['value']*10) if partition(r,cuts)=='test' else dict(r) for r in raw]
    m2,_,report2,_=fit(future,'PRICE',labels)
    np.testing.assert_array_equal(m.named_steps['scale'].mean_,m2.named_steps['scale'].mean_)
    np.testing.assert_array_equal(m.named_steps['forest'].estimators_[0].tree_.threshold,m2.named_steps['forest'].estimators_[0].tree_.threshold)
    assert report['threshold']==report2['threshold']
    m3,_,report3,_=fit(raw,'PRICE',labels)
    assert report3==report
    assert len({(r['source'],r['id']) for r in manifest})==len(manifest)
    assert all(len(r['feature_values'])==3 for r in prepared if 'feature_values' in r)
    undefined=metrics([0,0],[.1,.2],.3)
    assert undefined['precision'] is None and undefined['recall'] is None and undefined['pr_auc'] is None

def test_real_recipe_mass_basis(c,data):
    result=source_data(c)['YIELD'];row=next(r for r in result if r['id']==data['output']['event']['id'])
    assert row['input_mass_kg']==12 and row['output_mass_kg']==8
    assert row['mass_yield']==Decimal(8)/12
    assert row['value']==1

def test_source_linked_alert_contract_dedup_and_api(c,data):
    transfer=c.execute(text('SELECT id FROM transfers WHERE batch_id=:id ORDER BY id LIMIT 1'),{'id':data['raw']['id']}).scalar_one()
    sql='''INSERT INTO anomaly_alerts(alert_type,batch_id,transfer_id,model_version,score,explanation,detected_at)
      VALUES('PRICE',:batch,:source,'isolated-contract-check',.75,'{"basis":"TRADE","comparison":"Isolated integrity fixture"}',statement_timestamp()) ON CONFLICT DO NOTHING RETURNING id'''
    params={'batch':data['raw']['id'],'source':transfer}
    aid=c.execute(text(sql),params).scalar_one();assert c.execute(text(sql),params).scalar_one_or_none() is None
    with pytest.raises(DBAPIError),c.begin_nested():
        c.execute(text('UPDATE anomaly_alerts SET score=.8 WHERE id=:id'),{'id':aid})
    main.app.dependency_overrides[database]=lambda:c
    try:
        with TestClient(main.app) as client:
            result=client.get('/api/anomalies',params={'transfer_id':transfer})
            assert result.status_code==200,result.text
            assert result.json()['items'][0]['id']==aid
            detail=client.get('/api/anomalies/'+str(aid));assert detail.status_code==200
            assert detail.json()['source_href']=='/records/transfers/'+str(transfer)
            assert client.get('/api/anomalies',params={'city':'No city','product_id':data['products']['Tomato']}).json()['items']==[]
            assert client.get('/api/anomalies/999999999').status_code==404
    finally:main.app.dependency_overrides.clear()
