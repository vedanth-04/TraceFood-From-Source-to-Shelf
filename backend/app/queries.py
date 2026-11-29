"""M3 read models. Every query uses the current runtime engine and bound values."""
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text
from app import schemas

router=APIRouter(prefix='/api/ui',tags=['Application queries'])


def database():
    from app.main import engine
    with engine.connect() as c:
        with c.begin():
            c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            yield c


def rows(c,sql,params=None):return [dict(r) for r in c.execute(text(sql),params or {}).mappings()]


def one(c,table,record_id):
    r=c.execute(text(f'SELECT * FROM {table} WHERE id=:id'),{'id':record_id}).mappings().one_or_none()
    if r is None:raise HTTPException(404,'Record not found')
    return dict(r)


class Journey(BaseModel):
    stages:list[dict[str,Any]]
    routes:list[list[str]]


class BatchCard(schemas.BatchResult):
    product_name:str
    kind:Literal['RAW','FINISHED']
    unit:str
    creator_name:str
    creator_kind:str
    stock_quantity:Decimal
    eligible_quantity:Decimal
    journey:Journey
    stock_status:str
    risk_status:str='No reported risk'


class DirectoryRow(schemas.ParticipantResult):
    product_names:list[str]
    batch_count:int


class StockRow(schemas.InventoryResult):
    code:str
    product_id:int
    product_name:str
    kind:str
    produced_at:datetime
    expires_at:datetime|None


class RecordPage(BaseModel):
    items:list[dict[str,Any]]
    total:int
    page:int
    page_size:int


class Summary(BaseModel):
    farms:int
    facilities:int
    retailers:int
    batches:int
    recent_batches:list[BatchCard]


def page(c,select,source,where,params,page,page_size,order):
    p=dict(params,limit=page_size,offset=(page-1)*page_size)
    count=c.execute(text(f'SELECT count(*) FROM {source} WHERE {where}'),p).scalar_one()
    items=rows(c,f'SELECT {select} FROM {source} WHERE {where} ORDER BY {order} LIMIT :limit OFFSET :offset',p)
    return dict(items=items,total=count,page=page,page_size=page_size)


def journeys(c,ids):
    if not ids:return {}
    # A compact aggregation of real related material routes, not a layout of fake nodes.
    p={'ids':ids}
    roots="""WITH roots AS (
       SELECT id AS root_id,id AS bid FROM batches WHERE id=ANY(:ids)
       UNION SELECT output_batch_id,input_batch_id FROM v_batch_lineage WHERE output_batch_id=ANY(:ids)
       UNION SELECT input_batch_id,output_batch_id FROM v_batch_lineage WHERE input_batch_id=ANY(:ids))"""
    stages=rows(c,roots+""" SELECT r.root_id,p.kind,count(DISTINCT p.id) AS count,
       array_agg(DISTINCT p.name ORDER BY p.name) AS names
       FROM roots r JOIN v_inventory v ON v.batch_id=r.bid JOIN participants p ON p.id=v.participant_id
       GROUP BY r.root_id,p.kind""",p)
    routes=rows(c,roots+""" SELECT DISTINCT r.root_id,s.kind AS source,d.kind AS destination
       FROM roots r JOIN transfers t ON t.batch_id=r.bid JOIN participants s ON s.id=t.source_id
       JOIN participants d ON d.id=t.destination_id""",p)
    result={bid:dict(stages=[],routes=[]) for bid in ids}
    for x in stages:result[x.pop('root_id')]['stages'].append(x)
    for x in routes:result[x['root_id']]['routes'].append([x['source'],x['destination']])
    return result


BATCH_SOURCE='batches b JOIN products p ON p.id=b.product_id JOIN participants a ON a.id=b.created_by_participant_id'
BATCH_FIELDS="""b.*,p.name AS product_name,p.kind,p.canonical_unit AS unit,a.name AS creator_name,a.kind AS creator_kind,
 CASE WHEN b.expires_at<=CURRENT_TIMESTAMP THEN 'Expired' WHEN (SELECT coalesce(sum(quantity),0) FROM v_inventory WHERE batch_id=b.id)>0 THEN 'Stock recorded' ELSE 'Depleted' END AS stock_status,
 (SELECT coalesce(sum(quantity),0) FROM v_inventory WHERE batch_id=b.id) AS stock_quantity,
 (SELECT coalesce(sum(eligible_quantity),0) FROM v_inventory WHERE batch_id=b.id) AS eligible_quantity"""


