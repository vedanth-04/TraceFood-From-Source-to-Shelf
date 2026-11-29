"""Curated assistant views and replay-safe typed transfers; no generated write SQL."""
from alembic import op
revision='0007'
down_revision='0006'
def upgrade():
    op.execute('''ALTER TABLE transfers ADD COLUMN assistant_request_id uuid UNIQUE;
    CREATE VIEW nlp.defects AS SELECT id,code,batch_id,participant_id,reported_at,exposure_from,defect_type,status,resolved_at FROM public.defect_reports;
    CREATE VIEW nlp.anomalies AS SELECT id,alert_type,batch_id,transfer_id,production_event_id,price_observation_id,model_version,score,detected_at,status,
      explanation->>'product_name' AS product_name,explanation->>'observed' AS observed,explanation->>'baseline_median' AS baseline FROM public.anomaly_alerts;
    GRANT SELECT ON nlp.defects,nlp.anomalies TO tracefood_nlp;
    ''')
def downgrade():raise RuntimeError('Destructive downgrade disabled')
