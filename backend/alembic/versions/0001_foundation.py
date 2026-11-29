"""Eleven core tables, integrity triggers, inventory/lineage/market and reader views."""
from pathlib import Path
from alembic import op

revision = '0001'
down_revision = None


def upgrade():
    script = (Path(__file__).parents[1] / 'schema.sql').read_text(encoding='utf-8')
    with op.get_bind().connection.driver_connection.cursor() as cursor:
        cursor.execute(script)


def downgrade():
    raise RuntimeError('Destructive downgrade disabled; use an explicitly approved recovery plan.')
