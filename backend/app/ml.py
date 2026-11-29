"""Offline, reproducible chronological anomaly training/scoring. No startup training."""
import argparse
from collections import defaultdict,deque,Counter
from datetime import datetime,timedelta,timezone,time
from decimal import Decimal
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import math
import numpy as np
import joblib
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import precision_recall_curve,auc,average_precision_score
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from app.config import settings,ROOT
from app.queries import rows

SEED=20261128
MIN_HISTORY=8
LOOKBACK=timedelta(days=90)
FEATURES={'PRICE':['log_price_ratio','robust_deviation','log_previous_ratio'],
          'YIELD':['log_yield_ratio','robust_deviation','recipe_relative_log_yield']}
MODEL_ROOT=ROOT/'artifacts'/'m5'

def serial(value):
    if isinstance(value,(datetime,Decimal,Path)):return str(value)
    if isinstance(value,np.generic):return value.item()
    raise TypeError(type(value).__name__)

def unit_mass(p):return Decimal(1) if p['canonical_unit']=='kg' else p['net_weight_kg_per_unit']

def source_data(c):
    prices=rows(c,'''SELECT o.*,p.name AS product_name FROM v_market_observations o
       JOIN products p ON p.id=o.product_id ORDER BY o.observed_at,o.basis,o.record_id''')
    for r in prices:
        r['source']='transfers' if r['basis']=='TRADE' else 'price_observations';r['id']=r['record_id'];r['value']=r['unit_price']
        r['group']=(r['product_id'],r['basis'],r['stage'],r['unit'],r['city'])
    products={r['id']:r for r in rows(c,'SELECT * FROM products')}
    ingredients=defaultdict(list)
    for i in rows(c,'SELECT * FROM recipe_ingredients'):ingredients[i['recipe_id']].append(i)
    inputs=defaultdict(list)
    for i in rows(c,'SELECT i.*,b.product_id FROM production_inputs i JOIN batches b ON b.id=i.input_batch_id'):inputs[i['event_id']].append(i)
    yields=rows(c,'''SELECT e.id,e.produced_at AS observed_at,e.output_batch_id AS batch_id,e.recipe_id,
       e.facility_id AS participant_id,b.product_id,b.initial_quantity,r.code AS recipe_code,r.reference_output_quantity,
       a.city FROM production_events e JOIN batches b ON b.id=e.output_batch_id JOIN recipes r ON r.id=e.recipe_id
       JOIN participants a ON a.id=e.facility_id ORDER BY e.produced_at,e.id''')
    for r in yields:
        p=products[r['product_id']];r.update(source='production_events',product_name=p['name'],unit=p['canonical_unit'],basis='YIELD',stage='FACILITY')
        r['group']=(r['product_id'],r['recipe_id'],r['unit']);r['value']=None
        actual=inputs[r['id']];reference=ingredients[r['recipe_id']]
        if not actual or not reference or unit_mass(p) is None or any(unit_mass(products[i['product_id']]) is None for i in actual+reference):
            r['abstain']='Missing compatible mass conversion';continue
        mass=sum((i['quantity_used']*unit_mass(products[i['product_id']]) for i in actual),Decimal(0))
        ref_mass=sum((i['reference_quantity']*unit_mass(products[i['product_id']]) for i in reference),Decimal(0))
        output_mass=r['initial_quantity']*unit_mass(p);ref_output=r['reference_output_quantity']*unit_mass(p)
        if min(mass,ref_mass,output_mass,ref_output)<=0:r['abstain']='Nonpositive converted mass';continue
        r.update(input_mass_kg=mass,output_mass_kg=output_mass,mass_yield=output_mass/mass,reference_yield=ref_output/ref_mass)
        r['value']=r['mass_yield']/r['reference_yield']
    return {'PRICE':prices,'YIELD':yields}

