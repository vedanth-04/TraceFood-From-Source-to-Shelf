"""Enable narrowly granted report writes and terminal resolution."""
from alembic import op
revision='0005'
down_revision='0004'

def upgrade():
    op.execute("""CREATE OR REPLACE FUNCTION validate_report() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE first_at timestamptz;
    BEGIN
      IF TG_OP='INSERT' AND (NEW.status<>'OPEN' OR NEW.resolved_at IS NOT NULL) THEN
        RAISE EXCEPTION 'New reports must be open' USING ERRCODE='23514'; END IF;
      IF TG_OP='UPDATE' THEN
        IF (to_jsonb(NEW)-ARRAY['status','resolved_at','code']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['status','resolved_at','code']) THEN
          RAISE EXCEPTION 'Report scope immutable' USING ERRCODE='23514'; END IF;
        IF OLD.status<>'OPEN' OR NEW.status<>'RESOLVED' THEN
          RAISE EXCEPTION 'Only open reports may be resolved' USING ERRCODE='23514'; END IF;
      END IF;
      SELECT min(occurred_at) INTO first_at FROM v_inventory_movements
        WHERE batch_id=NEW.batch_id AND participant_id=NEW.participant_id AND delta>0;
      IF first_at IS NULL OR NEW.exposure_from<first_at OR NEW.reported_at>statement_timestamp() OR NEW.resolved_at>statement_timestamp() THEN
        RAISE EXCEPTION 'Invalid report holding/exposure/date' USING ERRCODE='23514'; END IF;
      RETURN NEW;
    END $$;
    GRANT INSERT(batch_id,participant_id,reported_at,exposure_from,defect_type,description) ON defect_reports TO tracefood_app;
    GRANT UPDATE(status,resolved_at) ON defect_reports TO tracefood_app;
    GRANT USAGE ON SEQUENCE defect_reports_id_seq TO tracefood_app;
    """)

def downgrade():
    raise RuntimeError('Destructive downgrade disabled')
