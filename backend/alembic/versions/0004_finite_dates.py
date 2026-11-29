"""Reject PostgreSQL infinity timestamps in operational history."""
from alembic import op
revision='0004'
down_revision='0003'


def upgrade():
    columns={'batches':['produced_at','expires_at'],'transfers':['transferred_at'],
             'production_events':['produced_at'],'price_observations':['observed_at'],
             'defect_reports':['reported_at','exposure_from','resolved_at'],
             'anomaly_alerts':['detected_at','closed_at']}
    for table,fields in columns.items():
        for field in fields:
            op.execute(f'ALTER TABLE {table} ADD CONSTRAINT {table}_{field}_finite CHECK ({field} IS NULL OR isfinite({field}))')


def downgrade():
    raise RuntimeError('Destructive downgrade disabled')
