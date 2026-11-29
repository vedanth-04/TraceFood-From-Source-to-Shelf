"""M2 chronological synthetic operations, PostgreSQL audit and lossless Excel export."""
from uuid import UUID
import argparse, json, math, hashlib, zipfile, re
from pathlib import Path
from datetime import datetime, timedelta, timezone, date
from decimal import Decimal
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
from faker import Faker
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from openpyxl import Workbook,load_workbook
from openpyxl.styles import Font,PatternFill
from app.config import settings,ROOT
from app import services as s

TABLES=['participants','products','batches','transfers','production_events','production_inputs','recipes','recipe_ingredients','price_observations','defect_reports','anomaly_alerts']
OUT=ROOT/'artifacts'/'m2'
IST=ZoneInfo('Asia/Kolkata')
TARGET='tracefood_commercial'
DATABASES=['tracefood_demo','tracefood_seed_a','tracefood_seed_b',TARGET,'tracefood_refined','tracefood_refined_a','tracefood_refined_b','tracefood_commercial_a','tracefood_commercial_b']
PLACES=[('Kolar','563101'),('Mysuru','570001'),('Mandya','571401'),('Hassan','573201'),('Tumakuru','572101'),('Chikkaballapur','562101'),('Belagavi','590001'),('Bagalkot','587101'),('Davanagere','577002'),('Shivamogga','577201'),('Bengaluru','560001'),('Chitradurga','577501')]
# Crop key, commercial name, INR/kg assumption, source region, raw shelf life days.
CROPS=[('Tomato','Fresh Tomatoes',30,0,7),('Onion','Red Onions',26,7,60),('Potato','Table Potatoes',25,3,30),('Carrot','Fresh Carrots',36,5,10),('Chilli','Green Chillies',65,7,7),('Garlic','Garlic Bulbs',110,6,90),('Ginger','Fresh Ginger',85,3,21),('Wheat','Whole Wheat',30,6,180),('Rice','Paddy Rice',28,2,180),('Peanut','Shelled Groundnuts',95,11,120),('Mango','Totapuri Mangoes',60,0,7),('Pineapple','Fresh Pineapples',45,9,10),('Banana','Yelakki Bananas',55,1,7),('Orange','Mandarin Oranges',60,3,21),('Grape','Table Grapes',85,7,7),('Sugarcane','Sugarcane',5,2,3),('Maize','Dry Maize Grain',24,8,180),('Ragi','Finger Millet',38,4,180),('Turmeric','Dried Turmeric Fingers',105,1,180),('Coriander','Coriander Seeds',85,7,180),('Coconut','Mature Coconuts',35,4,30),('Lemon','Fresh Lemons',65,7,21),('Guava','Fresh Guavas',45,0,7),('Papaya','Ripe Papayas',28,0,7),('Beetroot','Fresh Beetroot',32,5,14),('DriedChilli','Dried Red Chillies',170,7,180),('Tamarind','Tamarind Pods',90,4,180)]
RAW=[r[0] for r in CROPS];BASE=[r[2] for r in CROPS]
RECIPES=[('Tomato Ketchup','bottle',.4,{'Tomato':8,'Ginger':.08,'DriedChilli':.02}),('Tomato Puree','packet',.5,{'Tomato':8}),('Onion Powder','packet',.1,{'Onion':10}),('Baked Potato Chips','packet',.1,{'Potato':4}),('Whole Wheat Flour','packet',1,{'Wheat':10.5}),('Rice Flour','packet',1,{'Rice':16}),('Peanut Butter','bottle',.3,{'Peanut':3.5}),('Red Chilli Powder','packet',.1,{'DriedChilli':1.2}),('Garlic Paste','bottle',.2,{'Garlic':2.5}),('Mango Juice','bottle',.25,{'Mango':5}),('Pineapple Juice','bottle',.25,{'Pineapple':5}),('Baked Banana Chips','packet',.1,{'Banana':4}),('Orange Juice','bottle',.25,{'Orange':6}),('Grape Juice','bottle',.25,{'Grape':4}),('Carrot Juice','bottle',.25,{'Carrot':5}),('Ginger Paste','bottle',.2,{'Ginger':2.5}),('Ragi Flour','packet',1,{'Ragi':10.5}),('Turmeric Powder','packet',.1,{'Turmeric':1.2}),('Coriander Powder','packet',.1,{'Coriander':1.15}),('Guava Puree','packet',.25,{'Guava':4})]
FACTORY_GROUP=[0,0,1,2,3,4,5,6,7,8,9,2,8,9,10,7,3,6,6,11]
FINISHED_DAYS=[180,90,180,45,90,90,120,180,7,120,120,45,120,120,30,7,90,180,180,90]
FARM_NAMES='Arunodaya Horticulture|Shree Dhanya Cultivators|Bhoomi Roots Farm|Sahaja Vegetable Gardens|Vasundhara Harvests|Annada Agro Farms|Basava Root Crops|Suvarna Grain Fields|Kaveri Paddy Growers|Dhara Groundnut Farm|Mavinakere Orchards|Sahyadri Fruit Gardens|Kadali Horticulture|Hoysala Citrus Grove|Krishna Vineyards|Mandara Cane Fields|Akshaya Grain Farm|Siri Millet Growers|Haridra Cultivators|Sugandha Seed Farm|Kalpavalli Coconut Grove|Nimbu Valley Orchards|Amrutha Fruit Farm|Pallava Horticulture|Prakruthi Root Gardens|Tejas Spice Fields|Chiguru Orchard Estate|Sri Anugraha Growers|Nisarga Agri Fields|Hasiru Root Farms|Dhanyasri Vegetable Farm|Sowbhagya Cultivators|Chaitra Bulb Growers|Vruksha Root Farm|Vardhana Grain Estate|Neeraja Paddy Fields|Bhuvana Groundnut Growers|Punnaga Orchards|Vana Siri Fruit Farm|Sampige Banana Gardens|Hemavathi Citrus Farms|Vrinda Vineyard Estate|Ikshu Cane Growers|Amara Grain Fields|Navadhanya Millet Farm|Kumkuma Spice Growers|Parimala Seed Fields|Kalpashree Coconut Farm|Hombale Citrus Grove|Srujana Fruit Gardens'.split('|')
FACTORY_NAMES='Aranya Tomato Foods|Dhanyaka Dehydrated Foods|Bhoomi Crisp Foods|Navadhara Grain Mills|Kaveri Rice Foods|Anugraha Nut Foods|Sugandha Spice Works|Hasiru Paste Kitchen|Amrutha Orchard Foods|Sahyadri Fruit Press|Prakruthi Vegetable Foods|Pallava Fruit Processing'.split('|')
WAREHOUSE_NAMES='Kolar Produce Reserve|Kaveri Crop Storage|Hassan Harvest Depot|Tumakuru Grain Reserve|Krishna Valley Cold Store|Malnad Fresh Depot|Deccan Spice Storage|Bengaluru Produce Hub'.split('|')
RETAIL_NAMES='Aangan Fresh Market|Sampoorna Grocers|Prakruthi Food Store|Udaya Daily Mart|Mane Thota Foods|Annapoorna Family Stores|Siri Provision House|Hasiru Basket|Namma Neighbourhood Grocers|Fresh Courtyard Market|Vasudha Supermarket|Madhura Daily Needs|Bhoomi Fresh Corner|Lakshya Grocery House|Green Canopy Stores|Tulasi Family Mart|Morning Harvest Grocers|Rasa Food Market|Akshaya Provision House|Nisarga Food Basket|Sahaja Family Stores|Vrinda Grocery Corner|Sampige Fresh Mart|City Orchard Grocers|Sukruthi Food Store|Mango Leaf Market|Janani Provisions|Dhanya Daily Basket|Arogya Fresh Foods|Vasanta Community Market|Santosha Grocery House|Ooru Food Corner|Silver Leaf Stores|Mandara Family Grocers|Chaitanya Fresh Market|Ananya Food Basket|Neighbourhood Pantry|Parijatha Supermarket|Sowmya Daily Store|Purna Provisions|Mallige Food Mart|Anugraha Grocery House|Banyan Tree Grocers|Nava Siri Market|Morning Dew Foods|Vardhini Family Stores|Sarala Provisions|Urban Harvest Mart|Srujana Grocery Corner|Mane Mane Food Store|Hombale Fresh Basket|Aadya Family Market|Cedar Leaf Grocers|Griha Provisions|Seasons Food House|Sanjeevini Daily Mart|Pallavi Food Corner|Mithra Grocery Store|Sunrise Pantry|Amara Fresh Market|Anandavana Supermarket|Krushi Food Basket|Suprabha Provisions|Ruchi Daily Market|Village Square Grocers|Sapthagiri Family Stores|Pavithra Food Corner|Kalpana Supermarket|Farm Lane Market|Roopa Grocery House|Sangama Daily Needs|Madhavi Fresh Store|Suguna Food Basket|Hearthside Provisions|Deepa Family Mart|Vaibhava Grocery Corner|Tara Fresh Market|Kuteera Food Store|Nandana Daily Grocers|Mayura Provision House'.split('|')
BAD_NAME=r'(?i)\b(synthetic|demo|test|dummy|sample|mock|placeholder)\b'


