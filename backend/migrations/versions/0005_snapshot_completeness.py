"""Finalize immutable input manifests and explicit allocation isolation semantics."""

from alembic import op

revision = "0005_snapshot_completeness"
down_revision = "0004_snapshot_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE FUNCTION reconx_snapshot_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.write_transaction_id := txid_current();
  RETURN NEW;
END $$;
CREATE FUNCTION reconx_allocation_isolation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF current_setting('transaction_isolation') <> 'read committed' THEN
    RAISE EXCEPTION 'Allocation writes require READ COMMITTED isolation' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION reconx_snapshot_complete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_TABLE_NAME = 'reconciliation_runs' THEN
    IF NOT EXISTS (SELECT 1 FROM run_input_events WHERE tenant_id = NEW.tenant_id AND reconciliation_run_id = NEW.id) THEN
      RAISE EXCEPTION 'Run requires an explicit input manifest' USING ERRCODE = '23514';
    END IF;
  ELSE
    IF NOT EXISTS (SELECT 1 FROM match_group_events WHERE tenant_id = NEW.tenant_id AND match_group_id = NEW.id) THEN
      RAISE EXCEPTION 'Match group requires explicit members' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM reconciliation_runs WHERE tenant_id = NEW.tenant_id AND id = NEW.reconciliation_run_id AND policy_version = NEW.matching_policy_version) THEN
      RAISE EXCEPTION 'Match group and run policy versions disagree' USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NEW;
END $$;
""")
    for table in ("ledger_journals", "reconciliation_runs", "match_groups"):
        op.execute(
            f"CREATE TRIGGER snapshot_identity BEFORE INSERT ON {table} FOR EACH ROW EXECUTE FUNCTION reconx_snapshot_identity()"
        )
    for table in (
        "payout_allocations",
        "settlement_event_allocations",
        "match_group_events",
    ):
        op.execute(
            f"CREATE TRIGGER allocation_isolation BEFORE INSERT ON {table} FOR EACH ROW EXECUTE FUNCTION reconx_allocation_isolation()"
        )
    for table in ("reconciliation_runs", "match_groups"):
        op.execute(
            f"CREATE CONSTRAINT TRIGGER snapshot_complete AFTER INSERT ON {table} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconx_snapshot_complete()"
        )


def downgrade() -> None:
    for function in (
        "reconx_snapshot_complete",
        "reconx_allocation_isolation",
        "reconx_snapshot_identity",
    ):
        op.execute(f"DROP FUNCTION {function}() CASCADE")