def features(records,kind):
    history=defaultdict(lambda:deque(maxlen=100));result=[]
    # Evaluate all simultaneous observations before adding any of them to history.
    for at,tied in groupby(sorted(records,key=lambda r:(r['observed_at'],r['source'],r['id'])),lambda r:r['observed_at']):
        tied=list(tied)
        for original in tied:
            r=dict(original);past=history[r['group']]
            while past and past[0][0]<at-LOOKBACK:past.popleft()
            if r['value'] is None:result.append(r);continue
            if len(past)<MIN_HISTORY:r['abstain']='Insufficient comparable past observations';result.append(r);continue
            values=np.array([float(v) for _,v in past]);median=float(np.median(values));mad=float(np.median(np.abs(values-median)))
            value=float(r['value']);scale=max(1.4826*mad,.05*median,1e-9)
            ratio=math.log(value/median);z=(value-median)/scale
            r.update(feature_values=[ratio,z,math.log(value/float(past[-1][1])) if kind=='PRICE' else math.log(value)],
              baseline_median=median,history_count=len(past),history_until=past[-1][0])
            result.append(r)
        for r in tied:
            if r['value'] is not None:history[r['group']].append((at,r['value']))
    return result

def boundaries(records):
    dates=sorted({r['observed_at'].astimezone(timezone.utc).date() for r in records})
    if len(dates)<10:raise ValueError('At least ten chronological dates are needed for a holdout')
    return (datetime.combine(dates[int(len(dates)*.6)],time.min,timezone.utc),
            datetime.combine(dates[int(len(dates)*.8)],time.min,timezone.utc))

def partition(r,cuts):return 'train' if r['observed_at']<cuts[0] else 'validation' if r['observed_at']<cuts[1] else 'test'

def metrics(labels,scores,threshold):
    y=np.asarray(labels,dtype=int);pred=np.asarray(scores)>=threshold
    tp=int(np.sum((y==1)&pred));fp=int(np.sum((y==0)&pred));fn=int(np.sum((y==1)&~pred));positive=int(y.sum())
    precision=tp/(tp+fp) if tp+fp else None;recall=tp/positive if positive else None
    f1=2*tp/(2*tp+fp+fn) if positive else None
    pr_auc=None;ap=None
    if positive and positive<len(y):
        p,r,_=precision_recall_curve(y,scores);pr_auc=float(auc(r,p));ap=float(average_precision_score(y,scores))
    return dict(samples=len(y),positives=positive,predicted=int(pred.sum()),true_positives=tp,false_positives=fp,false_negatives=fn,
                precision=precision,recall=recall,f1=f1,pr_auc=pr_auc,average_precision=ap)

def fit(records,kind,labels):
    cuts=boundaries(records);prepared=features(records,kind)
    eligible=[r for r in prepared if 'feature_values' in r]
    train=[r for r in eligible if partition(r,cuts)=='train'];val=[r for r in eligible if partition(r,cuts)=='validation']
    if len(train)<40 or len(val)<10:raise ValueError(f'{kind}: too few eligible training/validation observations')
    x=lambda rs:np.asarray([r['feature_values'] for r in rs],dtype=float)
    model=Pipeline([('scale',StandardScaler()),('forest',IsolationForest(n_estimators=200,max_samples=min(256,len(train)),random_state=SEED,n_jobs=1,contamination='auto'))])
    model.fit(x(train));scores=-model.score_samples(x(eligible))
    for r,s in zip(eligible,scores):r['score']=float(s)
    val_scores=[r['score'] for r in val];val_labels=[int((r['source'],r['id']) in labels) for r in val]
    candidates=sorted(set(float(np.quantile(val_scores,q)) for q in [.90,.95,.97,.98,.99,.995,.999]))
    if any(val_labels):threshold=max(candidates,key=lambda t:(metrics(val_labels,val_scores,t)['f1'] or 0,t))
    else:threshold=float(np.quantile(val_scores,.99))
    evaluation={};manifest=[]
    for split in ['train','validation','test']:
        all_rows=[r for r in prepared if partition(r,cuts)==split];rs=[r for r in all_rows if 'score' in r]
        evaluated=metrics([int((r['source'],r['id']) in labels) for r in rs],[r['score'] for r in rs],threshold)
        total_positive=sum((r['source'],r['id']) in labels for r in all_rows)
        evaluated.update(total_observations=len(all_rows),all_injected_positives=total_positive,abstentions=len(all_rows)-len(rs),
            recall_including_abstentions=evaluated['true_positives']/total_positive if total_positive else None,
            abstention_reasons=dict(Counter(r.get('abstain') for r in all_rows if 'score' not in r)),
            from_timestamp=min(r['observed_at'] for r in all_rows).isoformat() if all_rows else None,
            to_timestamp=max(r['observed_at'] for r in all_rows).isoformat() if all_rows else None)
        evaluation[split]=evaluated
        manifest.extend(dict(source=r['source'],id=r['id'],observed_at=r['observed_at'].isoformat(),split=split,
          eligible='score' in r,label=int((r['source'],r['id']) in labels),history_until=r.get('history_until')) for r in all_rows)
    return model,prepared,dict(kind=kind,features=FEATURES[kind],threshold=threshold,seed=SEED,minimum_history=MIN_HISTORY,
      history_limit=100,lookback_days=90,train_before=cuts[0].isoformat(),test_from=cuts[1].isoformat(),evaluation=evaluation),manifest