def natural_identity(group,i):
    names={'farm':FARM_NAMES,'factory':FACTORY_NAMES,'warehouse':WAREHOUSE_NAMES,'retailer':RETAIL_NAMES}
    if group=='farm':region=CROPS[i%len(CROPS)][3]
    elif group=='factory':region=[0,8,3,4,2,11,7,3,0,9,5,0][i]
    elif group=='warehouse':region=[0,2,3,4,7,9,7,10][i]
    else:region=i%len(PLACES)
    city,pin=PLACES[region];name=names[group][i];slug=''.join(ch.lower() for ch in name if ch.isalpha())
    return dict(name=name,city=city,state='Karnataka',postal_code=pin,contact=f'orders@{slug}.invalid')


def engine(database):
    if database not in DATABASES:
        raise ValueError('Only dedicated M2 databases permitted; never tracefood_test')
    return create_engine(make_url(settings.migration_database_url).set(database=database),hide_parameters=True)


def D(x):return Decimal(str(round(float(x),3)))


def generate(c,seed,start,end,runs,rate):
    if c.execute(text('SELECT count(*) FROM participants')).scalar():raise ValueError('Nonempty target refused; no data changed')
    if not 1<=runs<=24 or not 0<=rate<=.2 or start>=end or end>datetime.now(timezone.utc):raise ValueError('Invalid window, runs or anomaly rate')
    rng=np.random.default_rng(seed);actors={};labels=[];scenarios=[];products={};recipes=[];farm_crops={}
    for group,count,kind,sub in [('farm',50,'FARM',None),('factory',12,'FACILITY','FACTORY'),('warehouse',8,'FACILITY','WAREHOUSE'),('retailer',80,'RETAILER',None)]:
        actors[group]=[s.insert(c,'participants',dict(kind=kind,facility_type=sub,**natural_identity(group,i)))['id'] for i in range(count)]
    for i,farm in enumerate(actors['farm']):farm_crops[str(farm)]=RAW[i%len(RAW)]
    for key,display,base,region,life in CROPS:
        products[key]=s.insert(c,'products',dict(name=display,category='Fresh produce' if life<100 else 'Grains and dry crops',kind='RAW',canonical_unit='kg',net_weight_kg_per_unit=None))['id']
    for j,(name,unit,weight,ingredients) in enumerate(RECIPES):
        products[name]=s.insert(c,'products',dict(name=name,category='Packaged foods',kind='FINISHED',canonical_unit=unit,net_weight_kg_per_unit=D(weight)))['id']
        rid=s.insert(c,'recipes',dict(code=name.upper().replace(' ','-'),version=1,output_product_id=products[name],reference_output_quantity=10,shelf_life_hours=FINISHED_DAYS[j]*24))['id'];recipes.append(rid)
        for raw,qty in ingredients.items():s.insert(c,'recipe_ingredients',dict(recipe_id=rid,product_id=products[raw],reference_quantity=D(qty)))
    def supplier(raw):return int(rng.choice([int(p) for p,crop in farm_crops.items() if crop==raw]))
    locations={r['id']:PLACES.index((r['city'],r['postal_code'])) for r in c.execute(text('SELECT * FROM participants')).mappings()}
    coords=[(13.14,78.13),(12.30,76.64),(12.52,76.90),(13.00,76.10),(13.34,77.10),(13.44,77.73),(15.85,74.50),(16.19,75.70),(14.46,75.92),(13.93,75.57),(12.97,77.59),(14.23,76.40)]
    def near(ids,source):
        x,y=coords[locations[source]]
        return sorted(ids,key=lambda p:(coords[locations[p]][0]-x)**2+(coords[locations[p]][1]-y)**2)
    walk=np.zeros(47);days=(end-start).days
    def active(raw,month):return raw!='Mango' or month in (4,5,6,7)
    def price(product,at,stage=1,qty=1):
        if product in RAW:ix=RAW.index(product);base=BASE[ix]
        else:
            j=next(i for i,r in enumerate(RECIPES) if r[0]==product);ix=27+j;base=sum(BASE[RAW.index(n)]*q for n,q in RECIPES[j][3].items())/10*1.35
        trend=math.exp(walk[ix])*(1+.07*((at-start).days/max(days,1)));season=1+.17*math.sin(2*math.pi*at.timetuple().tm_yday/365+ix*.6)
        return D(round(base*trend*season*stage*(.97 if qty>500 else 1)*rng.uniform(.96,1.04),2))
    def move(b,src,dst,q,at,p):return s.insert(c,'transfers',dict(batch_id=b,source_id=src,destination_id=dst,quantity=D(q),unit_price=p,transferred_at=at))
    def offer(b,product,ret,at,p):s.insert(c,'price_observations',dict(product_id=products[product],participant_id=ret,batch_id=b,observed_at=at,unit_price=p,price_basis='RETAIL_OFFER'))
    def raw_market(raw,t,farm=None):
        farm=farm or supplier(raw);qty=int(rng.integers(180,650));life=CROPS[RAW.index(raw)][4]
        b=s.raw_batch(c,dict(product_id=products[raw],created_by_participant_id=farm,initial_quantity=qty,produced_at=t,expires_at=t+timedelta(days=life)))
        wh=near(actors['warehouse'],farm)[0];ret=near(actors['retailer'],wh)[int(rng.integers(0,8))];ret2=near(actors['retailer'],farm)[int(rng.integers(0,8))]
        q=int(qty*.7);move(b['id'],farm,wh,q,t+timedelta(hours=3),price(raw,t,1,qty));move(b['id'],wh,ret,int(q*.8),t+timedelta(hours=6),price(raw,t,1.18,q));move(b['id'],farm,ret2,int(qty*.2),t+timedelta(hours=7),price(raw,t,1.08,qty))
        offer(b['id'],raw,ret,t+timedelta(hours=9),price(raw,t,1.45))
        if ret2!=ret:offer(b['id'],raw,ret2,t+timedelta(hours=9),price(raw,t,1.45))
    for day in range(days):
        day_time=start+timedelta(days=day);walk=.97*walk+rng.normal(0,.006,len(walk))
        eligible=[j for j,r in enumerate(RECIPES) if all(active(raw,day_time.month) for raw in r[3])]
        run_count=int(np.clip(rng.poisson(runs),max(1,runs-3),runs+4))
        for k in range(run_count):
            scene=k==0 and day in (0,days-2);j=0 if scene else int(rng.choice(eligible));name,unit,weight,ingredients=RECIPES[j]
            factory=actors['factory'][FACTORY_GROUP[j]];wh=near(actors['warehouse'],factory)[j%2];pool=near(actors['retailer'],factory)[:18]
            n=3 if scene else int(rng.choice([2,3,4],p=[.25,.55,.2]));retailers=[int(p) for p in rng.choice(pool,n,replace=False)]
            t=day_time+timedelta(hours=4,minutes=int(rng.integers(0,90)));size=int(rng.choice([40,60,80,100,120,160]));inputs=[];raw_records=[];tids=[]
            for raw,ref in ingredients.items():
                farm=supplier(raw);needed=D(ref*size);fq=D(needed*D(2 if scene else rng.uniform(1.1,1.8)));wq=D(needed*D(rng.uniform(.3,.65)));dq=D(needed*D(rng.uniform(.2,.45)));total=D((fq+wq+dq)*D(rng.uniform(1.02,1.2)))
                b=s.raw_batch(c,dict(product_id=products[raw],created_by_participant_id=farm,initial_quantity=total,produced_at=t,expires_at=t+timedelta(days=CROPS[RAW.index(raw)][4])))
                for src,dst,q,h,stage in [(farm,factory,fq,3,1),(farm,wh,wq,4,1.02),(farm,retailers[0],dq,5,1.08),(wh,retailers[1],D(wq*D(rng.uniform(.6,.9))),6,1.18)]:tids.append(move(b['id'],src,dst,q,t+timedelta(hours=h),price(raw,t,stage,total))['id'])
                inputs.append(dict(input_batch_id=b['id'],quantity_used=needed));raw_records.append(dict(batch_id=b['id'],product=raw,farm=farm,quantity=str(total)));offer(b['id'],raw,retailers[0],t+timedelta(hours=10),price(raw,t,1.45))
            unusual=rng.random()<rate;factor=float(rng.choice([.65,1.25])) if unusual else float(rng.uniform(.96,1.025))
            oq=min(max(1,int(10*size*factor)),int(sum(ingredients.values())*size/weight));pt=t+timedelta(hours=7)
            out=s.manufacture(c,dict(facility_id=factory,recipe_id=recipes[j],output_quantity=oq,produced_at=pt,expires_at=pt+timedelta(days=FINISHED_DAYS[j]),inputs=inputs))
            if unusual:labels.append(dict(source='production_events',id=out['event']['id'],type='yield',factor=factor,actual_output_quantity=oq))
            second=None
            if scene:
                second=s.manufacture(c,dict(facility_id=factory,recipe_id=recipes[j],output_quantity=10*size,produced_at=t+timedelta(hours=8),expires_at=t+timedelta(hours=8,days=FINISHED_DAYS[j]),inputs=inputs));tids.append(move(second['batch']['id'],factory,retailers[2],6*size,t+timedelta(hours=9),price(name,t,1.1))['id'])
            distributed=oq if rng.random()<.25 else int(oq*rng.uniform(.7,.95));weights=rng.dirichlet(np.ones(n)*5);remaining=distributed
            for h,ret in enumerate(retailers):
                q=remaining if h==n-1 else max(1,int(distributed*weights[h]));remaining-=q;p=price(name,t,1,oq);flag=rng.random()<rate
                if flag:multiplier=float(rng.choice([.55,1.8]));p=D(round(p*D(multiplier),2))
                tx=move(out['batch']['id'],factory,ret,q,t+timedelta(hours=10,minutes=h*12),p);tids.append(tx['id'])
                if flag:labels.append(dict(source='transfers',id=tx['id'],type='price',factor=multiplier))
                for obs in range(3):offer(out['batch']['id'],name,ret,t+timedelta(hours=11+obs),price(name,t,1.28+.01*obs))
            if scene:scenarios.append(dict(day=day,factory=factory,warehouse=wh,retailers=retailers,inputs=raw_records,output=out['batch']['id'],second_output=second['batch']['id'],transfers=tids))
        for raw in [RAW[(day*2)%27],RAW[(day*2+1)%27]]:
            if active(raw,day_time.month):raw_market(raw,day_time+timedelta(hours=5))
        if day%30==0:print(f'Generated {day+1}/{days} business days',flush=True)
    for farm,crop in farm_crops.items():
        if not c.execute(text('SELECT 1 FROM batches WHERE created_by_participant_id=:p'),{'p':int(farm)}).first() and active(crop,(end-timedelta(days=1)).month):raw_market(crop,end-timedelta(hours=19),int(farm))
    return dict(profile='refined-v3',seed=seed,start=start.isoformat(),end=end.isoformat(),timezone='Asia/Kolkata',runs=runs,anomaly_rate=rate,labels=labels,scenarios=scenarios,raw_baselines=dict(zip(RAW,BASE)),recipes=RECIPES,farm_crops=farm_crops)


