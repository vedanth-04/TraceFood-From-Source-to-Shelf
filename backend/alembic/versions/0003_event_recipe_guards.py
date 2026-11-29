"""Require finished outputs and serialize recipe use with recipe ingredient insertion."""
from alembic import op
revision='0003'
down_revision='0002'


def upgrade():
    op.execute("""
    CREATE FUNCTION validate_event() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      PERFORM id FROM recipes WHERE id=NEW.recipe_id FOR UPDATE;
      IF (SELECT p.kind FROM batches b JOIN products p ON p.id=b.product_id WHERE b.id=NEW.output_batch_id)<>'FINISHED' THEN
        RAISE EXCEPTION 'Production output must be finished' USING ERRCODE='23514';
      END IF; RETURN NEW;
    END $$;
    CREATE TRIGGER event_guard BEFORE INSERT ON production_events FOR EACH ROW EXECUTE FUNCTION validate_event();
    CREATE OR REPLACE FUNCTION seal_recipe() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      PERFORM id FROM recipes WHERE id=NEW.recipe_id FOR UPDATE;
      IF EXISTS(SELECT 1 FROM production_events WHERE recipe_id=NEW.recipe_id) THEN
        RAISE EXCEPTION 'Used recipe version is immutable' USING ERRCODE='23514';
      END IF; RETURN NEW;
    END $$;
    """)


def downgrade():
    raise RuntimeError('Destructive downgrade disabled')
