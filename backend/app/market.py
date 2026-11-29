"""Comparable market read models. Trade quantities never include retail offers."""
import csv
import io
from datetime import date,timedelta
from decimal import Decimal
from typing import Any,Literal
from fastapi import APIRouter,Depends,HTTPException,Query
from fastapi.responses import Response
from sqlalchemy import text
from app.queries import database,rows,one

router=APIRouter(prefix='/api/market',tags=['Market'])

class Filters:
    def __init__(self,product_id:int|None=None,category:str=Query('',max_length=200),city:str=Query('',max_length=200),
      stage:Literal['','FARM','FACILITY','RETAILER']='',unit:Literal['','kg','litre','packet','bottle','item']='',
      from_date:date|None=None,to_date:date|None=None):
        self.product_id=product_id;self.category=category;self.city=city;self.stage=stage;self.unit=unit;self.start=from_date;self.end=to_date

SOURCE='v_market_observations o JOIN products p ON p.id=o.product_id JOIN participants a ON a.id=o.participant_id'
CONTEXT="""(CAST(:product AS bigint) IS NULL OR o.product_id=:product) AND (:category='' OR p.category=:category)
 AND (:city='' OR o.city=:city) AND (:stage='' OR o.stage=:stage) AND (:unit='' OR o.unit=:unit)"""
PERIOD="o.observed_at>=(CAST(:start AS date)::timestamp AT TIME ZONE 'Asia/Kolkata') AND o.observed_at<((CAST(:end AS date)+1)::timestamp AT TIME ZONE 'Asia/Kolkata')"

def parameters(c,f):
    bounds=c.execute(text("SELECT min((observed_at AT TIME ZONE 'Asia/Kolkata')::date),max((observed_at AT TIME ZONE 'Asia/Kolkata')::date) FROM v_market_observations")).one()
    end=f.end or bounds[1] or date.today();start=f.start or end-timedelta(days=29)
    if start>end or (end-start).days>3660:raise HTTPException(422,'Choose an ordered date range of at most ten years')
    return dict(product=f.product_id,category=f.category,city=f.city,stage=f.stage,unit=f.unit,start=start,end=end)

def stats(c,p,by_stage=False,by_city=False):
    dimension=',o.stage' if by_stage else ',o.city' if by_city else ''
    output=',stage' if by_stage else ',city' if by_city else ''
    ordering="CASE stage WHEN 'FARM' THEN 0 WHEN 'FACILITY' THEN 1 ELSE 2 END,basis" if by_stage else 'city,basis' if by_city else 'basis'
    group='o.product_id,p.name,o.unit,o.basis'+dimension
    return rows(c,f'''WITH grouped AS (
      SELECT o.product_id,p.name AS product_name,o.unit,o.basis{dimension},count(*) AS observations,
      sum(o.quantity) AS transfer_volume,sum(o.total_amount) AS transfer_amount,
      avg(o.unit_price) AS unweighted_price,min(o.unit_price) AS minimum,max(o.unit_price) AS maximum,
      array_agg(o.unit_price ORDER BY o.unit_price) AS prices
      FROM {SOURCE} WHERE {CONTEXT} AND {PERIOD} GROUP BY {group})
      SELECT product_id,product_name,unit,basis{output},observations,transfer_volume,transfer_amount,minimum,maximum,
      CASE WHEN basis='TRADE' THEN transfer_amount/nullif(transfer_volume,0) ELSE unweighted_price END AS average_price,
      (prices[((observations+1)/2)::int]+prices[((observations+2)/2)::int])/2 AS median
      FROM grouped ORDER BY product_name,{ordering}''',p)

def summary(c,p):
    current=stats(c,p);days=(p['end']-p['start']).days+1
    previous=stats(c,dict(p,start=p['start']-timedelta(days=days),end=p['start']-timedelta(days=1)))
    previous={(r['product_id'],r['basis']):r for r in previous}
    result={}
    for r in current:
        prior=previous.get((r['product_id'],r['basis']))
        r['previous_average']=prior['average_price'] if prior else None
        r['change_percent']=(r['average_price']/prior['average_price']-1)*100 if prior else None
        item=result.setdefault(r['product_id'],dict(product_id=r['product_id'],product_name=r['product_name'],unit=r['unit'],trade=None,offer=None))
        item['trade' if r['basis']=='TRADE' else 'offer']=r
    return list(result.values())