def evidence(r,threshold):
    result={k:r[k] for k in ['product_id','product_name','basis','stage','city','unit','history_count','history_until','baseline_median']}
    result.update(observed=str(r['value']),threshold=threshold,score_meaning='Higher scores indicate unusualness, not fraud probability',
                  comparison='Past observations of the same product, basis, seller stage, unit and city' if r['source']!='production_events' else 'Past normalized yields of the same output product and recipe version')
    if r['source']=='production_events':result.update({k:str(r[k]) for k in ['input_mass_kg','output_mass_kg','mass_yield','reference_yield','recipe_code']})
    return json.loads(json.dumps(result,default=serial))

def persist_candidates(engine,scored):
    inserted=0
    with engine.begin() as c:
        for item in scored:
            r=item['row'];column={'transfers':'transfer_id','price_observations':'price_observation_id','production_events':'production_event_id'}[r['source']]
            added=c.execute(text(f'''INSERT INTO anomaly_alerts(alert_type,batch_id,{column},model_version,score,explanation,detected_at)
              VALUES(:kind,:batch,:source,:version,:score,CAST(:evidence AS jsonb),statement_timestamp()) ON CONFLICT DO NOTHING RETURNING id'''),
              dict(kind=item['kind'],batch=r['batch_id'],source=r['id'],version=item['version'],score=str(r['score']),evidence=json.dumps(evidence(r,item['threshold'])))).scalar_one_or_none()
            inserted+=added is not None
    return inserted

def score_current(out,persist=False):
    dbname=make_url(settings.database_url).database
    if dbname!='tracefood_commercial':raise ValueError('Scoring CLI requires the dedicated commercial database')
    current=json.loads((out/'CURRENT.json').read_text());folder=out/current['run']
    report=json.loads((folder/'evaluation.json').read_text())
    if report['database']!=dbname or report['config']['features']!=FEATURES:raise ValueError('Model/data contract mismatch; use the matching frozen artifacts')
    engine=create_engine(settings.database_url,hide_parameters=True)
    with engine.connect() as c,c.begin():
        c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'));source=source_data(c)
    candidates=[];result=dict(run=current['run'],scored_at=datetime.now(timezone.utc).isoformat(),models={},persisted=persist)
    for kind,rs in source.items():
        info=report['models'][kind];model=joblib.load(folder/(kind.lower()+'.joblib'))
        prepared=[r for r in features(rs,kind) if r['observed_at']>=datetime.fromisoformat(info['test_from'])]
        eligible=[r for r in prepared if 'feature_values' in r]
        scores=-model.score_samples(np.asarray([r['feature_values'] for r in eligible])) if eligible else []
        flagged=[]
        for r,s in zip(eligible,scores):
            if s>=info['threshold']:
                r['score']=float(s);flagged.append(dict(kind=kind,version=info['model_version'],threshold=info['threshold'],row=r))
        candidates.extend(flagged)
        result['models'][kind]=dict(observations=len(prepared),scored=len(eligible),abstained=len(prepared)-len(eligible),flagged=len(flagged))
    result['new_alerts']=persist_candidates(engine,candidates) if persist else 0
    (folder/'latest-scoring.json').write_text(json.dumps(result,indent=2),encoding='utf-8');engine.dispose()
    print(json.dumps(result,indent=2));return result

