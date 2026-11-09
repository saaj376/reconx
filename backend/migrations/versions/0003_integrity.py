"""Enforce immutable evidence, allocation limits, balanced journals and audit history.

These triggers are part of the schema, not optional application validations.
"""

from alembic import op

revision = "0003_integrity"
down_revision = "0002_canonical"
branch_labels = None
depends_on = None

SQL = r"""
CREATE FUNCTION reconx_reject_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'Historical records are append-only' USING ERRCODE = '23514';
END $$;

CREATE FUNCTION reconx_provider_version_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' OR (to_jsonb(NEW) - ARRAY['status','updated_at']) IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status','updated_at']) THEN
    RAISE EXCEPTION 'Create a new provider configuration version' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION reconx_discrepancy_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' OR (to_jsonb(NEW) - ARRAY['status','assigned_to','resolved_at','updated_at']) IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status','assigned_to','resolved_at','updated_at']) THEN
    RAISE EXCEPTION 'Discrepancy evidence is immutable' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION reconx_audit_json_safe(value jsonb) RETURNS boolean LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE k text; v jsonb;
BEGIN
  IF jsonb_typeof(value) = 'object' THEN
    FOR k, v IN SELECT * FROM jsonb_each(value) LOOP
      IF lower(regexp_replace(k, '[^a-zA-Z0-9]', '', 'g')) IN
        ('password','secret','token','accesstoken','refreshtoken','authorization','credentials','credential','pan','cvv','cvc','cardnumber','apikey','clientsecret','privatekey')
        OR NOT reconx_audit_json_safe(v) THEN RETURN false; END IF;
    END LOOP;
  ELSIF jsonb_typeof(value) = 'array' THEN
    FOR v IN SELECT * FROM jsonb_array_elements(value) LOOP
      IF NOT reconx_audit_json_safe(v) THEN RETURN false; END IF;
    END LOOP;
  END IF;
  RETURN true;
END $$;

CREATE FUNCTION reconx_validate_audit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT reconx_audit_json_safe(NEW.metadata) OR NOT reconx_audit_json_safe(NEW.before_state) OR NOT reconx_audit_json_safe(NEW.after_state) THEN
    RAISE EXCEPTION 'Sensitive audit keys are prohibited' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER audit_safe BEFORE INSERT ON audit_events FOR EACH ROW EXECUTE FUNCTION reconx_validate_audit();

CREATE FUNCTION reconx_record_audit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE tenant uuid; before_value jsonb; financial uuid;
BEGIN
  tenant := CASE WHEN TG_TABLE_NAME = 'tenants' THEN NEW.id ELSE NEW.tenant_id END;
  financial := CASE WHEN TG_TABLE_NAME = 'financial_events' THEN NEW.id ELSE NULL END;
  IF TG_OP = 'UPDATE' THEN
    before_value := jsonb_build_object('id', OLD.id, 'status', to_jsonb(OLD)->'status');
  END IF;
  INSERT INTO audit_events (id, tenant_id, financial_event_id, actor_id, actor_type, action, target_type, target_id, before_state, after_state, metadata)
  VALUES (gen_random_uuid(), tenant, financial, COALESCE(NULLIF(current_setting('reconx.actor_id', true), ''), 'database'),
    'service', lower(TG_OP), TG_TABLE_NAME, NEW.id, before_value,
    jsonb_build_object('id', NEW.id, 'status', to_jsonb(NEW)->'status'), '{}'::jsonb);
  RETURN NEW;
END $$;

CREATE FUNCTION reconx_validate_raw() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.hash_method = 'wire_utf8_sha256') <> (NEW.original_body IS NOT NULL) THEN
    RAISE EXCEPTION 'Wire evidence requires the original body' USING ERRCODE = '23514';
  END IF;
  IF NEW.original_body IS NOT NULL AND NEW.original_body::jsonb IS DISTINCT FROM NEW.payload THEN
    RAISE EXCEPTION 'Wire evidence and JSON payload disagree' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER raw_body_consistency BEFORE INSERT ON raw_events FOR EACH ROW EXECUTE FUNCTION reconx_validate_raw();

CREATE FUNCTION reconx_validate_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.original_amount::numeric IS DISTINCT FROM NEW.amount_decimal THEN
    RAISE EXCEPTION 'Original and decimal amounts disagree' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER event_amount_consistency BEFORE INSERT ON financial_events FOR EACH ROW EXECUTE FUNCTION reconx_validate_event();

CREATE FUNCTION reconx_validate_allocation() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE capacity numeric; used numeric; parent_provider uuid; other_provider uuid;
BEGIN
  IF TG_TABLE_NAME = 'payout_allocations' THEN
    SELECT amount_minor, provider_id INTO capacity, parent_provider FROM payouts WHERE id = NEW.payout_id AND tenant_id = NEW.tenant_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Unknown payout' USING ERRCODE = '23503'; END IF;
    SELECT coalesce(sum(allocated_amount_minor),0) INTO used FROM payout_allocations WHERE tenant_id = NEW.tenant_id AND payout_id = NEW.payout_id;
    IF used + NEW.allocated_amount_minor > capacity THEN RAISE EXCEPTION 'Payout allocation exceeds eligible amount' USING ERRCODE = '23514'; END IF;
    SELECT net_amount_minor, provider_id INTO capacity, other_provider FROM settlement_batches WHERE id = NEW.settlement_batch_id AND tenant_id = NEW.tenant_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Unknown settlement' USING ERRCODE = '23503'; END IF;
    IF parent_provider <> other_provider THEN RAISE EXCEPTION 'Provider mismatch' USING ERRCODE = '23514'; END IF;
    SELECT coalesce(sum(allocated_amount_minor),0) INTO used FROM payout_allocations WHERE tenant_id = NEW.tenant_id AND settlement_batch_id = NEW.settlement_batch_id;
    IF used + NEW.allocated_amount_minor > capacity THEN RAISE EXCEPTION 'Settlement allocation exceeds eligible amount' USING ERRCODE = '23514'; END IF;
  ELSIF TG_TABLE_NAME = 'settlement_event_allocations' THEN
    SELECT abs(amount_minor::numeric), provider_id INTO capacity, parent_provider FROM financial_events WHERE id = NEW.financial_event_id AND tenant_id = NEW.tenant_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Unknown event' USING ERRCODE = '23503'; END IF;
    IF capacity IS NULL THEN RAISE EXCEPTION 'Unknown precision cannot be allocated in minor units' USING ERRCODE = '23514'; END IF;
    SELECT coalesce(sum(allocated_amount_minor),0) INTO used FROM settlement_event_allocations WHERE tenant_id = NEW.tenant_id AND financial_event_id = NEW.financial_event_id;
    IF used + NEW.allocated_amount_minor > capacity THEN RAISE EXCEPTION 'Event allocation exceeds eligible amount' USING ERRCODE = '23514'; END IF;
    SELECT abs((to_jsonb(s)->>(NEW.component || '_amount_minor'))::numeric), provider_id INTO capacity, other_provider FROM settlement_batches s WHERE id = NEW.settlement_batch_id AND tenant_id = NEW.tenant_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Unknown settlement' USING ERRCODE = '23503'; END IF;
    IF parent_provider <> other_provider THEN RAISE EXCEPTION 'Provider mismatch' USING ERRCODE = '23514'; END IF;
    SELECT coalesce(sum(allocated_amount_minor),0) INTO used FROM settlement_event_allocations WHERE tenant_id = NEW.tenant_id AND settlement_batch_id = NEW.settlement_batch_id AND component = NEW.component;
    IF capacity IS NULL OR used + NEW.allocated_amount_minor > capacity THEN RAISE EXCEPTION 'Settlement component allocation exceeds eligible amount' USING ERRCODE = '23514'; END IF;
  ELSIF TG_TABLE_NAME = 'match_group_events' THEN
    SELECT abs(amount_minor::numeric) INTO capacity FROM financial_events WHERE id = NEW.financial_event_id AND tenant_id = NEW.tenant_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Unknown event' USING ERRCODE = '23503'; END IF;
    IF capacity IS NULL THEN RAISE EXCEPTION 'Unknown precision cannot be allocated in minor units' USING ERRCODE = '23514'; END IF;
    SELECT coalesce(sum(allocated_amount_minor),0) INTO used FROM match_group_events WHERE tenant_id = NEW.tenant_id AND financial_event_id = NEW.financial_event_id AND reconciliation_run_id = NEW.reconciliation_run_id;
    IF used + NEW.allocated_amount_minor > capacity THEN RAISE EXCEPTION 'Run event allocation exceeds eligible amount' USING ERRCODE = '23514'; END IF;
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER allocation_limits BEFORE INSERT ON payout_allocations FOR EACH ROW EXECUTE FUNCTION reconx_validate_allocation();

CREATE TRIGGER allocation_limits BEFORE INSERT ON settlement_event_allocations FOR EACH ROW EXECUTE FUNCTION reconx_validate_allocation();

CREATE TRIGGER allocation_limits BEFORE INSERT ON match_group_events FOR EACH ROW EXECUTE FUNCTION reconx_validate_allocation();

CREATE FUNCTION reconx_snapshot_child_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_xid xid;
BEGIN
  IF TG_TABLE_NAME = 'run_input_events' THEN
    SELECT xmin INTO parent_xid FROM reconciliation_runs WHERE tenant_id = NEW.tenant_id AND id = NEW.reconciliation_run_id;
  ELSIF TG_TABLE_NAME = 'match_group_events' THEN
    SELECT xmin INTO parent_xid FROM match_groups WHERE tenant_id = NEW.tenant_id AND id = NEW.match_group_id;
  ELSE
    SELECT xmin INTO parent_xid FROM ledger_journals WHERE tenant_id = NEW.tenant_id AND id = NEW.journal_id;
  END IF;
  IF parent_xid IS DISTINCT FROM pg_current_xact_id()::text::xid THEN
    RAISE EXCEPTION 'Snapshot children must be inserted with their parent transaction' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER snapshot_membership BEFORE INSERT ON run_input_events FOR EACH ROW EXECUTE FUNCTION reconx_snapshot_child_guard();
CREATE TRIGGER snapshot_membership BEFORE INSERT ON match_group_events FOR EACH ROW EXECUTE FUNCTION reconx_snapshot_child_guard();
CREATE TRIGGER snapshot_membership BEFORE INSERT ON ledger_entries FOR EACH ROW EXECUTE FUNCTION reconx_snapshot_child_guard();

CREATE FUNCTION reconx_ledger_balance() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE journal uuid; tenant uuid; n bigint; difference numeric; ref text;
BEGIN
  journal := CASE WHEN TG_TABLE_NAME = 'ledger_journals' THEN NEW.id ELSE NEW.journal_id END;
  tenant := NEW.tenant_id;
  SELECT transaction_reference INTO ref FROM ledger_journals WHERE id = journal AND tenant_id = tenant;
  SELECT count(*), coalesce(sum(debit_minor::numeric-credit_minor::numeric),0) INTO n, difference FROM ledger_entries WHERE journal_id = journal AND tenant_id = tenant;
  IF n < 2 OR difference <> 0 OR EXISTS (SELECT 1 FROM ledger_entries WHERE journal_id = journal AND tenant_id = tenant AND transaction_reference <> ref) THEN
    RAISE EXCEPTION 'A journal requires at least two balanced lines with consistent references' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
CREATE CONSTRAINT TRIGGER journal_balanced AFTER INSERT ON ledger_journals DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconx_ledger_balance();
CREATE CONSTRAINT TRIGGER entries_balanced AFTER INSERT ON ledger_entries DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconx_ledger_balance();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON raw_events FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON financial_events FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON canonical_payments FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON payment_references FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON event_payment_references FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON settlement_batches FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON settlement_event_allocations FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON payouts FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON payout_allocations FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON ledger_journals FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON ledger_entries FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON reconciliation_runs FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON run_input_events FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON match_groups FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON match_group_events FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON raw_events FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON financial_events FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON canonical_payments FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON payment_references FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON event_payment_references FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON settlement_batches FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON settlement_event_allocations FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON payouts FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON payout_allocations FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON ledger_journals FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON ledger_entries FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON reconciliation_runs FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON run_input_events FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON match_groups FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON match_group_events FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON audit_events FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON providers FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON discrepancies FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON tenants FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation();
CREATE TRIGGER provider_version BEFORE UPDATE OR DELETE ON providers FOR EACH ROW EXECUTE FUNCTION reconx_provider_version_guard();
CREATE TRIGGER discrepancy_evidence BEFORE UPDATE OR DELETE ON discrepancies FOR EACH ROW EXECUTE FUNCTION reconx_discrepancy_guard();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON raw_events FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON financial_events FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON canonical_payments FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON payment_references FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON event_payment_references FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON settlement_batches FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON settlement_event_allocations FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON payouts FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON payout_allocations FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON ledger_journals FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON ledger_entries FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON reconciliation_runs FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON run_input_events FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON match_groups FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON match_group_events FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON providers FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON discrepancies FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
CREATE TRIGGER audit_changes AFTER INSERT OR UPDATE ON tenants FOR EACH ROW EXECUTE FUNCTION reconx_record_audit();
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    # Removing historical protections is safe only on a disposable database.
    op.execute("DROP FUNCTION reconx_ledger_balance() CASCADE")
    op.execute("DROP FUNCTION reconx_snapshot_child_guard() CASCADE")
    op.execute("DROP FUNCTION reconx_validate_allocation() CASCADE")
    op.execute("DROP FUNCTION reconx_validate_event() CASCADE")
    op.execute("DROP FUNCTION reconx_validate_raw() CASCADE")
    op.execute("DROP FUNCTION reconx_record_audit() CASCADE")
    op.execute("DROP FUNCTION reconx_validate_audit() CASCADE")
    op.execute("DROP FUNCTION reconx_audit_json_safe(jsonb) CASCADE")
    op.execute("DROP FUNCTION reconx_discrepancy_guard() CASCADE")
    op.execute("DROP FUNCTION reconx_provider_version_guard() CASCADE")
    op.execute("DROP FUNCTION reconx_reject_mutation() CASCADE")