def audit(c):
    counts={t:c.execute(text(f'SELECT count(*) FROM {t}')).scalar() for t in TABLES}
    checks={
      'negative_prefix':"SELECT count(*) FROM (SELECT sum(delta) OVER(PARTITION BY batch_id,participant_id ORDER BY occurred_at RANGE UNBOUNDED PRECEDING) q FROM v_inventory_movements) x WHERE q<0",
      'amount_mismatch':'SELECT count(*) FROM transfers WHERE total_amount<>quantity*unit_price',
      'invalid_routes':"SELECT count(*) FROM transfers t JOIN participants s ON s.id=t.source_id JOIN participants d ON d.id=t.destination_id WHERE NOT ((s.kind='FARM' AND d.kind IN ('FACILITY','RETAILER')) OR (s.kind='FACILITY' AND d.kind='RETAILER'))",
      'expired_transfer':'SELECT count(*) FROM transfers t JOIN batches b ON b.id=t.batch_id WHERE t.transferred_at>=b.expires_at OR t.transferred_at<=b.produced_at',
      'expired_consumption':'SELECT count(*) FROM production_inputs i JOIN production_events e ON e.id=i.event_id JOIN batches b ON b.id=i.input_batch_id WHERE e.produced_at>=b.expires_at OR e.produced_at<=b.produced_at',
      'offer_mismatch':'SELECT count(*) FROM price_observations o JOIN batches b ON b.id=o.batch_id WHERE o.product_id<>b.product_id',
      'orphan_output':"SELECT count(*) FROM batches b JOIN products p ON p.id=b.product_id LEFT JOIN production_events e ON e.output_batch_id=b.id WHERE p.kind='FINISHED' AND e.id IS NULL",
      'lineage_cycles':'SELECT count(*) FROM v_batch_lineage WHERE input_batch_id=output_batch_id',
    }
    failures={name:c.execute(text(sql)).scalar() for name,sql in checks.items()}
    fk_errors=0
    fk_map={'batches':[('product_id','products'),('created_by_participant_id','participants')],
      'transfers':[('batch_id','batches'),('source_id','participants'),('destination_id','participants')],
      'production_events':[('facility_id','participants'),('output_batch_id','batches'),('recipe_id','recipes')],
      'production_inputs':[('event_id','production_events'),('input_batch_id','batches')],
      'recipes':[('output_product_id','products')],'recipe_ingredients':[('recipe_id','recipes'),('product_id','products')],
      'price_observations':[('product_id','products'),('participant_id','participants'),('batch_id','batches')],
      'defect_reports':[('batch_id','batches'),('participant_id','participants')],
      'anomaly_alerts':[('batch_id','batches'),('transfer_id','transfers'),('production_event_id','production_events'),('price_observation_id','price_observations')]}
    for table,refs in fk_map.items():
        for column,target in refs:
            fk_errors+=c.execute(text(f'SELECT count(*) FROM {table} s LEFT JOIN {target} d ON d.id=s.{column} WHERE s.{column} IS NOT NULL AND d.id IS NULL')).scalar()
    failures['foreign_key_orphans']=fk_errors
    failures['unvalidated_constraints']=c.execute(text("SELECT count(*) FROM pg_constraint WHERE connamespace='public'::regnamespace AND NOT convalidated")).scalar()
    c.execute(text('SELECT check_production(output_batch_id) FROM production_events')).all()
    distributions={}
    for name,sql in {
      'batches_month':"SELECT to_char(produced_at AT TIME ZONE 'Asia/Kolkata','YYYY-MM'),count(*) FROM batches GROUP BY 1 ORDER BY 1",
      'batches_product':'SELECT p.name,count(*) FROM batches b JOIN products p ON p.id=b.product_id GROUP BY 1 ORDER BY 1',
      'participants':'SELECT kind,coalesce(facility_type,\'\'),city,count(*) FROM participants GROUP BY 1,2,3 ORDER BY 1,2,3',
      'routes':'SELECT s.kind,d.kind,count(*) FROM transfers t JOIN participants s ON s.id=t.source_id JOIN participants d ON d.id=t.destination_id GROUP BY 1,2 ORDER BY 1,2',
      'volumes':"SELECT p.name,p.canonical_unit,sum(t.quantity) FROM transfers t JOIN batches b ON b.id=t.batch_id JOIN products p ON p.id=b.product_id GROUP BY 1,2 ORDER BY 1",
      'manufacturing':'SELECT recipe_id,count(*) FROM production_events GROUP BY 1 ORDER BY 1',
      'inventory':'SELECT a.kind,p.name,v.unit,count(*),sum(v.eligible_quantity) FROM v_inventory v JOIN participants a ON a.id=v.participant_id JOIN batches b ON b.id=v.batch_id JOIN products p ON p.id=b.product_id GROUP BY 1,2,3 ORDER BY 1,2,3',
      'expiry':'SELECT (expires_at>now()) AS unexpired,count(*) FROM batches GROUP BY 1',
      'offers_month':"SELECT to_char(observed_at AT TIME ZONE 'Asia/Kolkata','YYYY-MM'),count(*) FROM price_observations GROUP BY 1 ORDER BY 1"
    }.items():distributions[name]=[list(row) for row in c.execute(text(sql)).all()]
    assert not any(failures.values()),failures
    digest=hashlib.sha256()
    for table in TABLES:
        digest.update(table.encode())
        for row in c.execute(text(f'SELECT * FROM {table} ORDER BY 1,2')).mappings():
            digest.update(json.dumps({k:str(v) for k,v in row.items() if k!='created_transaction'},sort_keys=True).encode())
    return dict(counts=counts,failures=failures,distributions=distributions,logical_fingerprint=digest.hexdigest())