@router.get('/options',response_model=dict[str,Any])
def options(c=Depends(database)):
    p=parameters(c,Filters(category='',city=''))
    return dict(from_date=p['start'],to_date=p['end'],categories=[r['category'] for r in rows(c,'SELECT DISTINCT category FROM products ORDER BY category')])

@router.get('/summary',response_model=dict[str,Any])
def products(f:Filters=Depends(),c=Depends(database)):
    p=parameters(c,f);return dict(items=summary(c,p),from_date=p['start'],to_date=p['end'],currency='INR',timezone='Asia/Kolkata')

@router.get('/snapshot',response_model=dict[str,Any])
def snapshot(c=Depends(database)):
    p=parameters(c,Filters(category='',city=''))
    items=[r for r in summary(c,p) if r['trade']]
    return dict(items=items[:4],from_date=p['start'],to_date=p['end'])

@router.get('/series',response_model=dict[str,Any])
def series(f:Filters=Depends(),c=Depends(database)):
    if f.product_id is None:raise HTTPException(422,'Choose one product for a comparable price chart')
    one(c,'products',f.product_id);p=parameters(c,f)
    data=rows(c,f'''SELECT (o.observed_at AT TIME ZONE 'Asia/Kolkata')::date AS day,
      sum(o.total_amount) FILTER(WHERE o.basis='TRADE')/nullif(sum(o.quantity) FILTER(WHERE o.basis='TRADE'),0) AS trade_price,
      avg(o.unit_price) FILTER(WHERE o.basis='RETAIL_OFFER') AS offer_price,
      sum(o.quantity) FILTER(WHERE o.basis='TRADE') AS transfer_volume
      FROM {SOURCE} WHERE {CONTEXT} AND {PERIOD} GROUP BY day ORDER BY day''',p)
    by_day={r['day']:r for r in data};result=[];day=p['start']
    while day<=p['end']:
        result.append(by_day.get(day,dict(day=day,trade_price=None,offer_price=None,transfer_volume=None)));day+=timedelta(days=1)
    return dict(items=result,stages=stats(c,p,True),locations=stats(c,p,by_city=True),from_date=p['start'],to_date=p['end'])

def records(c,p,basis,page=1,size=25,export=False):
    where=f"{CONTEXT} AND {PERIOD} AND (:basis='' OR o.basis=:basis)";params=dict(p,basis=basis,limit=size,offset=(page-1)*size)
    total=c.execute(text(f'SELECT count(*) FROM {SOURCE} WHERE {where}'),params).scalar_one()
    if export and total>100000:raise HTTPException(413,'More than 100,000 observations; narrow the export filters')
    data=rows(c,f'''SELECT o.*,p.name AS product_name,a.name AS participant_name,
      CASE WHEN o.basis='TRADE' THEN '/records/transfers/' ELSE '/records/price_observations/' END||o.record_id AS record_href,
      (SELECT count(*) FROM anomaly_alerts x WHERE x.status='OPEN' AND
       ((o.basis='TRADE' AND x.transfer_id=o.record_id) OR (o.basis='RETAIL_OFFER' AND x.price_observation_id=o.record_id))) AS anomaly_count
      FROM {SOURCE} WHERE {where} ORDER BY o.observed_at DESC,o.basis,o.record_id DESC {'LIMIT :limit OFFSET :offset' if not export else ''}''',params)
    return dict(items=data,total=total,page=page,page_size=size)

@router.get('/records',response_model=dict[str,Any])
def observations(f:Filters=Depends(),basis:Literal['','TRADE','RETAIL_OFFER']='',page:int=Query(1,ge=1),c=Depends(database)):
    return records(c,parameters(c,f),basis,page)

@router.get('/export.csv')
def export(f:Filters=Depends(),basis:Literal['','TRADE','RETAIL_OFFER']='',c=Depends(database)):
    data=records(c,parameters(c,f),basis,export=True);out=io.StringIO(newline='')
    fields=['basis','record_id','product_name','unit','stage','city','participant_name','batch_id','observed_at','unit_price','quantity','total_amount']
    writer=csv.writer(out);writer.writerow(fields)
    for r in data['items']:
        values=[]
        for key in fields:
            value=r.get(key);value=value.isoformat() if hasattr(value,'isoformat') else '' if value is None else str(value)
            if key in ('product_name','city','participant_name') and value.lstrip().startswith(('=','+','-','@')):value="'"+value
            values.append(value)
        writer.writerow(values)
    return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="TraceFood_Market_INR_UTC.csv"'})
