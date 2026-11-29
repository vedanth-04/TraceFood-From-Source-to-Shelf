"""Allow evaluated model alerts, with immutable evidence and an open initial state."""
from alembic import op
revision='0006'
down_revision='0005'
def upgrade():
    op.execute("""CREATE FUNCTION alert_initial_state() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.status<>'OPEN' OR NEW.closed_at IS NOT NULL THEN RAISE EXCEPTION 'New model alerts must be open' USING ERRCODE='23514'; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER alert_initial_guard BEFORE INSERT ON anomaly_alerts FOR EACH ROW EXECUTE FUNCTION alert_initial_state();
    GRANT INSERT(alert_type,batch_id,transfer_id,production_event_id,price_observation_id,model_version,score,explanation,detected_at) ON anomaly_alerts TO tracefood_app;
    GRANT USAGE ON SEQUENCE anomaly_alerts_id_seq TO tracefood_app;
    REVOKE ALL ON FUNCTION alert_initial_state() FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION alert_initial_state() TO tracefood_app;
    """)
def downgrade():raise RuntimeError('Destructive downgrade disabled')
