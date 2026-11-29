from decimal import Decimal
from datetime import datetime
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from fastapi.encoders import jsonable_encoder
from app.config import settings
from app import schemas, services

app = FastAPI(title='TraceFood', version='0.7.0')
engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)


def encode(value):
    return jsonable_encoder(value, custom_encoder={Decimal:str})


@app.exception_handler(DBAPIError)
def database_error(request: Request, exc: DBAPIError):
    code = getattr(exc.orig, 'sqlstate', '')
    if code in ('23514','23503','23505','23502','P0002'):
        message = getattr(getattr(exc.orig,'diag',None),'message_primary',None) or 'Database validation failed'
        return JSONResponse(status_code=409 if code=='23505' else 422,content={'detail':message})
    return JSONResponse(status_code=503, content={'detail':'Database operation unavailable; no partial write was committed'})


def mutate(fn, body):
    try:
        with engine.begin() as c:
            result=fn(c,body.model_dump())
        return encode(result)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


@app.get('/api/health')
def health():
    with engine.connect() as c:
        version=c.execute(text('SHOW server_version')).scalar_one()
    return {'database':'PostgreSQL','version':version,'milestone':'M7','synthetic_demo':True}


@app.post('/api/participants',status_code=201,response_model=schemas.ParticipantResult)
def participant(body: schemas.Participant):
    return mutate(lambda c,d:services.insert(c,'participants',d),body)


@app.post('/api/products',status_code=201,response_model=schemas.ProductResult)
def product(body: schemas.Product):
    return mutate(lambda c,d:services.insert(c,'products',d),body)


@app.post('/api/batches/raw',status_code=201,response_model=schemas.BatchResult)
def raw(body: schemas.RawBatch):
    return mutate(services.raw_batch,body)


@app.post('/api/transfers',status_code=201,response_model=schemas.TransferResult)
def transfer(body: schemas.Transfer):
    return mutate(lambda c,d:services.insert(c,'transfers',d),body)


@app.post('/api/manufacture',status_code=201,response_model=schemas.ManufactureResult)
def manufacture(body: schemas.Manufacture):
    return mutate(services.manufacture,body)


@app.post('/api/price-observations',status_code=201,response_model=schemas.OfferResult)
def offer(body: schemas.Offer):
    return mutate(lambda c,d:services.insert(c,'price_observations',d),body)


def listing(table, page, page_size, where='TRUE', params=None):
    params=dict(params or {}, limit=page_size, offset=(page-1)*page_size)
    with engine.connect() as c:
        with c.begin():
            c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            total=c.execute(text(f'SELECT count(*) FROM {table} WHERE {where}'),params).scalar_one()
            rows=c.execute(text(f'SELECT * FROM {table} WHERE {where} ORDER BY id LIMIT :limit OFFSET :offset'),params).mappings().all()
    return encode({'items':[dict(r) for r in rows],'total':total,'page':page,'page_size':page_size})


Page=Query(1,ge=1)
Size=Query(25,ge=1,le=100)


@app.get('/api/participants',response_model=schemas.PageResult[schemas.ParticipantResult])
def participants(page:int=Page,page_size:int=Size,q:str=Query('',max_length=100),kind:str|None=None):
    return listing('participants',page,page_size,"(name ILIKE :q OR city ILIKE :q OR code ILIKE :q) AND (CAST(:kind AS text) IS NULL OR kind=:kind)",{'q':'%'+q+'%','kind':kind})


@app.get('/api/products',response_model=schemas.PageResult[schemas.ProductResult])
def products(page:int=Page,page_size:int=Size):
    return listing('products',page,page_size)


@app.get('/api/batches',response_model=schemas.PageResult[schemas.BatchResult])
def batches(page:int=Page,page_size:int=Size):
    return listing('batches',page,page_size)


@app.get('/api/recipes',response_model=schemas.PageResult[schemas.RecipeResult])
def recipes(page:int=Page,page_size:int=Size):
    return listing('recipes',page,page_size)


@app.get('/api/participants/{participant_id}/inventory',response_model=schemas.InventoryList)
def inventory(participant_id:int):
    with engine.connect() as c:
        rows=c.execute(text('SELECT * FROM v_inventory WHERE participant_id=:id ORDER BY batch_id'),{'id':participant_id}).mappings().all()
    return encode({'items':[dict(r) for r in rows]})


from app.queries import router as query_router
app.include_router(query_router)
from app.traceability import router as trace_router
app.include_router(trace_router)
from app.market import router as market_router
app.include_router(market_router)
from app.anomalies import router as anomaly_router
app.include_router(anomaly_router)
from app.assistant import router as assistant_router
app.include_router(assistant_router)


@app.get('/api/{entity}/{record_id}',response_model=schemas.ParticipantResult | schemas.ProductResult | schemas.BatchResult | schemas.TransferResult | schemas.EventResult | schemas.OfferResult)
def detail(entity:str,record_id:int):
    if entity not in {'participants','products','batches','transfers','production_events','price_observations'}:
        raise HTTPException(404,'Unknown record type')
    with engine.connect() as c:
        row=c.execute(text(f'SELECT * FROM {entity} WHERE id=:id'),{'id':record_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404,'Record not found')
    return encode(dict(row))
