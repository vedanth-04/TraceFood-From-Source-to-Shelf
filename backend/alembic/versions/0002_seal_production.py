"""Seal committed production input sets and account for generated report code."""
from alembic import op

revision='0002'
down_revision='0001'


def upgrade():
    op.execute("ALTER TABLE production_events ADD COLUMN created_transaction text NOT NULL DEFAULT pg_current_xact_id()::text")
    op.execute("""
    CREATE FUNCTION seal_input_set() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF (SELECT created_transaction FROM production_events WHERE id=NEW.event_id)<>pg_current_xact_id()::text THEN
        RAISE EXCEPTION 'Committed production input set is immutable' USING ERRCODE='23514';
      END IF; RETURN NEW;
    END $$;
    CREATE TRIGGER sealed_input_guard BEFORE INSERT ON production_inputs FOR EACH ROW EXECUTE FUNCTION seal_input_set();
    CREATE FUNCTION seal_recipe() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF EXISTS(SELECT 1 FROM production_events WHERE recipe_id=NEW.recipe_id) THEN
        RAISE EXCEPTION 'Used recipe version is immutable' USING ERRCODE='23514';
      END IF; RETURN NEW;
    END $$;
    CREATE TRIGGER sealed_recipe_guard BEFORE INSERT ON recipe_ingredients FOR EACH ROW EXECUTE FUNCTION seal_recipe();
    CREATE OR REPLACE FUNCTION validate_report() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE first_at timestamptz;
    BEGIN
      IF TG_OP='UPDATE' AND (to_jsonb(NEW)-ARRAY['status','resolved_at','code']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['status','resolved_at','code']) THEN
        RAISE EXCEPTION 'Report scope immutable' USING ERRCODE='23514'; END IF;
      SELECT min(occurred_at) INTO first_at FROM v_inventory_movements WHERE batch_id=NEW.batch_id AND participant_id=NEW.participant_id AND delta>0;
      IF first_at IS NULL OR NEW.exposure_from<first_at OR NEW.reported_at>statement_timestamp() OR NEW.resolved_at>statement_timestamp() THEN
        RAISE EXCEPTION 'Invalid report holding/exposure/date' USING ERRCODE='23514'; END IF; RETURN NEW;
    END $$;
    """)


def downgrade():
    raise RuntimeError('Destructive downgrade disabled')