def realism_audit(c,metadata):
    failures={'artificial_text':0,'numbered_identity':0,'location_mismatch':0,'farm_crop_mismatch':0,'label_reference':0}
    # Technical IDs, codes, version fields and workbook disclosures are intentionally exempt.
    fields={'participants':['name','city','state','contact'],'products':['name','category'],'recipes':['code'],
            'defect_reports':['defect_type','description'],'anomaly_alerts':['explanation']}
    for table,columns in fields.items():
        for row in c.execute(text(f'SELECT {",".join(columns)} FROM {table}')):
            failures['artificial_text']+=sum(bool(re.search(BAD_NAME,str(value))) for value in row if value is not None)
    for row in c.execute(text('SELECT name,city,postal_code FROM participants')).mappings():
        failures['numbered_identity']+=bool(re.search(r'\d',row['name']))
        failures['location_mismatch']+=(row['city'],row['postal_code']) not in PLACES
    display={key:name for key,name,*rest in CROPS}
    for row in c.execute(text("SELECT b.created_by_participant_id,p.name FROM batches b JOIN products p ON p.id=b.product_id WHERE p.kind='RAW'")):
        failures['farm_crop_mismatch']+=row.name!=display[metadata['farm_crops'][str(row.created_by_participant_id)]]
    for label in metadata['labels']:
        if label['source'] not in ['transfers','production_events']:raise ValueError('Unapproved label source')
        failures['label_reference']+=not bool(c.execute(text(f'SELECT 1 FROM {label["source"]} WHERE id=:id'),{'id':label['id']}).first())
    if metadata.get('profile')=='refined-v3':
        failures['overprecise_weight']=c.execute(text('SELECT (SELECT count(*) FROM batches WHERE initial_quantity<>round(initial_quantity,3))+(SELECT count(*) FROM transfers WHERE quantity<>round(quantity,3))+(SELECT count(*) FROM production_inputs WHERE quantity_used<>round(quantity_used,3))')).scalar()
        failures['overprecise_unit_price']=c.execute(text('SELECT (SELECT count(*) FROM transfers WHERE unit_price<>round(unit_price,2))+(SELECT count(*) FROM price_observations WHERE unit_price<>round(unit_price,2))')).scalar()
    assert not any(failures.values()),failures
    return failures


