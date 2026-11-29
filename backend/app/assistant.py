"""Validated read-only SQL plus a separate signed, typed, confirmed transfer action."""
import base64,hmac,hashlib,json,re,secrets,time
from datetime import datetime,timezone
from decimal import Decimal
from typing import Any,Literal
from uuid import uuid4
import httpx
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope,Scope as SQLScope
from fastapi import APIRouter,HTTPException
from pydantic import Field,BaseModel
from sqlalchemy import create_engine,text
from sqlalchemy.exc import DBAPIError
from app import schemas,services
from app.config import settings

router=APIRouter(prefix='/api/assistant',tags=['Assistant'])
VIEWS={'participants':'id,code,kind,facility_type,name,city,state',
 'products':'id,name,category,kind,canonical_unit,net_weight_kg_per_unit',
 'batches':'id,code,product_id,created_by_participant_id,initial_quantity,produced_at,expires_at',
 'inventory':'batch_id,participant_id,unit,quantity,eligible_quantity',
 'lineage':'input_batch_id,output_batch_id,depth',
 'market':'basis,record_id,product_id,participant_id,batch_id,observed_at,unit_price,quantity,total_amount,unit,stage,city,state',
 'defects':'id,code,batch_id,participant_id,reported_at,exposure_from,defect_type,status,resolved_at',
 'anomalies':'id,alert_type,batch_id,transfer_id,production_event_id,price_observation_id,model_version,score,detected_at,status,product_name,observed,baseline'}
FUNCTIONS={'AND','OR','NOT','COUNT','SUM','AVG','MIN','MAX','ABS','ROUND','COALESCE','NULLIF','CASE','IF','CAST','CURRENT_DATE','CURRENT_TIMESTAMP','DATE_TRUNC','TIMESTAMP_TRUNC','EXTRACT','LOWER','UPPER','LENGTH','ROW_NUMBER'}
NODES=set('Select Column Identifier Table TableAlias Var From Join Where And Or Not EQ NEQ GT GTE LT LTE Is In Between Like ILike Escape Paren Literal Null Boolean Star Alias Ordered Order Group Having Limit Offset Distinct Count Sum Avg Min Max Abs Round Coalesce Nullif Case If Cast DataType DataTypeParam Interval CurrentTimestamp CurrentDate DateTrunc TimestampTrunc Extract Lower Upper Length Add Sub Mul Div Mod Neg With CTE Subquery Union Intersect Except Window RowNumber Placeholder'.split())
KEY=settings.assistant_signing_secret.encode() if settings.assistant_signing_secret else secrets.token_bytes(32)

class Context(schemas.Record):
    batch_id:schemas.ID|None=None
    participant_id:schemas.ID|None=None
    product_id:schemas.ID|None=None

class Question(schemas.Record):
    message:str=Field(min_length=1,max_length=3000)
    context:Context=Field(default_factory=Context)
    mode:Literal['auto','built-in']='auto'

class Intent(schemas.Record):
    kind:Literal['query','transfer','clarify','unsupported']
    sql:str|None=Field(default=None,max_length=12000)
    parameters:dict[str,str|int]=Field(default_factory=dict,max_length=20)
    message:str=Field(default='',max_length=600)
    source:str|None=Field(default=None,max_length=200)
    destination:str|None=Field(default=None,max_length=200)
    product:str|None=Field(default=None,max_length=200)
    batch:str|None=Field(default=None,max_length=100)
    quantity:schemas.Amount|None=None
    unit:str|None=Field(default=None,max_length=30)
    unit_price:schemas.Amount|None=None