def risk_sets(c):
    if not c.execute(text("SELECT EXISTS(SELECT 1 FROM defect_reports WHERE status='OPEN')")).scalar_one():return set(),set()
    from app.traceability import material,active
    nodes,edges=material(c);_,impact=active(c,nodes,edges)
    return ({nodes[n['id']]['batch_id'] for n in impact['nodes']},
            {nodes[n['id']]['batch_id'] for n in impact['nodes'] if n['source']})


def batch_page(c,where,params,page_number=1,size=12,risk=None):
    result=page(c,BATCH_FIELDS,BATCH_SOURCE,where,params,page_number,size,'b.produced_at DESC,b.id DESC')
    graph=journeys(c,[r['id'] for r in result['items']])
    affected,sources=risk if risk is not None else risk_sets(c)
    for r in result['items']:
        r['journey']=graph[r['id']]
        r['risk_status']='Report source' if r['id'] in sources else 'Potentially affected' if r['id'] in affected else 'No reported risk'
    return result


@router.get('/summary',response_model=Summary)
def summary(c=Depends(database)):
    data={r['kind']:r['n'] for r in rows(c,'SELECT kind,count(*) AS n FROM participants GROUP BY kind')}
    return dict(farms=data.get('FARM',0),facilities=data.get('FACILITY',0),retailers=data.get('RETAILER',0),
                batches=c.execute(text('SELECT count(*) FROM batches')).scalar_one(),recent_batches=batch_page(c,'TRUE',{},1,8)['items'])


@router.get('/options',response_model=dict[str,Any])
def options(c=Depends(database)):
    recipes=rows(c,'SELECT r.*,p.name AS product_name,p.canonical_unit AS unit FROM recipes r JOIN products p ON p.id=r.output_product_id ORDER BY p.name,r.version')
    ingredients=rows(c,'SELECT ri.*,p.name AS product_name,p.canonical_unit AS unit FROM recipe_ingredients ri JOIN products p ON p.id=ri.product_id ORDER BY ri.recipe_id,p.name')
    for r in recipes:r['ingredients']=[i for i in ingredients if i['recipe_id']==r['id']]
    return dict(participants=rows(c,'SELECT * FROM participants ORDER BY name LIMIT 10000'),products=rows(c,'SELECT * FROM products ORDER BY name LIMIT 10000'),
                recipes=recipes,cities=[r['city'] for r in rows(c,'SELECT DISTINCT city FROM participants ORDER BY city')])


@router.get('/participants',response_model=schemas.PageResult[DirectoryRow])
def participants(kind:Literal['FARM','FACILITY','RETAILER'],q:str=Query('',max_length=100),city:str='',facility_type:str='',product_id:int|None=None,
                 page_number:int=Query(1,alias='page',ge=1),page_size:int=Query(12,ge=1,le=100),c=Depends(database)):
    where="""a.kind=:kind AND (a.name ILIKE :q OR a.code ILIKE :q OR a.city ILIKE :q)
       AND (:city='' OR a.city=:city) AND (:sub='' OR a.facility_type=:sub)
       AND (CAST(:product AS bigint) IS NULL OR EXISTS(SELECT 1 FROM v_inventory v JOIN batches b ON b.id=v.batch_id WHERE v.participant_id=a.id AND b.product_id=:product)
            OR EXISTS(SELECT 1 FROM price_observations o WHERE o.participant_id=a.id AND o.product_id=:product))"""
    result=page(c,'a.*','participants a',where,dict(kind=kind,q='%'+q+'%',city=city,sub=facility_type,product=product_id),page_number,page_size,'a.name,a.id')
    for item in result['items']:
        item['product_names']=[r['name'] for r in rows(c,"""SELECT DISTINCT p.name FROM products p WHERE p.id IN (
        SELECT b.product_id FROM batches b JOIN v_inventory v ON v.batch_id=b.id WHERE v.participant_id=:id
        UNION SELECT product_id FROM price_observations WHERE participant_id=:id) ORDER BY p.name""",{'id':item['id']})]
        item['batch_count']=c.execute(text('SELECT count(*) FROM v_inventory WHERE participant_id=:id'),{'id':item['id']}).scalar_one()
    return result


@router.get('/participants/{record_id}',response_model=dict[str,Any])
def participant_detail(record_id:int,c=Depends(database)):
    p=one(c,'participants',record_id)
    products=rows(c,"""SELECT * FROM products WHERE id IN (
       SELECT b.product_id FROM batches b JOIN v_inventory v ON v.batch_id=b.id WHERE v.participant_id=:id
       UNION SELECT product_id FROM price_observations WHERE participant_id=:id) ORDER BY name""",{'id':record_id})
    return dict(participant=p,products=products)


