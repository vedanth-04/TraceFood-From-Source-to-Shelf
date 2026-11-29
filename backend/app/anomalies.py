"""Read persisted model evidence; no HTTP training or arbitrary model loading."""
import json,re
from typing import Any,Literal
from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy.engine import make_url
from app.config import ROOT,settings
from app.queries import database,rows,page
from app.market import Filters

router=APIRouter(prefix='/api/anomalies',tags=['Model observations'])
SOURCE='''anomaly_alerts x LEFT JOIN transfers t ON t.id=x.transfer_id
 LEFT JOIN price_observations o ON o.id=x.price_observation_id
 LEFT JOIN production_events e ON e.id=x.production_event_id
 LEFT JOIN batches b ON b.id=coalesce(x.batch_id,t.batch_id,o.batch_id,e.output_batch_id)
 JOIN products p ON p.id=coalesce(b.product_id,o.product_id)
 JOIN participants a ON a.id=coalesce(t.source_id,o.participant_id,e.facility_id)'''
FIELDS='''x.*,p.id AS product_id,p.name AS product_name,p.canonical_unit AS unit,a.name AS participant_name,a.city,
 coalesce(t.transferred_at,o.observed_at,e.produced_at) AS observed_at,
 CASE WHEN t.id IS NOT NULL THEN '/records/transfers/'||t.id WHEN o.id IS NOT NULL THEN '/records/price_observations/'||o.id
 ELSE '/records/production_events/'||e.id END AS source_href'''

@router.get('/models',response_model=dict[str,Any])
def models():
    root=ROOT/'artifacts'/'m5'/str(make_url(settings.database_url).database)
    try:
        current=json.loads((root/'CURRENT.json').read_text());run=current['run']
        if not re.fullmatch('[0-9a-f]{16}',run):raise ValueError('Invalid model reference')
        result=json.loads((root/run/'evaluation.json').read_text())
        scoring=root/run/'latest-scoring.json'
        result['latest_scoring']=json.loads(scoring.read_text()) if scoring.exists() else None
        return dict(available=True,report=result)
    except (OSError,ValueError,KeyError):return dict(available=False,message='No evaluated local model artifacts are available for this database.')

@router.get('',response_model=dict[str,Any])
def listing(f:Filters=Depends(),batch_id:int|None=None,transfer_id:int|None=None,production_event_id:int|None=None,price_observation_id:int|None=None,
            alert_type:Literal['','PRICE','YIELD']='',page_number:int=Query(1,alias='page',ge=1),c=Depends(database)):
    where='''(CAST(:product AS bigint) IS NULL OR p.id=:product) AND (CAST(:batch AS bigint) IS NULL OR b.id=:batch)
       AND (CAST(:transfer AS bigint) IS NULL OR x.transfer_id=:transfer) AND (CAST(:event AS bigint) IS NULL OR x.production_event_id=:event)
       AND (CAST(:offer AS bigint) IS NULL OR x.price_observation_id=:offer) AND (:kind='' OR x.alert_type=:kind)
       AND (:city='' OR a.city=:city) AND (:category='' OR p.category=:category) AND (:unit='' OR p.canonical_unit=:unit) AND (:stage='' OR a.kind=:stage)
       AND (CAST(:start AS date) IS NULL OR coalesce(t.transferred_at,o.observed_at,e.produced_at)>=(CAST(:start AS date)::timestamp AT TIME ZONE 'Asia/Kolkata'))
       AND (CAST(:end AS date) IS NULL OR coalesce(t.transferred_at,o.observed_at,e.produced_at)<((CAST(:end AS date)+1)::timestamp AT TIME ZONE 'Asia/Kolkata'))'''
    return page(c,FIELDS,SOURCE,where,dict(product=f.product_id,batch=batch_id,transfer=transfer_id,event=production_event_id,offer=price_observation_id,
      kind=alert_type,city=f.city,category=f.category,unit=f.unit,stage=f.stage,start=f.start,end=f.end),page_number,15,'x.detected_at DESC,x.id DESC')

@router.get('/{record_id}',response_model=dict[str,Any])
def detail(record_id:int,c=Depends(database)):
    result=rows(c,f'SELECT {FIELDS} FROM {SOURCE} WHERE x.id=:id',{'id':record_id})
    if not result:raise HTTPException(404,'Model observation not found')
    return result[0]
