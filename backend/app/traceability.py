"""Snapshot-based material graph and time-aware downstream impact. No risk cache."""
from collections import defaultdict, deque
from heapq import heappop, heappush
from datetime import datetime
from decimal import Decimal
from typing import Literal, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, Field
from sqlalchemy import text
from app import schemas
from app.queries import database, rows, one

router=APIRouter(prefix='/api/trace',tags=['Traceability'])

def node_id(batch,participant):return f'{batch}:{participant}'

class Scope(schemas.Record):
    batch_id:schemas.ID
    participant_id:schemas.ID
    exposure_from:AwareDatetime|None=None

class Report(Scope):
    defect_type:str=Field(min_length=1,max_length=100)
    description:str=Field(min_length=1,max_length=2000)

def scope(c,data):
    first=c.execute(text('''SELECT min(occurred_at) FROM v_inventory_movements
      WHERE batch_id=:b AND participant_id=:p AND delta>0'''),{'b':data.batch_id,'p':data.participant_id}).scalar_one()
    now=c.execute(text('SELECT statement_timestamp()')).scalar_one()
    if first is None:raise HTTPException(422,'This participant has no recorded holding of this batch')
    exposure=data.exposure_from or first
    if not first<=exposure<=now:raise HTTPException(422,'Exposure must be between first holding and now')
    return dict(batch_id=data.batch_id,participant_id=data.participant_id,exposure_from=exposure,first_holding=first)

def material(c):
    edges=rows(c,'SELECT * FROM v_material_edges ORDER BY occurred_at,edge_id')
    nodes=rows(c,'''WITH holding AS (SELECT batch_id,participant_id,min(occurred_at) AS first_holding
       FROM v_inventory_movements WHERE delta>0 GROUP BY batch_id,participant_id)
       SELECT v.*,b.code,b.product_id,b.produced_at,b.expires_at,p.name AS product_name,
       a.name AS participant_name,a.kind,a.facility_type,a.city,
       h.first_holding
       FROM v_inventory v JOIN batches b ON b.id=v.batch_id JOIN products p ON p.id=b.product_id
       JOIN participants a ON a.id=v.participant_id JOIN holding h USING(batch_id,participant_id) ORDER BY b.id,a.id''')
    result={}
    for n in nodes:
        n['id']=node_id(n['batch_id'],n['participant_id']);result[n['id']]=n
    for e in edges:
        e['id']=e.pop('edge_id');e['source']=node_id(e['source_batch_id'],e['source_participant_id']);e['target']=node_id(e['target_batch_id'],e['target_participant_id'])
        e['record_href']='/records/transfers/'+e['id'][1:] if e['edge_type']=='TRANSFER' else '/records/production_events/'+e['id'][1:].split(':')[0]
    return result,edges

def impacts(nodes,edges,reports):
    adjacency=defaultdict(list)
    for e in edges:adjacency[e['source']].append(e)
    affected=defaultdict(set);sources=defaultdict(set);paths=defaultdict(set);times={}
    for report in reports:
        rid=str(report['id']);start=node_id(report['batch_id'],report['participant_id']);at=report['exposure_from']
        reached={start:at};queue=[(at,start)];sources[start].add(rid)
        while queue:
            exposure,nid=heappop(queue)
            if exposure!=reached[nid]:continue
            for e in adjacency[nid]:
                if e['occurred_at']<exposure:continue
                paths[e['id']].add(rid);target=e['target'];arrival=e['occurred_at']
                if target not in reached or arrival<reached[target]:
                    reached[target]=arrival;heappush(queue,(arrival,target))
        for nid,arrival in reached.items():
            affected[nid].add(rid)
            times[nid]=min(times.get(nid,arrival),arrival)
    retail=defaultdict(lambda:Decimal(0))
    for e in edges:
        if e['id'] in paths and e['edge_type']=='TRANSFER' and nodes[e['target']]['kind']=='RETAILER':
            n=nodes[e['target']];retail[(n['product_id'],n['product_name'],e['unit'])]+=e['quantity']
    ids=set(affected)
    return dict(nodes=[dict(id=n,source=n in sources,report_ids=sorted(affected[n]),source_report_ids=sorted(sources[n]),exposure_from=times[n]) for n in sorted(ids)],
       edges=[dict(id=e,report_ids=sorted(r)) for e,r in sorted(paths.items())],
       summary=dict(batches=len({nodes[n]['batch_id'] for n in ids}),locations=len({nodes[n]['participant_id'] for n in ids}),
       facilities=len({nodes[n]['participant_id'] for n in ids if nodes[n]['kind']=='FACILITY'}),
       retailers=len({nodes[n]['participant_id'] for n in ids if nodes[n]['kind']=='RETAILER'}),
       retail_transfers=[dict(product_id=p,product_name=name,unit=u,quantity=q) for (p,name,u),q in sorted(retail.items())]))