@router.get('/participants/{record_id}/connections',response_model=RecordPage)
def connections(record_id:int,page_number:int=Query(1,alias='page',ge=1),page_size:int=Query(20,ge=1,le=100),c=Depends(database)):
    one(c,'participants',record_id)
    source="""(SELECT t.source_id AS pid,'Supplier' AS relation FROM transfers t WHERE t.destination_id=:id
       UNION SELECT t.destination_id,'Customer' FROM transfers t WHERE t.source_id=:id) x JOIN participants p ON p.id=x.pid"""
    return page(c,'p.*,x.relation',source,'TRUE',{'id':record_id},page_number,page_size,'p.name,x.relation')


@router.get('/batches',response_model=schemas.PageResult[BatchCard])
def batches(q:str=Query('',max_length=100),product_id:int|None=None,participant_id:int|None=None,kind:str='',city:str='',risk:Literal['','affected','source','clear']='',
            from_date:date|None=None,to_date:date|None=None,lineage_id:int|None=None,
            page_number:int=Query(1,alias='page',ge=1),page_size:int=Query(12,ge=1,le=100),c=Depends(database)):
    if from_date and to_date and from_date>to_date:raise HTTPException(422,'Start date must precede end date')
    where="""(b.code ILIKE :q OR p.name ILIKE :q) AND (CAST(:product AS bigint) IS NULL OR b.product_id=:product)
       AND (:kind='' OR p.kind=:kind)
       AND (CAST(:participant AS bigint) IS NULL OR EXISTS(SELECT 1 FROM v_inventory v WHERE v.batch_id=b.id AND v.participant_id=:participant))
       AND (:city='' OR EXISTS(SELECT 1 FROM v_inventory v JOIN participants a ON a.id=v.participant_id WHERE v.batch_id=b.id AND a.city=:city))
       AND (CAST(:start AS date) IS NULL OR b.produced_at>=(CAST(:start AS date)::timestamp AT TIME ZONE 'Asia/Kolkata'))
       AND (CAST(:end AS date) IS NULL OR b.produced_at<((CAST(:end AS date)+1)::timestamp AT TIME ZONE 'Asia/Kolkata'))
       AND (CAST(:lineage AS bigint) IS NULL OR b.id=:lineage OR b.id IN(SELECT input_batch_id FROM v_batch_lineage WHERE output_batch_id=:lineage UNION SELECT output_batch_id FROM v_batch_lineage WHERE input_batch_id=:lineage))"""
    affected,sources=risk_sets(c)
    if risk:where+=(' AND NOT b.id=ANY(:risk_ids)' if risk=='clear' else ' AND b.id=ANY(:risk_ids)')
    return batch_page(c,where,dict(q='%'+q+'%',product=product_id,participant=participant_id,kind=kind,city=city,start=from_date,end=to_date,lineage=lineage_id,risk_ids=sorted(sources if risk=='source' else affected)),page_number,page_size,(affected,sources))


@router.get('/batches/{record_id}',response_model=dict[str,Any])
def batch_detail(record_id:int,c=Depends(database)):
    one(c,'batches',record_id)
    batch=batch_page(c,'b.id=:id',{'id':record_id},1,1)['items'][0]
    relationships=rows(c,"""SELECT b.id,b.code,p.name AS product_name,CASE WHEN l.output_batch_id=:id THEN 'Input' ELSE 'Output' END AS relation
        FROM v_batch_lineage l JOIN batches b ON b.id=CASE WHEN l.output_batch_id=:id THEN l.input_batch_id ELSE l.output_batch_id END
        JOIN products p ON p.id=b.product_id WHERE l.input_batch_id=:id OR l.output_batch_id=:id ORDER BY b.id LIMIT 20""",{'id':record_id})
    event=rows(c,'SELECT id,recipe_id FROM production_events WHERE output_batch_id=:id',{'id':record_id})
    return dict(batch=batch,related=relationships,production_event_id=event[0]['id'] if event else None)


