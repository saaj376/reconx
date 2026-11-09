"""Make heterogeneous audit triggers and snapshot membership guards transaction-safe."""

from alembic import op
import sqlalchemy as sa

revision = "0004_snapshot_guards"
down_revision = "0003_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("ledger_journals", "reconciliation_runs", "match_groups"):
        op.add_column(
            table,
            sa.Column(
                "write_transaction_id",
                sa.BigInteger(),
                server_default=sa.text("txid_current()"),
                nullable=False,
            ),
        )
    op.execute("""
CREATE OR REPLACE FUNCTION reconx_record_audit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE tenant uuid; before_value jsonb; financial uuid;
BEGIN
  tenant := CASE WHEN TG_TABLE_NAME = 'tenants' THEN NEW.id ELSE (to_jsonb(NEW)->>'tenant_id')::uuid END;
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
CREATE OR REPLACE FUNCTION reconx_snapshot_child_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_xid bigint;
BEGIN
  IF TG_TABLE_NAME = 'run_input_events' THEN
    SELECT write_transaction_id INTO parent_xid FROM reconciliation_runs WHERE tenant_id = NEW.tenant_id AND id = NEW.reconciliation_run_id;
  ELSIF TG_TABLE_NAME = 'match_group_events' THEN
    SELECT write_transaction_id INTO parent_xid FROM match_groups WHERE tenant_id = NEW.tenant_id AND id = NEW.match_group_id;
  ELSE
    SELECT write_transaction_id INTO parent_xid FROM ledger_journals WHERE tenant_id = NEW.tenant_id AND id = NEW.journal_id;
  END IF;
  IF parent_xid IS DISTINCT FROM txid_current() THEN
    RAISE EXCEPTION 'Snapshot children must be inserted with their parent transaction' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION reconx_ledger_balance() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE journal uuid; tenant uuid; n bigint; difference numeric; ref text;
BEGIN
  journal := CASE WHEN TG_TABLE_NAME = 'ledger_journals' THEN NEW.id ELSE (to_jsonb(NEW)->>'journal_id')::uuid END;
  tenant := NEW.tenant_id;
  SELECT transaction_reference INTO ref FROM ledger_journals WHERE id = journal AND tenant_id = tenant;
  SELECT count(*), coalesce(sum(debit_minor::numeric-credit_minor::numeric),0) INTO n, difference FROM ledger_entries WHERE journal_id = journal AND tenant_id = tenant;
  IF n < 2 OR difference <> 0 OR EXISTS (SELECT 1 FROM ledger_entries WHERE journal_id = journal AND tenant_id = tenant AND transaction_reference <> ref) THEN
    RAISE EXCEPTION 'A journal requires at least two balanced lines with consistent references' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION reconx_match_currency() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM match_group_events WHERE tenant_id = NEW.tenant_id AND match_group_id = NEW.match_group_id AND (currency <> NEW.currency OR currency_exponent <> NEW.currency_exponent)) THEN
    RAISE EXCEPTION 'A match group cannot mix currencies or exponents without explicit FX modeling' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER match_currency BEFORE INSERT ON match_group_events FOR EACH ROW EXECUTE FUNCTION reconx_match_currency();
""")


def downgrade() -> None:
    op.execute("DROP FUNCTION reconx_match_currency() CASCADE")
    # The prior snapshot trigger reads xmin; restore it before dropping transaction identity.
    op.execute("""
CREATE OR REPLACE FUNCTION reconx_snapshot_child_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
""")
    for table in ("ledger_journals", "reconciliation_runs", "match_groups"):
        op.drop_column(table, "write_transaction_id")
