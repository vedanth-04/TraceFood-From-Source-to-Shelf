"""Small synthetic M1 fixture only; refuses nonempty demo data, never resets."""
import argparse
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from sqlalchemy import create_engine, text
from app.config import settings
from app import services as s


def load(c, suffix='M1', t=None):
    t=t or datetime(2026,1,1,tzinfo=timezone.utc)
    actors={}
    for name,kind,subtype in [('farm','FARM',None),('farm2','FARM',None),('factory','FACILITY','FACTORY'),('warehouse','FACILITY','WAREHOUSE'),('retailer','RETAILER',None),('retailer2','RETAILER',None)]:
        actors[name]=s.insert(c,'participants',dict(kind=kind,facility_type=subtype,name=f'Synthetic {suffix} {name}',city='Mysuru',state='Karnataka',postal_code='570001',contact='fictional@example.invalid'))['id']
    products={}
    for name,kind,unit,weight in [('Tomato','RAW','kg',None),('Sugar','RAW','kg',None),('Sauce','FINISHED','bottle','0.4')]:
        products[name]=s.insert(c,'products',dict(name=f'Synthetic {suffix} {name}',category='Food',kind=kind,canonical_unit=unit,net_weight_kg_per_unit=weight))['id']
    recipe=s.insert(c,'recipes',dict(code=f'SAUCE-{suffix}',version=1,output_product_id=products['Sauce'],reference_output_quantity=20,shelf_life_hours=720))['id']
    for name,qty in [('Tomato',10),('Sugar',2)]:
        s.insert(c,'recipe_ingredients',dict(recipe_id=recipe,product_id=products[name],reference_quantity=qty))
    raw=s.raw_batch(c,dict(product_id=products['Tomato'],created_by_participant_id=actors['farm'],initial_quantity=100,produced_at=t,expires_at=t+timedelta(days=10)))
    sugar=s.raw_batch(c,dict(product_id=products['Sugar'],created_by_participant_id=actors['farm2'],initial_quantity=20,produced_at=t,expires_at=t+timedelta(days=60)))
    def transfer(batch,source,dest,qty,hour):
        return s.insert(c,'transfers',dict(batch_id=batch,source_id=actors[source],destination_id=actors[dest],quantity=qty,unit_price='10.125',transferred_at=t+timedelta(hours=hour)))
    transfer(raw['id'],'farm','factory',60,1)
    transfer(sugar['id'],'farm2','factory',12,2)
    output=s.manufacture(c,dict(facility_id=actors['factory'],recipe_id=recipe,output_quantity=20,produced_at=t+timedelta(hours=3),expires_at=t+timedelta(days=20),inputs=[dict(input_batch_id=raw['id'],quantity_used=10),dict(input_batch_id=sugar['id'],quantity_used=2)]))
    transfer(raw['id'],'farm','warehouse',20,4)
    transfer(raw['id'],'farm','retailer',10,5)
    transfer(raw['id'],'warehouse','retailer',10,6)
    transfer(output['batch']['id'],'factory','retailer',5,7)
    transfer(output['batch']['id'],'factory','retailer2',5,8)
    offer=s.insert(c,'price_observations',dict(product_id=products['Tomato'],participant_id=actors['retailer'],batch_id=raw['id'],observed_at=t+timedelta(hours=9),unit_price=18,price_basis='RETAIL_OFFER'))
    return dict(actors=actors,products=products,recipe=recipe,raw=raw,sugar=sugar,output=output,offer=offer,t=t)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--confirm-synthetic-fixture',action='store_true',required=True)
    p.parse_args()
    with create_engine(settings.migration_database_url,hide_parameters=True).begin() as c:
        if c.execute(text('SELECT count(*) FROM participants')).scalar():
            raise SystemExit('Refusing fixture load: participants already exist; nothing changed')
        d=load(c)
    print('Synthetic M1 fixture committed: 6 participants, 3 products, 3 batches, 7 transfers, 1 production event, 2 inputs, 1 offer.')
    print('Raw:',d['raw']['code'],'Sugar:',d['sugar']['code'],'Finished:',d['output']['batch']['code'])