def validate_sql(sql):
    if len(sql)>12000:raise ValueError('Query is too long')
    statements=sqlglot.parse(sql,read='postgres')
    if len(statements)!=1 or not isinstance(statements[0],(exp.Select,exp.Union,exp.Intersect,exp.Except)):raise ValueError('One SELECT query is required')
    tree=statements[0];nodes=list(tree.walk())
    if len(nodes)>400 or len(list(tree.find_all(exp.Join)))>4:raise ValueError('Query complexity exceeds the supported limit')
    for node in nodes:
        if isinstance(node,exp.With) and node.args.get('recursive'):raise ValueError('User-generated recursive queries are not supported')
        if type(node).__name__ not in NODES:raise ValueError('Unsupported SQL construct: '+type(node).__name__)
        if isinstance(node,exp.Func) and node.sql_name() not in FUNCTIONS:raise ValueError('SQL function is not allowed')
        if isinstance(node,exp.Column) and (node.args.get('db') or node.args.get('catalog')):raise ValueError('Qualified column schemas are not allowed')
        if isinstance(node,exp.Cast):
            if node.to.sql(dialect='postgres').split('(')[0].upper() not in {'TEXT','INT','BIGINT','DECIMAL','DATE','TIMESTAMP','TIMESTAMPTZ','DOUBLE PRECISION'}:raise ValueError('Unsupported SQL cast')
        if isinstance(node,exp.Var) and (not isinstance(node.parent,(exp.Interval,exp.Extract)) or str(node.this).upper() not in {'DAY','MONTH','YEAR','HOUR','MINUTE','SECOND','DOW','DAYS','MONTHS','YEARS','HOURS','MINUTES','SECONDS'}):raise ValueError('Unsupported date part')
        if isinstance(node,exp.Literal) and len(str(node.this))>1000:raise ValueError('SQL literal is too long')
        if isinstance(node,exp.CTE) and node.alias_or_name.casefold() in VIEWS:raise ValueError('A CTE cannot shadow an approved view')
    for scope in traverse_scope(tree):
        for _,source in scope.selected_sources.values():
            if isinstance(source,exp.Table):
                if source.catalog or (source.db and source.db!='nlp') or source.name not in VIEWS:raise ValueError('Only approved assistant views are permitted')
            elif not isinstance(source,SQLScope):raise ValueError('Unsupported relation source')
    # Scope traversal must not leave an unexamined table or table-valued function.
    ctes={n.alias_or_name for n in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if table.catalog or (table.db and table.db!='nlp') or table.name not in (set(VIEWS)|ctes):raise ValueError('Unapproved relation')
    return re.sub(r'%\((\w+)\)s',r':\1',tree.sql(dialect='postgres'))

def reader():
    if not settings.nlp_database_url:raise HTTPException(503,'Configure the restricted NLP reader connection')
    return create_engine(settings.nlp_database_url,hide_parameters=True,pool_pre_ping=True)

def read(sql,params=None):
    try:validated=validate_sql(sql)
    except Exception as exc:raise HTTPException(422,'Read query rejected: '+str(exc)) from None
    engine=reader()
    try:
        with engine.connect() as c,c.begin():
            c.execute(text('SET TRANSACTION READ ONLY'))
            c.execute(text("SET LOCAL search_path=nlp,pg_catalog"))
            c.execute(text("SET LOCAL statement_timeout='1500ms'"))
            c.execute(text("SET LOCAL lock_timeout='500ms'"))
            result=c.execute(text('SELECT * FROM ('+validated+') AS assistant_result LIMIT 201'),params or {})
            columns=list(result.keys());rows=[dict(r) for r in result.mappings()]
            return dict(sql=validated,parameters=params or {},columns=columns,rows=rows[:200],truncated=len(rows)>200)
    except DBAPIError:raise HTTPException(422,'The read query could not complete within the permitted views, syntax or time limits') from None
    finally:engine.dispose()

def normal(s):
    s=re.sub(r'[^a-z0-9 ]',' ',s.casefold());s=re.sub(r'\b(tomatoes|potatoes|chillies)\b',lambda m:{'tomatoes':'tomato','potatoes':'potato','chillies':'chilli'}[m[0]],s)
    return ' '.join(s.split())

def catalog():
    from app.main import engine
    with engine.connect() as c:
        people=[dict(r) for r in c.execute(text('SELECT id,code,name,kind,facility_type,city FROM participants ORDER BY id')).mappings()]
        products=[dict(r) for r in c.execute(text('SELECT * FROM products ORDER BY id')).mappings()]
    return people,products

def matches(ref,items,product=False):
    if not ref:return []
    n=normal(ref)
    exact=[r for r in items if n in {normal(r.get('code','')),str(r['id']),normal(r['name'])}]
    if exact:return exact
    full=[r for r in items if re.search(r'\b'+re.escape(normal(r['name']))+r'\b',n)]
    if product and full:return [r for r in full if len(normal(r['name']))==max(len(normal(x['name'])) for x in full)]
    found=[]
    for r in items:
        name=normal(r['name']);short=re.sub(r'^fresh ','',name)
        if re.search(r'\b'+re.escape(name)+r'\b',n) or (product and re.search(r'\b'+re.escape(short)+r'\b',n)) or n in name:found.append(r)
    return found

def product_for(message,products,ctx):
    found=matches(message,products,True)
    if not found:
        words=normal(message).split()
        found=[p for p in products if any(w in normal(p['name']).split() for w in words if w in {'ketchup','puree','flour','butter','sauce'})]
    return found or ([p for p in products if p['id']==ctx.product_id] if ctx.product_id else [])

def offline(body):
    q=normal(body.message);people,products=catalog();ctx=body.context
    if re.search(r'\b(delete|drop|truncate|update|alter|grant|password|secret)\b',q):return Intent(kind='unsupported',message='I can read project facts and prepare confirmed transfers; arbitrary changes or secret access are not supported.')
    if re.search(r'\b(transfer|send|move)\b',q):
        transfer_text=body.message.casefold().replace('₹','rs ')
        match=re.search(r'(?:transfer|send|move)\s+(\d+(?:\.\d+)?)\s*(kg|kilograms?|bottles?|packets?|items?|litres?)?\s*(.*?)\s+from\s+(.*?)\s+to\s+(.*?)(?:\s+at\s+(?:rs|inr)?\s*(\d+(?:\.\d+)?).*)?$',transfer_text)
        if match:
            amount,unit,prod,src,dst,price=match.groups()
            return Intent(kind='transfer',source=src,destination=dst,product=prod,quantity=amount,unit=unit,unit_price=price)
        return Intent(kind='transfer',message='Select the source, destination, product/batch, quantity and unit price to prepare the transfer.')
    if re.search(r'\b(register|manufacture|create|insert|resolve)\b',q):return Intent(kind='unsupported',message='Use Registration for these operations. Conversational writes currently support confirmed transfers.')
    bid=re.search(r'\bb(\d+)\b',q);pid=re.search(r'\bp(\d+)\b',q)
    batch=int(bid[1]) if bid else ctx.batch_id;person=int(pid[1]) if pid else ctx.participant_id
    count=re.fullmatch(r'(?:how many|count(?: the)?)\s+(?:registered\s+)?(farms|factories|warehouses|retailers|batches|products)(?:\s+(?:are there|are registered|registered))?(?:\s+(?:in|at)\s+(.+?))?(?:\s+(by city|per city))?',q)
    if count:
        term,city,group=count.groups()
        view,condition={'farms':('participants',"kind='FARM'"),'factories':('participants',"kind='FACILITY' AND facility_type IN ('FACTORY','BOTH')"),'warehouses':('participants',"kind='FACILITY' AND facility_type IN ('WAREHOUSE','BOTH')"),'retailers':('participants',"kind='RETAILER'"),'batches':('batches','TRUE'),'products':('products','TRUE')}[term]
        if view!='participants' and (city or group):return Intent(kind='clarify',message='Location counts need a participant scope. Please specify whether you mean batch creation locations or current stock locations.')
        params={}
        if city:
            known=next((p['city'] for p in people if normal(p['city'])==city),None)
            if known is None:return Intent(kind='clarify',message='Please name a city listed in the participant directory. Built-in location filters use exact catalog cities.')
            condition+=' AND lower(city)=lower(:city)';params['city']=known
        columns='city,count(*) AS count' if group else 'count(*) AS count'
        return Intent(kind='query',sql=f'SELECT {columns} FROM {view} WHERE {condition}'+(' GROUP BY city ORDER BY city' if group else ''),parameters=params,message='Recorded database count'+(' by city' if group else '')+(' in '+city if city else '')+'.')
    if re.match(r'(?:how many|count(?: the)?)\s+(?:registered\s+)?(?:farms|factories|warehouses|retailers|batches|products)\b',q):
        return Intent(kind='unsupported',message='Built-in counts support a participant category, an exact catalog city and optional grouping by city. This additional qualification needs a broader model query or a more specific question.')
    if any(w in q for w in ['anomal','unusual']):return Intent(kind='query',sql='SELECT id,alert_type,batch_id,product_name,observed,baseline,score,model_version FROM anomalies'+(f' WHERE batch_id={batch}' if batch else '')+' ORDER BY id DESC LIMIT 50',message='Persisted model observations; scores are unusualness, not fraud probabilities.')
    if 'defect' in q and 'impact' not in q:return Intent(kind='query',sql='SELECT code,batch_id,participant_id,defect_type,status,reported_at FROM defects'+(f' WHERE batch_id={batch}' if batch else '')+' ORDER BY id DESC LIMIT 50',message='Recorded defect reports, not laboratory confirmation.')
    if any(w in q for w in ['origin','lineage','ingredient','raw material']) and batch:
        return Intent(kind='query',sql=f'''SELECT b.id AS batch_id,b.code,p.name AS product_name,a.id AS participant_id,a.name AS origin
          FROM batches b JOIN products p ON p.id=b.product_id JOIN participants a ON a.id=b.created_by_participant_id
          WHERE b.id={batch} OR b.id IN(SELECT input_batch_id FROM lineage WHERE output_batch_id={batch})''',message='Selected batch and recorded material ancestors.')
    if 'inventory' in q or 'stock' in q:
        where=[];params={}
        found=product_for(q,products,Context())
        if len(found)>1:return Intent(kind='clarify',message='More than one catalog product matches. Please name one exact product for the stock query.')
        named=re.search(r'\b(?:stock|inventory)\s+(?:of|for)\s+(.+)',q)
        if named and not found and not batch and not person and named[1] not in {'all products','all batches','everything'}:return Intent(kind='clarify',message='Please name an exact catalog product or a batch/participant code for the stock query.')
        product=found[0]['id'] if found else ctx.product_id
        if batch:where.append(f'i.batch_id={batch}')
        if person:where.append(f'i.participant_id={person}')
        if product:where.append(f'b.product_id={product}')
        location=re.search(r'\bin\s+(.+)$',q)
        if location:
            city=next((p['city'] for p in people if normal(p['city'])==location[1]),None)
            if city is None:return Intent(kind='clarify',message='Please name an exact catalog city for the stock query.')
            where.append('lower(a.city)=lower(:city)');params['city']=city
        return Intent(kind='query',sql='SELECT i.batch_id,i.participant_id,p.name AS product_name,i.unit,i.quantity,i.eligible_quantity FROM inventory i JOIN batches b ON b.id=i.batch_id JOIN products p ON p.id=b.product_id JOIN participants a ON a.id=i.participant_id'+(' WHERE '+' AND '.join(where) if where else '')+' ORDER BY i.batch_id DESC LIMIT 100',parameters=params,message='Ledger and eligible balances; expired stock is excluded from availability.')
    found=product_for(q,products,ctx)
    if 'transaction' in q and batch:return Intent(kind='query',sql=f"SELECT record_id,batch_id,participant_id,quantity,unit,unit_price,total_amount,observed_at FROM market WHERE basis='TRADE' AND batch_id={batch} ORDER BY observed_at DESC LIMIT 100",message='Recorded transfers for this batch.')
    if any(w in q for w in ['sold','sales','transfer','traded','price','cost','transaction']):
        if len(found)!=1:return Intent(kind='clarify',message='Please name one exact catalog product, such as Fresh Tomatoes or Tomato Ketchup, or open the assistant from that product.')
        product=found[0];window=re.search(r'last\s+(\d+|one|two|three|six|twelve)\s+(day|month|year)',q)
        number={'one':1,'two':2,'three':3,'six':6,'twelve':12}.get(window[1],int(window[1]) if window and window[1].isdigit() else 3) if window else 3
        unit=window[2] if window else 'month'
        if number>120 or number<1:return Intent(kind='clarify',message='Choose a shorter positive date window.')
        period=f" AND observed_at>=CURRENT_TIMESTAMP-INTERVAL '{number} {unit}'"
        stage=" AND stage='FARM'" if 'farm' in q else " AND stage='FACILITY'" if 'factor' in q or 'warehouse' in q else ''
        if 'price' in q or 'cost' in q:
            return Intent(kind='query',sql=f'''SELECT basis,stage,unit,count(*) AS observations,
               CASE WHEN basis='TRADE' THEN sum(total_amount)/nullif(sum(quantity),0) ELSE avg(unit_price) END AS average_price
               FROM market WHERE product_id={product['id']}{period}{stage} GROUP BY basis,stage,unit''',message='Quantity-weighted trade prices and separate retail listing averages for '+product['name']+'.')
        return Intent(kind='query',sql=f'''SELECT stage,unit,count(*) AS transfers,sum(quantity) AS transferred_quantity,sum(total_amount) AS total_inr
            FROM market WHERE basis='TRADE' AND product_id={product['id']}{period}{stage} GROUP BY stage,unit''',message='Recorded transfers of '+product['name']+f' in the trailing {number} {unit}(s). End-consumer sales are not recorded; stages remain separate to avoid treating repeated movements as unique sales.')
    if 'transaction' in q and batch:return Intent(kind='query',sql=f"SELECT record_id,batch_id,participant_id,quantity,unit,unit_price,total_amount,observed_at FROM market WHERE basis='TRADE' AND batch_id={batch} ORDER BY observed_at DESC LIMIT 100",message='Recorded transfers for this batch.')
    return Intent(kind='unsupported',message='Built-in mode supports counts, product transfers/prices, stock, batch origins, defects and model observations. A configured model provider supports broader read questions; transfer drafts use the guided fields.')

async def interpret(body):
    # Obvious destructive requests never reach a remote provider.
    if re.search(r'\b(delete|drop|truncate|alter|grant|password|secret|update|register|manufacture|insert|resolve)\b',normal(body.message)):return offline(body),'built-in'
    if body.mode=='built-in' or not settings.llm_base_url or not settings.llm_model:return offline(body),'built-in'
    supported=offline(body)
    # Exact supported business operations and comparisons have deterministic semantics.
    # The model extends read coverage; it does not replace these safeguards.
    if supported.kind in ('query','transfer','clarify'):return supported,'built-in'
    prompt='''Translate the user request to a JSON object, not a JSON schema. Output ONLY these supported shapes:
Read: {"kind":"query","sql":"SELECT ..."}
Transfer: return kind="transfer" with source, destination, product copied from the user's words, quantity and unit. Include unit_price only if explicitly given. Missing references may be omitted. Never invent IDs or business details.
Unclear: {"kind":"clarify","message":"A short clarification question"}
Unsupported: {"kind":"unsupported","message":"A short explanation"}
Only PostgreSQL SELECT over these approved nlp views is allowed. No system catalogs, contacts, secrets, write SQL or external functions. Use CURRENT_TIMESTAMP for dates. Participant kind is FARM, FACILITY or RETAILER; facility_type is FACTORY, WAREHOUSE or BOTH. Product kinds RAW or FINISHED. Market basis TRADE or RETAIL_OFFER; stage FARM, FACILITY or RETAILER. Sales are recorded transfers, not end-consumer sales. Keep stages/products/units separate and exclude offers from trade volume. Use ILIKE with wildcards for partial names. Views with columns: '''+json.dumps(VIEWS)
    try:
        async with httpx.AsyncClient(timeout=120,follow_redirects=False,trust_env=False) as client:
            response=await client.post(settings.llm_base_url.rstrip('/')+'/chat/completions',headers={'Authorization':'Bearer '+settings.llm_api_key} if settings.llm_api_key else {},json={'model':settings.llm_model,'temperature':0,'max_tokens':900,'response_format':{'type':'json_object'},'messages':[{'role':'system','content':prompt},{'role':'user','content':json.dumps({'question':body.message,'context':body.context.model_dump()})}]})
            response.raise_for_status();content=response.json()['choices'][0]['message']['content']
            return Intent.model_validate_json(content),'configured provider'
    except Exception:raise HTTPException(503,'The configured provider is unavailable or returned an unsupported response. Select Built-in examples to use the limited local interpreter.') from None

def transfer_fields(intent,ctx):
    people,products=catalog()
    def choose(ref,items):
        values=matches(ref,items);return values[0]['id'] if len(values)==1 else None
    found=matches(intent.product or '',products,True)
    source=choose(intent.source,people)
    if not source and ctx.participant_id and (not intent.source or 'this' in intent.source):
        person=next((p for p in people if p['id']==ctx.participant_id),None)
        if person and person['kind']!='RETAILER':source=person['id']
    product=found[0] if len(found)==1 else next((p for p in products if p['id']==ctx.product_id),None)
    unit={'kilogram':'kg','kilograms':'kg','bottles':'bottle','packets':'packet','items':'item','litres':'litre'}.get(normal(intent.unit or ''),normal(intent.unit or ''))
    # A price supplied for a weight request is not silently a price per bottle.
    price=str(intent.unit_price) if intent.unit_price and product and unit==product['canonical_unit'] else ''
    return dict(source_id=source,destination_id=choose(intent.destination,people),product_id=product['id'] if product else None,
      batch_id=int(re.sub(r'\D','',intent.batch)) if intent.batch and re.fullmatch(r'[Bb]?\d+',intent.batch) else ctx.batch_id,
      quantity=str(intent.quantity) if intent.quantity else '',unit=unit,unit_price=price)

@router.get('/capabilities')
def capabilities():return dict(mode='configured provider' if settings.llm_base_url and settings.llm_model else 'built-in',voice='Browser speech recognition; support, network and microphone permission depend on the browser.',supported_actions=['confirmed transfer'])

@router.post('/ask',response_model=dict[str,Any])
async def ask(body:Question):
    # Context identifiers are verified before use or disclosure to a provider.
    for key,view in [('batch_id','batches'),('participant_id','participants'),('product_id','products')]:
        value=getattr(body.context,key)
        if value and not read(f'SELECT id FROM {view} WHERE id=:id',{'id':value})['rows']:raise HTTPException(404,'Context record not found')
    if 'impact' in normal(body.message) and 'defect' in normal(body.message):
        if not body.context.batch_id or not body.context.participant_id:return dict(kind='clarify',message='Open from a batch/participant or provide both batch and participant context for a scoped impact calculation.')
        from app.traceability import simulate,Scope
        from app.queries import database
        dep=database();c=next(dep)
        try:result=simulate(Scope(batch_id=body.context.batch_id,participant_id=body.context.participant_id),c)
        finally:dep.close()
        return dict(kind='impact',message='Read-only hypothetical impact across all recorded downstream material paths.',impact=result['impact'],mode='trusted traversal')
    intent,mode=await interpret(body)
    if intent.kind=='query':
        if not intent.sql:raise HTTPException(422,'The provider did not supply a read query')
        result=read(intent.sql,intent.parameters)
        # Provider prose is not evidence; only the database result is presented as an answer.
        links=[]
        for column,view,prefix in [('batch_id','batches','/batches/'),('input_batch_id','batches','/batches/'),('output_batch_id','batches','/batches/'),('participant_id','participants','/participants/'),('product_id','products','/market?product_id=')]:
            ids={int(r[column]) for r in result['rows'] if column in r and str(r[column]).isdigit() and 0<int(r[column])<2**63}
            if ids:
                verified={int(r['id']) for r in read(f'SELECT id FROM {view} WHERE id IN('+','.join(map(str,sorted(ids)))+')')['rows']}
                links.extend(dict(row=i,column=column,value=str(r[column]),href=prefix+str(r[column])) for i,r in enumerate(result['rows']) if column in r and str(r[column]).isdigit() and int(r[column]) in verified)
        return dict(kind='query',mode=mode,message=intent.message if mode=='built-in' else 'The table below is the validated database result.',links=links,**result)
    if intent.kind=='transfer':return dict(kind='transfer',mode=mode,message='Review the guided transfer fields. Nothing has been saved.',fields=transfer_fields(intent,body.context))
    return dict(kind=intent.kind,mode=mode,message=intent.message)

class Draft(schemas.Record):
    source_id:schemas.ID
    destination_id:schemas.ID
    batch_id:schemas.ID
    quantity:schemas.Amount
    unit:str=Field(min_length=1,max_length=30)
    unit_price:schemas.Amount

def sign(payload):
    encoded=base64.urlsafe_b64encode(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).decode()
    return encoded+'.'+hmac.new(KEY,encoded.encode(),hashlib.sha256).hexdigest()

def unsign(token):
    try:
        encoded,signature=token.split('.')
        if not hmac.compare_digest(signature,hmac.new(KEY,encoded.encode(),hashlib.sha256).hexdigest()):raise ValueError()
        payload=json.loads(base64.urlsafe_b64decode(encoded))
        if payload['expires']<time.time():raise ValueError()
        return payload
    except Exception:raise HTTPException(422,'This confirmation expired or is invalid. Prepare a fresh preview after checking the batch history. This attempt made no new write.') from None

@router.post('/transfer/preview',response_model=dict[str,Any])
def preview(body:Draft):
    from app.main import engine
    with engine.connect() as c,c.begin():
        c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        people={r['id']:dict(r) for r in c.execute(text('SELECT id,name,kind FROM participants WHERE id IN (:s,:d)'),{'s':body.source_id,'d':body.destination_id}).mappings()}
        source=people.get(body.source_id);dest=people.get(body.destination_id)
        if not source or not dest or source['id']==dest['id'] or (source['kind'],dest['kind']) not in {('FARM','FACILITY'),('FARM','RETAILER'),('FACILITY','RETAILER')}:raise HTTPException(422,'Choose a valid farm/facility to facility/retailer route')
        batch=c.execute(text('SELECT b.*,p.name,p.canonical_unit,p.net_weight_kg_per_unit FROM batches b JOIN products p ON p.id=b.product_id WHERE b.id=:b'),{'b':body.batch_id}).mappings().one_or_none()
        if not batch:raise HTTPException(404,'Batch not found')
        unit=normal(body.unit);unit={'kilogram':'kg','kilograms':'kg','bottles':'bottle','packets':'packet','items':'item','litres':'litre'}.get(unit,unit)
        quantity=body.quantity;conversion=None
        if unit!=batch['canonical_unit']:
            if unit!='kg' or not batch['net_weight_kg_per_unit']:raise HTTPException(422,'The requested unit has no declared compatible conversion. Use the canonical unit.')
            quantity=c.execute(text('SELECT CAST(:q AS numeric)/CAST(:w AS numeric)'),{'q':quantity,'w':batch['net_weight_kg_per_unit']}).scalar_one()
            conversion=f"{body.quantity} kg = {quantity} {batch['canonical_unit']} using {batch['net_weight_kg_per_unit']} kg per unit"
        if quantity.as_tuple().exponent< -6:quantity=quantity.quantize(Decimal('.000001')) if quantity==quantity.quantize(Decimal('.000001')) else quantity
        try:validated=schemas.Transfer(batch_id=body.batch_id,source_id=body.source_id,destination_id=body.destination_id,quantity=quantity,unit_price=body.unit_price,transferred_at=datetime.now(timezone.utc))
        except Exception:raise HTTPException(422,'The converted quantity exceeds supported precision') from None
        if batch['canonical_unit'] in ('bottle','packet','item') and quantity!=quantity.to_integral_value():raise HTTPException(422,'This weight does not correspond to a whole number of canonical units')
        available=c.execute(text('SELECT eligible_quantity FROM v_inventory WHERE batch_id=:b AND participant_id=:p'),{'b':body.batch_id,'p':body.source_id}).scalar_one_or_none()
        if available is None or quantity>available:raise HTTPException(422,'Insufficient eligible stock; choose another batch or quantity')
        amount=c.execute(text('SELECT CAST(:q AS numeric)*CAST(:p AS numeric)'),{'q':quantity,'p':body.unit_price}).scalar_one()
        payload={k:str(v) if isinstance(v,Decimal) else v for k,v in validated.model_dump(exclude={'transferred_at'}).items()}
        payload.update(request_id=str(uuid4()),expires=time.time()+600)
        return dict(token=sign(payload),summary=dict(source=source['name'],destination=dest['name'],batch_code=batch['code'],product=batch['name'],quantity=quantity,unit=batch['canonical_unit'],unit_price=body.unit_price,total_amount=amount,conversion=conversion,availability=available),message='No write yet. Confirming records a completed transfer at server time and rechecks stock/chronology.')

class Confirmation(schemas.Record):token:str=Field(min_length=20,max_length=6000)

@router.post('/transfer/confirm',response_model=dict[str,Any])
def confirm(body:Confirmation):
    payload=unsign(body.token);request_id=payload.pop('request_id');payload.pop('expires')
    from app.main import engine
    with engine.begin() as c:
        # Serializes one opaque request across retrying clients without a new table.
        c.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:r,0))'),{'r':request_id})
        existing=c.execute(text('SELECT * FROM transfers WHERE assistant_request_id=CAST(:r AS uuid)'),{'r':request_id}).mappings().one_or_none()
        if existing:return dict(transfer=dict(existing),replayed=True)
        transfer=schemas.Transfer(**payload,transferred_at=datetime.now(timezone.utc))
        record=services.insert(c,'transfers',{**transfer.model_dump(),'assistant_request_id':request_id})
        return dict(transfer=record,replayed=False)