def coverage(c,metadata):
    if not metadata.get('profile','').startswith('refined-v'):
        raise ValueError('Historical dataset is frozen; use the dedicated replacement')
    return refined_coverage(c,metadata)


def refined_coverage(c,metadata):
    t=datetime.fromisoformat(metadata['end'])-timedelta(hours=2)
    crops={display:key for key,display,*_ in CROPS}
    missing=c.execute(text("SELECT id,city FROM participants p WHERE kind='RETAILER' AND NOT EXISTS(SELECT 1 FROM transfers WHERE destination_id=p.id) ORDER BY id")).mappings().all()
    for missing_index,r in enumerate(missing):
        row=c.execute(text("SELECT v.batch_id,v.participant_id,p.name,p.canonical_unit FROM v_inventory v JOIN batches b ON b.id=v.batch_id JOIN products p ON p.id=b.product_id JOIN participants a ON a.id=v.participant_id WHERE a.kind='FACILITY' AND v.quantity>=25 AND b.expires_at>:t AND b.produced_at<:t ORDER BY (a.city=:city) DESC,b.produced_at DESC,b.id LIMIT 1"),{'t':t,'city':r['city']}).mappings().one()
        if row['name'] in crops:
            ix=RAW.index(crops[row['name']]);base=BASE[ix]*1.2
        else:
            recipe=next(x for x in RECIPES if x[0]==row['name']);base=sum(BASE[RAW.index(k)]*v for k,v in recipe[3].items())/10*1.35
        price=D(round(base*(1+.05*math.sin(missing_index+1)),2));at=t+timedelta(seconds=missing_index+1)
        s.insert(c,'transfers',dict(batch_id=row['batch_id'],source_id=row['participant_id'],destination_id=r['id'],quantity=24 if row['canonical_unit']!='kg' else 25,unit_price=price,transferred_at=at))
    # A completed raw-input consumption event, using only the appropriate crop farms.
    recipe=c.execute(text('SELECT * FROM recipes ORDER BY id LIMIT 1')).mappings().one()
    factory=c.execute(text("SELECT id FROM participants WHERE facility_type='FACTORY' ORDER BY id LIMIT 1")).scalar()
    mt=t-timedelta(hours=3)
    if not c.execute(text('SELECT 1 FROM production_events WHERE recipe_id=:r AND produced_at=:t'),{'r':recipe['id'],'t':mt}).first():
        inputs=[];scale=80
        for ingredient in c.execute(text('SELECT i.*,p.name FROM recipe_ingredients i JOIN products p ON p.id=i.product_id WHERE recipe_id=:r ORDER BY product_id'),{'r':recipe['id']}).mappings():
            key=crops[ingredient['name']];farm=int(next(f for f,raw in metadata['farm_crops'].items() if raw==key));q=ingredient['reference_quantity']*scale
            b=s.raw_batch(c,dict(product_id=ingredient['product_id'],created_by_participant_id=farm,initial_quantity=q,produced_at=mt-timedelta(hours=5),expires_at=mt+timedelta(days=CROPS[RAW.index(key)][4])))
            s.insert(c,'transfers',dict(batch_id=b['id'],source_id=farm,destination_id=factory,quantity=q,unit_price=D(BASE[RAW.index(key)]),transferred_at=mt-timedelta(hours=1)))
            inputs.append(dict(input_batch_id=b['id'],quantity_used=q))
        out=s.manufacture(c,dict(facility_id=factory,recipe_id=recipe['id'],output_quantity=recipe['reference_output_quantity']*scale,produced_at=mt,expires_at=mt+timedelta(hours=recipe['shelf_life_hours']),inputs=inputs))
        retailer=c.execute(text("SELECT id FROM participants WHERE kind='RETAILER' ORDER BY id LIMIT 1")).scalar()
        s.insert(c,'transfers',dict(batch_id=out['batch']['id'],source_id=factory,destination_id=retailer,quantity=recipe['reference_output_quantity']*scale,unit_price=D(round(sum(BASE[RAW.index(k)]*v for k,v in RECIPES[0][3].items())/10*1.35,2)),transferred_at=mt+timedelta(hours=1)))
    return dict(catalog_and_farm_batches=0,new_retailer_receipts=len(missing))