def active(c,nodes,edges):
    reports=rows(c,"SELECT * FROM defect_reports WHERE status='OPEN' ORDER BY id")
    return reports,impacts(nodes,edges,reports)

@router.post('/simulate',response_model=dict[str,Any])
def simulate(body:Scope,c=Depends(database)):
    source=scope(c,body);nodes,edges=material(c)
    return dict(source=source,impact=impacts(nodes,edges,[dict(source,id='simulation')]))

@router.post('/reports',status_code=201,response_model=dict[str,Any])
def create_report(body:Report):
    from app.main import engine
    with engine.connect() as c,c.begin():
        c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
        selected=scope(c,body)
        report=dict(c.execute(text('''INSERT INTO defect_reports(batch_id,participant_id,reported_at,exposure_from,defect_type,description)
          VALUES(:batch_id,:participant_id,statement_timestamp(),:exposure_from,:defect_type,:description) RETURNING *'''),
          {**body.model_dump(), 'exposure_from':selected['exposure_from']}).mappings().one())
        nodes,edges=material(c);reports,impact=active(c,nodes,edges)
        return dict(report=report,impact=impact,open_reports=len(reports))

@router.post('/reports/{record_id}/resolve',response_model=dict[str,Any])
def resolve(record_id:int):
    from app.main import engine
    with engine.connect() as c,c.begin():
        c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
        r=c.execute(text('SELECT * FROM defect_reports WHERE id=:id FOR UPDATE'),{'id':record_id}).mappings().one_or_none()
        if r is None:raise HTTPException(404,'Report not found')
        if r['status']!='OPEN':raise HTTPException(409,'Report already resolved')
        report=dict(c.execute(text("UPDATE defect_reports SET status='RESOLVED',resolved_at=statement_timestamp() WHERE id=:id RETURNING *"),{'id':record_id}).mappings().one())
        nodes,edges=material(c);reports,impact=active(c,nodes,edges)
        return dict(report=report,impact=impact,open_reports=len(reports))

@router.get('/risk',response_model=dict[str,Any])
def risk(c=Depends(database)):
    anomalies=c.execute(text("SELECT count(*) FROM anomaly_alerts WHERE status='OPEN'")).scalar_one()
    if not c.execute(text("SELECT EXISTS(SELECT 1 FROM defect_reports WHERE status='OPEN')")).scalar_one():
        return dict(open_reports=0,open_anomalies=anomalies,impact=impacts({},[],[]))
    nodes,edges=material(c);reports,impact=active(c,nodes,edges)
    return dict(open_reports=len(reports),open_anomalies=anomalies,impact=impact)

