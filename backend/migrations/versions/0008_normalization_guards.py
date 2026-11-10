"""Tighten normalization reference and quarantine integrity without modifying deployed history."""
from alembic import op
revision='0008_normalization_guards'
down_revision='0007_normalization'
branch_labels=None
depends_on=None

def upgrade():
    # Earlier attempts may encode absent output as JSON null; preserve those immutable rows.
    op.drop_constraint(op.f('ck_normalization_attempts_normalization_accepted_output'),'normalization_attempts',type_='check')
    op.create_check_constraint(op.f('ck_normalization_attempts_normalization_accepted_output'),'normalization_attempts',
        "(outcome IN ('accepted','accepted_with_warnings') AND canonical_event_id IS NOT NULL AND output IS NOT NULL AND jsonb_typeof(output) = 'object') OR (outcome IN ('quarantined','rejected') AND canonical_event_id IS NULL AND (output IS NULL OR output = 'null'::jsonb))")
    op.drop_constraint(op.f('ck_quarantine_reviews_action_values'),'quarantine_reviews',type_='check')
    op.create_check_constraint(op.f('ck_quarantine_reviews_action_values'),'quarantine_reviews',
        "action IN ('acknowledge','needs_mapping','reprocess','validated','validation_failed')")
    op.execute('''
CREATE FUNCTION reconx_normalization_reference_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME = 'normalization_jobs' THEN
  IF NEW.payment_reference_id IS NOT NULL AND NOT EXISTS (
   SELECT 1 FROM payment_references r WHERE r.id = NEW.payment_reference_id AND r.tenant_id = NEW.tenant_id AND r.provider_id = NEW.provider_id
  ) THEN RAISE EXCEPTION 'Payment reference must share job tenant and provider' USING ERRCODE = '23514'; END IF;
 ELSIF TG_TABLE_NAME = 'quarantine_reviews' THEN
  IF NEW.job_id IS NOT NULL AND NOT EXISTS (
   SELECT 1 FROM normalization_jobs j JOIN quarantined_records q ON q.tenant_id = j.tenant_id AND q.raw_event_id = j.raw_event_id AND q.provider_id = j.provider_id
   WHERE j.id = NEW.job_id AND j.tenant_id = NEW.tenant_id AND q.id = NEW.quarantine_id
  ) THEN RAISE EXCEPTION 'Review job must share quarantine source' USING ERRCODE = '23514'; END IF;
 ELSIF TG_TABLE_NAME = 'quarantined_records' THEN
  IF NEW.status <> 'open' OR NOT EXISTS (
   SELECT 1 FROM normalization_attempts a WHERE a.id = NEW.attempt_id AND a.tenant_id = NEW.tenant_id AND a.outcome IN ('quarantined','rejected')
  ) THEN RAISE EXCEPTION 'Quarantine must start open from a failed validation attempt' USING ERRCODE = '23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER normalization_reference_guard BEFORE INSERT ON normalization_jobs FOR EACH ROW EXECUTE FUNCTION reconx_normalization_reference_guard();
CREATE TRIGGER quarantine_review_link_guard BEFORE INSERT ON quarantine_reviews FOR EACH ROW EXECUTE FUNCTION reconx_normalization_reference_guard();
CREATE TRIGGER quarantine_outcome_guard BEFORE INSERT ON quarantined_records FOR EACH ROW EXECUTE FUNCTION reconx_normalization_reference_guard();
''')

def downgrade():
    op.execute('DROP TRIGGER normalization_reference_guard ON normalization_jobs')
    op.execute('DROP TRIGGER quarantine_review_link_guard ON quarantine_reviews')
    op.execute('DROP TRIGGER quarantine_outcome_guard ON quarantined_records')
    op.execute('DROP FUNCTION reconx_normalization_reference_guard()')
    op.drop_constraint(op.f('ck_normalization_attempts_normalization_accepted_output'),'normalization_attempts',type_='check')
    op.create_check_constraint(op.f('ck_normalization_attempts_normalization_accepted_output'),'normalization_attempts',
        "(outcome IN ('accepted','accepted_with_warnings')) = (canonical_event_id IS NOT NULL AND output IS NOT NULL)")
    op.drop_constraint(op.f('ck_quarantine_reviews_action_values'),'quarantine_reviews',type_='check')
    # This fails safely when newer review actions exist rather than rewriting immutable history.
    op.create_check_constraint(op.f('ck_quarantine_reviews_action_values'),'quarantine_reviews',
        "action IN ('acknowledge','needs_mapping','reprocess','validated')")
