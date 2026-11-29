"""Parameterized SQLAlchemy services. Caller owns one transaction per mutation."""
from sqlalchemy import text


def insert(c, table, data):
    # table/column identifiers come exclusively from typed endpoints, never user text.
    allowed = {'participants','products','batches','transfers','production_events','production_inputs','price_observations','recipes','recipe_ingredients'}
    if table not in allowed:
        raise ValueError('Unsupported relation')
    keys = list(data)
    if not all(k.replace('_','').isalnum() for k in keys):
        raise ValueError('Invalid field')
    query = f'INSERT INTO {table} ({",".join(keys)}) VALUES ({",".join(":"+k for k in keys)}) RETURNING *'
    return dict(c.execute(text(query), data).mappings().one())


def raw_batch(c, data):
    kind = c.execute(text('SELECT kind FROM products WHERE id=:id'), {'id':data['product_id']}).scalar_one_or_none()
    if kind != 'RAW':
        raise ValueError('Select an existing raw product')
    return insert(c, 'batches', data)


def manufacture(c, data):
    c.execute(text('SET CONSTRAINTS ALL DEFERRED'))
    ids = sorted(i['input_batch_id'] for i in data['inputs'])
    for bid in ids:
        c.execute(text('SELECT id FROM batches WHERE id=:id FOR UPDATE'), {'id':bid})
    recipe = c.execute(text('SELECT output_product_id FROM recipes WHERE id=:id'), {'id':data['recipe_id']}).scalar_one_or_none()
    if recipe is None:
        raise ValueError('Recipe not found')
    output = insert(c,'batches',dict(product_id=recipe, created_by_participant_id=data['facility_id'],initial_quantity=data['output_quantity'],produced_at=data['produced_at'],expires_at=data['expires_at']))
    event = insert(c,'production_events',dict(facility_id=data['facility_id'],output_batch_id=output['id'],recipe_id=data['recipe_id'],produced_at=data['produced_at']))
    for item in sorted(data['inputs'],key=lambda x:x['input_batch_id']):
        insert(c,'production_inputs',dict(event_id=event['id'],**item))
    # Force deferred validations before returning; commit remains caller-owned.
    c.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
    c.execute(text('SET CONSTRAINTS ALL DEFERRED'))
    return {'batch':output,'event':event}