@router.get('/reports',response_model=dict[str,Any])
def history(batch_id:int|None=None,participant_id:int|None=None,page:int=Query(1,ge=1),c=Depends(database)):
    all_reports=rows(c,'''SELECT d.*,b.code AS batch_code,p.name AS participant_name FROM defect_reports d
       JOIN batches b ON b.id=d.batch_id JOIN participants p ON p.id=d.participant_id ORDER BY d.reported_at DESC,d.id DESC''')
    if not all_reports:return dict(items=[],total=0,page=page,page_size=15)
    nodes,edges=material(c)
    selected=[]
    for r in all_reports:
        effect=impacts(nodes,edges,[r]);matching=[nodes[n['id']] for n in effect['nodes']]
        if any((batch_id is None or n['batch_id']==batch_id) and (participant_id is None or n['participant_id']==participant_id) for n in matching):
            selected.append({**r,'affected_batches':effect['summary']['batches']})
    return dict(items=selected[(page-1)*15:page*15],total=len(selected),page=page,page_size=15)

@router.get('/graph/{batch_id}',response_model=dict[str,Any])
def graph(batch_id:int,mode:Literal['upstream','complete','downstream']='downstream',
          limit:int=Query(40,ge=1,le=500),offset:int=Query(0,ge=0),c=Depends(database)):
    batch=one(c,'batches',batch_id);product=one(c,'products',batch['product_id']);nodes,edges=material(c)
    # Recursive SQL supplies material ancestry; participant traversal preserves branch identity.
    ancestors={r['input_batch_id'] for r in rows(c,'SELECT input_batch_id FROM v_batch_lineage WHERE output_batch_id=:id',{'id':batch_id})}
    starts=[nid for nid,n in nodes.items() if n['batch_id']==batch_id]
    forward=defaultdict(set);reverse=defaultdict(set)
    for e in edges:
        forward[e['source']].add(e['target']);reverse[e['target']].add(e['source'])
    def walk(adjacency):
        reached=set(starts);queue=deque(sorted(starts));result=[]
        while queue:
            nid=queue.popleft();result.append(nid)
            for target in sorted(adjacency[nid]):
                if target not in reached:reached.add(target);queue.append(target)
        return result
    # Trace toward and away from this batch separately. Never turn an upstream
    # shared ingredient into a sideways walk through sibling output batches.
    ordered=list(dict.fromkeys((walk(reverse) if mode!='downstream' else [])+(walk(forward) if mode!='upstream' else [])))
    seen=set(ordered)
    visible=set(ordered[offset:offset+limit]);reports,impact=active(c,nodes,edges)
    relevant={rid for n in impact['nodes'] if n['id'] in seen for rid in n['report_ids']}
    reports=[r for r in reports if str(r['id']) in relevant]
    impact=impacts(nodes,edges,reports)
    hidden_out=defaultdict(int);hidden_in=defaultdict(int)
    for e in edges:
        if e['source'] in seen and e['target'] in seen:
            if e['source'] in visible and e['target'] not in visible:hidden_out[e['source']]+=1
            if e['target'] in visible and e['source'] not in visible:hidden_in[e['target']]+=1
    visible_edges=[e for e in edges if e['source'] in visible and e['target'] in visible]
    alerts=rows(c,"""SELECT id,alert_type,transfer_id,production_event_id FROM anomaly_alerts WHERE status='OPEN'
       AND (transfer_id=ANY(:transfers) OR production_event_id=ANY(:events))""",
       {'transfers':[int(e['id'][1:]) for e in visible_edges if e['edge_type']=='TRANSFER'],
        'events':list({int(e['id'][1:].split(':')[0]) for e in visible_edges if e['edge_type']=='MANUFACTURE'})})
    return dict(nodes=[dict(nodes[n],hidden_outgoing=hidden_out[n],hidden_incoming=hidden_in[n]) for n in ordered if n in visible],edges=visible_edges,alerts=alerts,
       total_nodes=len(ordered),offset=offset,limit=limit,truncated=len(visible)<len(ordered),ancestor_batches=sorted(ancestors),
       impact=impact,open_reports=len(reports),mode=mode,batch=dict(batch,product_name=product['name']))