@router.get('/stock',response_model=schemas.PageResult[StockRow])
def stock(participant_id:int|None=None,batch_id:int|None=None,product_id:int|None=None,q:str=Query('',max_length=100),eligible:bool=True,raw:bool=False,
          page_number:int=Query(1,alias='page',ge=1),page_size:int=Query(20,ge=1,le=100),c=Depends(database)):
    source='v_inventory v JOIN batches b ON b.id=v.batch_id JOIN products p ON p.id=b.product_id'
    where="""(CAST(:participant AS bigint) IS NULL OR v.participant_id=:participant) AND (CAST(:batch AS bigint) IS NULL OR v.batch_id=:batch)
       AND (CAST(:product AS bigint) IS NULL OR b.product_id=:product) AND (NOT :eligible OR v.eligible_quantity>0)
       AND (NOT :raw OR p.kind='RAW') AND (b.code ILIKE :q OR p.name ILIKE :q)"""
    return page(c,'v.*,b.code,b.product_id,p.name AS product_name,p.kind,b.produced_at,b.expires_at',source,where,
                dict(participant=participant_id,batch=batch_id,product=product_id,q='%'+q+'%',eligible=eligible,raw=raw),page_number,page_size,'b.produced_at DESC,b.id DESC,v.participant_id')


@router.get('/activity',response_model=RecordPage)
def activity(section:Literal['transfers','manufacturing','offers']='transfers',participant_id:int|None=None,batch_id:int|None=None,
             page_number:int=Query(1,alias='page',ge=1),page_size:int=Query(15,ge=1,le=100),c=Depends(database)):
    params=dict(participant=participant_id,batch=batch_id)
    if section=='transfers':
        source='transfers t JOIN batches b ON b.id=t.batch_id JOIN products p ON p.id=b.product_id JOIN participants s ON s.id=t.source_id JOIN participants d ON d.id=t.destination_id'
        fields='t.*,p.name AS product_name,p.canonical_unit AS unit,b.code AS batch_code,s.name AS source_name,d.name AS destination_name'
        where='(CAST(:participant AS bigint) IS NULL OR t.source_id=:participant OR t.destination_id=:participant) AND (CAST(:batch AS bigint) IS NULL OR t.batch_id=:batch)';order='t.transferred_at DESC,t.id DESC'
    elif section=='offers':
        source='price_observations t JOIN products p ON p.id=t.product_id JOIN participants s ON s.id=t.participant_id LEFT JOIN batches b ON b.id=t.batch_id'
        fields='t.*,p.name AS product_name,p.canonical_unit AS unit,b.code AS batch_code,s.name AS participant_name'
        where='(CAST(:participant AS bigint) IS NULL OR t.participant_id=:participant) AND (CAST(:batch AS bigint) IS NULL OR t.batch_id=:batch)';order='t.observed_at DESC,t.id DESC'
    else:
        source='production_events t JOIN batches b ON b.id=t.output_batch_id JOIN products p ON p.id=b.product_id JOIN participants s ON s.id=t.facility_id JOIN recipes r ON r.id=t.recipe_id'
        fields="""t.id,t.output_batch_id,t.facility_id,t.produced_at,t.recipe_id,r.code AS recipe_code,b.code AS batch_code,b.initial_quantity AS quantity,p.name AS product_name,p.canonical_unit AS unit,s.name AS facility_name,
           (SELECT jsonb_agg(jsonb_build_object('id',ib.id,'code',ib.code,'quantity',i.quantity_used::text,'unit',ip.canonical_unit,'product_name',ip.name) ORDER BY ib.id)
           FROM production_inputs i JOIN batches ib ON ib.id=i.input_batch_id JOIN products ip ON ip.id=ib.product_id WHERE i.event_id=t.id) AS inputs"""
        where='(CAST(:participant AS bigint) IS NULL OR t.facility_id=:participant) AND (CAST(:batch AS bigint) IS NULL OR t.output_batch_id=:batch OR EXISTS(SELECT 1 FROM production_inputs i WHERE i.event_id=t.id AND i.input_batch_id=:batch))';order='t.produced_at DESC,t.id DESC'
    return page(c,fields,source,where,params,page_number,page_size,order)