def cell(value):
    if isinstance(value,UUID):return str(value)
    if isinstance(value,datetime):
        if value.microsecond:return value.astimezone(timezone.utc).isoformat(timespec='microseconds')
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    if isinstance(value,Decimal):
        if len(value.normalize().as_tuple().digits)<=15 and Decimal(str(float(value)))==value:return float(value)
        return str(value)
    if isinstance(value,(dict,list)):return json.dumps(value,sort_keys=True)
    if isinstance(value,int) and abs(value)>999999999999999:return str(value)
    return value


def export(c,directory,metadata):
    directory.mkdir(parents=True,exist_ok=True)
    result=audit(c)
    if metadata.get('profile','').startswith('refined-v'):result['realism_checks']=realism_audit(c,metadata)
    wb=Workbook();summary=wb.active;summary.title='Dataset_Summary'
    summary.append(['Table','Actual PostgreSQL rows']);dictionary=wb.create_sheet('Data_Dictionary');dictionary.append(['Table','Column','PostgreSQL type','Key / reference','Excel convention'])
    expected={}
    for table in TABLES:
        ws=wb.create_sheet(table.title());data=c.execute(text(f'SELECT * FROM {table} ORDER BY 1,2')).mappings().all()
        columns=c.execute(text("SELECT column_name,data_type FROM information_schema.columns WHERE table_schema='public' AND table_name=:t ORDER BY ordinal_position"),{'t':table}).all()
        keys=[col[0] for col in columns];ws.append(keys)
        normalized=[[cell(row[k]) for k in keys] for row in data];expected[ws.title]=normalized
        for row_index,row in enumerate(normalized,2):
            ws.append(row)
            for column_index in range(1,len(keys)+1):
                x=ws.cell(row_index,column_index)
                if isinstance(x.value,str):x.data_type='s' # prevent Excel formulas in arbitrary DB text
                if isinstance(x.value,datetime):x.number_format='yyyy-mm-dd hh:mm:ss "UTC"'
                elif isinstance(x.value,float):
                    if keys[column_index-1] in ['unit_price','total_amount']:x.number_format='"₹" #,##0.00'
                    else:x.number_format='#,##0.###'
        summary.append([table,len(data)])
        for key,typ in columns:
            refs=c.execute(text("SELECT tc.constraint_type,ccu.table_name,ccu.column_name FROM information_schema.table_constraints tc JOIN information_schema.key_column_usage k ON k.constraint_name=tc.constraint_name AND k.constraint_schema=tc.constraint_schema LEFT JOIN information_schema.constraint_column_usage ccu ON ccu.constraint_name=tc.constraint_name AND ccu.constraint_schema=tc.constraint_schema WHERE tc.table_schema='public' AND tc.table_name=:t AND k.column_name=:k"),{'t':table,'k':key}).all()
            dictionary.append([table,key,typ,str([tuple(r) for r in refs]),'Native exact numbers, otherwise Decimal/large-ID text; whole-second UTC native dates, otherwise exact ISO8601 text'])
    for k in ['seed','start','end','timezone','runs','anomaly_rate']:summary.append([k,str(metadata.get(k,''))])
    summary.append(['Disclosure','Demonstration dataset. Fictional business records; INR and product canonical units.'])
    for ws in wb:
        ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
        for x in ws[1]:x.fill=PatternFill('solid',fgColor='19272F');x.font=Font(color='FFFFFF',bold=True)
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width=min(55,max(16,max(len(str(v.value or '')) for v in list(col)[:100])+2))
    path=directory/'TraceFood_Synthetic_Data.xlsx';wb.save(path)
    reopened=load_workbook(path,read_only=True,data_only=False)
    for name,rows in expected.items():
        actual=[list(row) for row in reopened[name].iter_rows(min_row=2,values_only=True)]
        assert actual==rows, f'Export value/row mismatch: {name}'
    reopened.close()
    readme=directory/'README.txt';readme.write_text('Synthetic TraceFood PostgreSQL snapshot. '+json.dumps({k:v for k,v in metadata.items() if k not in ['labels','scenarios','recipes']},default=str)+'\nNative numbers are used only with <=15 significant digits and exact decimal roundtrip, otherwise lossless text. Whole-second timestamps are native UTC dates; subsecond timestamps are exact UTC ISO8601 text. IDs are numeric only within Excel exact integer range. Units from products; money INR. Internal role credentials/catalog/Alembic excluded; production created_transaction retained as internal provenance. Labels are outside operational tables, not included as model features.\n'+json.dumps(result['counts']),encoding='utf-8')
    archive=directory/'TraceFood_Synthetic_Data.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        z.write(path,path.name);z.write(readme,readme.name)
    with zipfile.ZipFile(archive) as z:assert z.testzip() is None
    return str(archive)