def train(metadata_path,out,persist=False):
    dbname=make_url(settings.database_url).database
    if dbname!='tracefood_commercial' or metadata_path.parent.name!=dbname:raise ValueError('Training CLI requires the matching commercial DB and its preserved metadata directory')
    metadata=json.loads(metadata_path.read_text(encoding='utf-8'))
    engine=create_engine(settings.database_url,hide_parameters=True)
    with engine.connect() as c,c.begin():
        c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        source=source_data(c)
    known={(r['source'],r['id']) for rs in source.values() for r in rs}
    labels={(r['source'],r['id']) for r in metadata['labels']}
    if not labels<=known:raise ValueError('Evaluation metadata has unmatched source IDs')
    fingerprint=sha256(json.dumps(source,default=serial,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    config=dict(seed=SEED,features=FEATURES,min_history=MIN_HISTORY,window_days=90,trees=200,sklearn=__import__('sklearn').__version__)
    signature=sha256(json.dumps(dict(dataset=fingerprint,config=config),sort_keys=True).encode()).hexdigest()[:16]
    folder=out/signature;folder.mkdir(parents=True,exist_ok=True)
    report=dict(database=dbname,dataset_fingerprint=fingerprint,run=signature,config=config,models={},synthetic_only=True,
       limitations=['Evaluation truth is injected synthetic anomalies, not independently verified business fraud.',
       'Coverage-completion observations may differ from the generator population.',
       'Sparse comparable history and unknown mass conversions produce abstentions.',
       'Threshold selection uses validation only; holdout is never fitted or threshold-tuned.'])
    scored=[]
    for kind,rs in source.items():
        model,prepared,info,manifest=fit(rs,kind,labels)
        version=f'tf-{kind.lower()}-v1-{signature}';info['model_version']=version
        joblib.dump(model,folder/(kind.lower()+'.joblib'))
        (folder/(kind.lower()+'-manifest.json')).write_text(json.dumps(manifest,default=serial),encoding='utf-8')
        report['models'][kind]=info
        candidates=[r for r in prepared if 'score' in r and r['observed_at']>=datetime.fromisoformat(info['test_from']) and r['score']>=info['threshold']]
        info['holdout_alert_candidates']=len(candidates)
        scored.extend(dict(kind=kind,version=version,threshold=info['threshold'],row=r) for r in candidates)
    (folder/'evaluation.json').write_text(json.dumps(report,default=serial,indent=2),encoding='utf-8')
    (folder/'candidates.json').write_text(json.dumps(scored,default=serial),encoding='utf-8')
    if persist:persist_candidates(engine,scored)
    out.mkdir(parents=True,exist_ok=True)
    (out/'CURRENT.json').write_text(json.dumps(dict(run=signature)),encoding='utf-8')
    engine.dispose()
    print(json.dumps(report,default=serial,indent=2))
    print('Artifacts:',folder,'; persistent scoring:',persist)
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--metadata',type=Path);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--persist-alerts',action='store_true');parser.add_argument('--score',action='store_true');args=parser.parse_args()
    if args.score:score_current(args.output,args.persist_alerts)
    elif args.metadata:train(args.metadata,args.output,args.persist_alerts)
    else:parser.error('--metadata is required for training; --score uses the frozen current artifacts')