@router.get('/records/{entity}/{record_id}',response_model=dict[str,Any])
def record(entity:Literal['transfers','price_observations','production_events','defect_reports','anomaly_alerts'],record_id:int,c=Depends(database)):
    data=one(c,entity,record_id);data.pop('created_transaction',None)
    if entity in ('transfers','price_observations','production_events'):
        product_id=data.get('product_id')
        if product_id is None:
            b=one(c,'batches',data.get('batch_id') or data['output_batch_id'])
            product_id=b['product_id']
        product=one(c,'products',product_id)
        data.update(product_name=product['name'],unit=product['canonical_unit'])
    links=[]
    for key,value in list(data.items()):
        if key in ['batch_id','output_batch_id'] and value:
            b=one(c,'batches',value);links.append(dict(label=b['code'],href=f'/batches/{value}'))
        if key in ['source_id','destination_id','participant_id','facility_id'] and value:
            p=one(c,'participants',value);links.append(dict(label=p['name'],href=f'/participants/{value}'))
    if entity=='production_events':
        data['inputs']=rows(c,'SELECT i.input_batch_id,b.code,i.quantity_used,p.canonical_unit AS unit FROM production_inputs i JOIN batches b ON b.id=i.input_batch_id JOIN products p ON p.id=b.product_id WHERE event_id=:id ORDER BY b.id',{'id':record_id})
        for i in data['inputs']:links.append(dict(label=i['code'],href=f'/batches/{i["input_batch_id"]}'))
    if entity=='anomaly_alerts':
        for key,target in [('transfer_id','transfers'),('production_event_id','production_events'),('price_observation_id','price_observations')]:
            if data.get(key):links.append(dict(label='Open source record',href=f'/records/{target}/{data[key]}'))
    return dict(entity=entity,record=data,links=links)


class QuoteRequest(BaseModel):
    quantity:schemas.Amount
    unit_price:schemas.Amount


class Quote(BaseModel):
    total_amount:Decimal
    currency:Literal['INR']='INR'


@router.post('/quote',response_model=Quote)
def quote(body:QuoteRequest,c=Depends(database)):
    return dict(total_amount=c.execute(text('SELECT CAST(:q AS numeric)*CAST(:p AS numeric)'),{'q':body.quantity,'p':body.unit_price}).scalar_one())


@router.get('/recipe-plan/{record_id}',response_model=list[dict[str,Any]])
def recipe_plan(record_id:int,quantity:Decimal=Query(gt=0,le=100000000,decimal_places=6),c=Depends(database)):
    one(c,'recipes',record_id)
    return rows(c,"""SELECT ri.product_id,p.name AS product_name,p.canonical_unit AS unit,
        ri.reference_quantity*CAST(:q AS numeric)/r.reference_output_quantity AS quantity
        FROM recipe_ingredients ri JOIN recipes r ON r.id=ri.recipe_id JOIN products p ON p.id=ri.product_id
        WHERE ri.recipe_id=:id ORDER BY p.name""",{'id':record_id,'q':quantity})


class SearchResult(BaseModel):
    group:str
    label:str
    description:str
    href:str


@router.get('/search',response_model=list[SearchResult])
def search(q:str=Query(min_length=2,max_length=100),c=Depends(database)):
    pattern='%'+q.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%';p={'q':pattern}
    result=[]
    for r in rows(c,'SELECT * FROM participants WHERE name ILIKE :q OR code ILIKE :q OR city ILIKE :q ORDER BY name,id LIMIT 6',p):
        result.append(dict(group={'FARM':'Farms','FACILITY':'Facilities','RETAILER':'Retailers'}[r['kind']],label=r['name'],description=r['code']+' · '+r['city'],href=f'/participants/{r["id"]}'))
    for r in rows(c,'SELECT id,name,canonical_unit FROM products WHERE name ILIKE :q ORDER BY name LIMIT 5',p):
        result.append(dict(group='Products',label=r['name'],description='Batches · '+r['canonical_unit'],href=f'/batches?product_id={r["id"]}'))
    for r in rows(c,'SELECT b.id,b.code,p.name FROM batches b JOIN products p ON p.id=b.product_id WHERE b.code ILIKE :q ORDER BY b.id LIMIT 5',p):
        result.append(dict(group='Batches',label=r['code'],description=r['name'],href=f'/batches/{r["id"]}'))
    for table,group in [('transfers','Transfers'),('defect_reports','Defect reports')]:
        for r in rows(c,f'SELECT id,code,batch_id FROM {table} WHERE code ILIKE :q ORDER BY id LIMIT 4',p):
            result.append(dict(group=group,label=r['code'],description='Recorded batch activity',href=f'/records/{table}/{r["id"]}'))
    for r in rows(c,'SELECT DISTINCT city FROM participants WHERE city ILIKE :q ORDER BY city LIMIT 4',p):
        result.append(dict(group='Locations',label=r['city'],description='Browse batches at this location',href='/batches?'+urlencode({'city':r['city']})))
    return result