def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','generate','coverage','audit','summary','export']);p.add_argument('--database',default=TARGET,choices=DATABASES);p.add_argument('--seed',type=int,default=20261128);p.add_argument('--start',default='2025-11-28');p.add_argument('--end',default='2026-11-28');p.add_argument('--runs',type=int,default=8);p.add_argument('--anomaly-rate',type=float,default=.02)
    a=p.parse_args();folder=OUT/a.database;folder.mkdir(parents=True,exist_ok=True)
    if a.action=='prepare':
        from app.db.bootstrap import run
        from alembic import command
        from alembic.config import Config
        run('roles',a.database);settings.migration_database_url=make_url(settings.migration_database_url).set(database=a.database).render_as_string(hide_password=False)
        command.upgrade(Config('alembic.ini'),'head');run('grants',a.database);return
    with engine(a.database).begin() as c:
        c.execute(text("SET LOCAL TIME ZONE 'UTC'"))
        if a.action=='generate':
            c.execute(text('SELECT pg_advisory_xact_lock(20261128)'))
            metadata=generate(c,a.seed,datetime.fromisoformat(a.start).replace(tzinfo=IST),datetime.fromisoformat(a.end).replace(tzinfo=IST),a.runs,a.anomaly_rate)
            audit(c)
        else:
            if a.action=='coverage':
                metadata=json.loads((folder/'generation.json').read_text());print(coverage(c,metadata));audit(c);return
            c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            metadata=json.loads((folder/'generation.json').read_text())
            if a.action=='export':print(export(c,folder,metadata));return
            result=audit(c)
            if metadata.get('profile','').startswith('refined-v'):result['realism_checks']=realism_audit(c,metadata)
            (folder/'audit.json').write_text(json.dumps(result,default=str,indent=2));print(json.dumps(result['counts']));return
    (folder/'generation.json').write_text(json.dumps(metadata,default=str,indent=2))
    print('Committed validated generation; metadata saved:',folder)


if __name__=='__main__':
    try:main()
    except ValueError as exc:raise SystemExit(str(exc)) from None
