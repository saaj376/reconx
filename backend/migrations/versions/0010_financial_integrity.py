"""Financial integrity rules, source coverage, exact verification and auditable history."""
from alembic import op
import sqlalchemy as sa
revision='0010_financial_integrity'
down_revision='0009_matching'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('settlement_batches',sa.Column('raw_event_id',sa.Uuid(),nullable=True))
    op.create_foreign_key(op.f('fk_settlement_batches_tenant_id_raw_event_id_provider_id_raw_events'),'settlement_batches','raw_events',['tenant_id','raw_event_id','provider_id'],['tenant_id','id','provider_id'],ondelete='RESTRICT')
    op.add_column('settlement_batches',sa.Column('chargeback_amount_minor',sa.BigInteger(),nullable=True))
    op.add_column('settlement_batches',sa.Column('chargeback_reversal_amount_minor',sa.BigInteger(),nullable=True))
    op.add_column('settlement_batches',sa.Column('capture_reversal_amount_minor',sa.BigInteger(),nullable=True))
    op.add_column('settlement_batches',sa.Column('refund_reversal_amount_minor',sa.BigInteger(),nullable=True))
    op.add_column('settlement_batches',sa.Column('reserve_amount_minor',sa.BigInteger(),nullable=True))
    op.add_column('settlement_batches',sa.Column('reserve_release_amount_minor',sa.BigInteger(),nullable=True))
    op.add_column('settlement_batches',sa.Column('reserve_adjustment_amount_minor',sa.BigInteger(),nullable=True))
    op.create_check_constraint(op.f('ck_settlement_batches_nonnegative_integrity_components'),'settlement_batches','chargeback_amount_minor >= 0 AND chargeback_reversal_amount_minor >= 0 AND capture_reversal_amount_minor >= 0 AND refund_reversal_amount_minor >= 0 AND reserve_amount_minor >= 0 AND reserve_release_amount_minor >= 0')
    op.drop_constraint(op.f('ck_settlement_event_allocations_component_values'),'settlement_event_allocations',type_='check')
    op.create_check_constraint(op.f('ck_settlement_event_allocations_component_values'),'settlement_event_allocations',"component IN ('gross','fee','tax','refund','adjustment','net','chargeback','chargeback_reversal','capture_reversal','refund_reversal','reserve','reserve_release','reserve_adjustment')")
    op.add_column('payouts',sa.Column('raw_event_id',sa.Uuid(),nullable=True))
    op.add_column('payouts',sa.Column('reversal_of_id',sa.Uuid(),nullable=True))
    op.add_column('payouts',sa.Column('adjustment_amount_minor',sa.BigInteger(),nullable=True))
    op.add_column('payouts',sa.Column('adjustment_reason',sa.String(500),nullable=True))
    op.create_foreign_key(op.f('fk_payouts_tenant_id_raw_event_id_provider_id_raw_events'),'payouts','raw_events',['tenant_id','raw_event_id','provider_id'],['tenant_id','id','provider_id'],ondelete='RESTRICT')
    op.create_foreign_key(op.f('fk_payouts_tenant_id_reversal_of_id_payouts'),'payouts','payouts',['tenant_id','reversal_of_id'],['tenant_id','id'],ondelete='RESTRICT')
    op.create_check_constraint(op.f('ck_payouts_no_self_payout_reversal'),'payouts','reversal_of_id IS NULL OR reversal_of_id <> id')
    op.add_column('ledger_journals',sa.Column('posting_status',sa.String(20),server_default='recorded',nullable=False))
    op.add_column('ledger_journals',sa.Column('reversal_of_id',sa.Uuid(),nullable=True))
    op.create_foreign_key(op.f('fk_ledger_journals_tenant_id_reversal_of_id_ledger_journals'),'ledger_journals','ledger_journals',['tenant_id','reversal_of_id'],['tenant_id','id'],ondelete='RESTRICT')
    op.create_check_constraint(op.f('ck_ledger_journals_posting_status_values'),'ledger_journals',"posting_status IN ('recorded','pending','completed','failed')")
    op.create_check_constraint(op.f('ck_ledger_journals_no_self_journal_reversal'),'ledger_journals','reversal_of_id IS NULL OR reversal_of_id <> id')
    op.add_column('ledger_entries',sa.Column('financial_event_id',sa.Uuid(),nullable=True))
    op.create_foreign_key(op.f('fk_ledger_entries_tenant_id_financial_event_id_financial_events'),'ledger_entries','financial_events',['tenant_id','financial_event_id'],['tenant_id','id'],ondelete='RESTRICT')
    op.execute("""
CREATE TABLE financial_verification_policies (
	name VARCHAR(60) NOT NULL,
	version VARCHAR(40) NOT NULL,
	definition JSONB NOT NULL,
	definition_hash VARCHAR(64) NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_financial_verification_policies PRIMARY KEY (id),
	CONSTRAINT uq_financial_verification_policies_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT uq_financial_verification_policies_tenant_id_name_version UNIQUE (tenant_id, name, version),
	CONSTRAINT fk_financial_verification_policies_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_financial_verification_policies_tenant_created ON financial_verification_policies (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE fee_policies (
	provider_id UUID NOT NULL,
	rule_id VARCHAR(80) NOT NULL,
	version VARCHAR(40) NOT NULL,
	kind VARCHAR(30) NOT NULL,
	currency VARCHAR(3) NOT NULL,
	effective_from TIMESTAMP WITH TIME ZONE NOT NULL,
	effective_to TIMESTAMP WITH TIME ZONE,
	definition JSONB NOT NULL,
	definition_hash VARCHAR(64) NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_fee_policies PRIMARY KEY (id),
	CONSTRAINT uq_fee_policies_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_fee_policies_tenant_id_provider_id_providers FOREIGN KEY(tenant_id, provider_id) REFERENCES providers (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_fee_policies_tenant_id_provider_id_rule_id_version UNIQUE (tenant_id, provider_id, rule_id, version),
	CONSTRAINT ck_fee_policies_fee_effective_range CHECK (effective_to IS NULL OR effective_to > effective_from),
	CONSTRAINT fk_fee_policies_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_fee_policies_tenant_created ON fee_policies (tenant_id, created_at, id)')
    op.execute('CREATE INDEX ix_fee_policy_applicability ON fee_policies (tenant_id, provider_id, currency, kind, effective_from)')
    op.execute("""
CREATE TABLE financial_verification_runs (
	reconciliation_run_id UUID NOT NULL,
	policy_id UUID NOT NULL,
	request_key UUID NOT NULL,
	request_hash VARCHAR(64) NOT NULL,
	snapshot_hash VARCHAR(64) NOT NULL,
	snapshot JSONB NOT NULL,
	scope VARCHAR(20) NOT NULL,
	engine_version VARCHAR(50) NOT NULL,
	rules_version VARCHAR(40) NOT NULL,
	status VARCHAR(20) NOT NULL,
	verification_status VARCHAR(30) NOT NULL,
	actor_id VARCHAR(255) NOT NULL,
	retry_count INTEGER NOT NULL,
	next_retry_at TIMESTAMP WITH TIME ZONE,
	started_at TIMESTAMP WITH TIME ZONE,
	completed_at TIMESTAMP WITH TIME ZONE,
	last_error VARCHAR(100),
	statistics JSONB NOT NULL,
	result_hash VARCHAR(64),
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_financial_verification_runs PRIMARY KEY (id),
	CONSTRAINT uq_financial_verification_runs_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_financial_verification_runs_tenant_id_reconciliation_04cd FOREIGN KEY(tenant_id, reconciliation_run_id) REFERENCES reconciliation_runs (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_financial_verification_runs_tenant_id_policy_id_fina_4149 FOREIGN KEY(tenant_id, policy_id) REFERENCES financial_verification_policies (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_financial_verification_runs_tenant_id_request_key UNIQUE (tenant_id, request_key),
	CONSTRAINT uq_financial_verification_runs_tenant_id_snapshot_hash UNIQUE (tenant_id, snapshot_hash),
	CONSTRAINT uq_financial_verification_runs_tenant_id_id_reconciliat_c5c8 UNIQUE (tenant_id, id, reconciliation_run_id),
	CONSTRAINT ck_financial_verification_runs_scope_values CHECK (scope IN ('reconciliation','settlement','payout','ledger')),
	CONSTRAINT ck_financial_verification_runs_status_values CHECK (status IN ('queued','completed','failed')),
	CONSTRAINT ck_financial_verification_runs_verification_status_values CHECK (verification_status IN ('VERIFIED','VERIFIED_WITH_WARNINGS','FAILED','PARTIALLY_VERIFIED','NOT_VERIFIABLE','PENDING')),
	CONSTRAINT fk_financial_verification_runs_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_financial_verification_queue ON financial_verification_runs (status, next_retry_at, created_at)')
    op.execute('CREATE INDEX ix_financial_verification_reconciliation ON financial_verification_runs (tenant_id, reconciliation_run_id, scope, created_at)')
    op.execute('CREATE INDEX ix_financial_verification_runs_tenant_created ON financial_verification_runs (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE financial_verification_results (
	verification_run_id UUID NOT NULL,
	reconciliation_run_id UUID NOT NULL,
	ordinal INTEGER NOT NULL,
	rule_id VARCHAR(100) NOT NULL,
	rule_version VARCHAR(40) NOT NULL,
	category VARCHAR(40) NOT NULL,
	status VARCHAR(30) NOT NULL,
	code VARCHAR(60) NOT NULL,
	severity VARCHAR(20) NOT NULL,
	explanation VARCHAR(2000) NOT NULL,
	expected_amount NUMERIC,
	observed_amount NUMERIC,
	difference NUMERIC,
	amount_unit VARCHAR(10) NOT NULL,
	currency VARCHAR(3),
	currency_exponent INTEGER,
	financial_event_ids JSONB NOT NULL,
	settlement_id UUID,
	payout_id UUID,
	journal_id UUID,
	evidence JSONB NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_financial_verification_results PRIMARY KEY (id),
	CONSTRAINT uq_financial_verification_results_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_financial_verification_results_tenant_id_verificatio_ce18 FOREIGN KEY(tenant_id, verification_run_id, reconciliation_run_id) REFERENCES financial_verification_runs (tenant_id, id, reconciliation_run_id) ON DELETE RESTRICT,
	CONSTRAINT fk_financial_verification_results_tenant_id_settlement__7123 FOREIGN KEY(tenant_id, settlement_id) REFERENCES settlement_batches (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_financial_verification_results_tenant_id_payout_id_payouts FOREIGN KEY(tenant_id, payout_id) REFERENCES payouts (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_financial_verification_results_tenant_id_journal_id__1971 FOREIGN KEY(tenant_id, journal_id) REFERENCES ledger_journals (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_financial_verification_results_tenant_id_verificatio_d120 UNIQUE (tenant_id, verification_run_id, ordinal),
	CONSTRAINT uq_financial_verification_results_tenant_id_id_verifica_5cfe UNIQUE (tenant_id, id, verification_run_id),
	CONSTRAINT ck_financial_verification_results_status_values CHECK (status IN ('VERIFIED','VERIFIED_WITH_WARNINGS','FAILED','PARTIALLY_VERIFIED','NOT_VERIFIABLE','PENDING','SKIPPED')),
	CONSTRAINT ck_financial_verification_results_positive_financial_ch_9906 CHECK (ordinal > 0),
	CONSTRAINT ck_financial_verification_results_finite_verification_amounts CHECK ((expected_amount IS NULL OR expected_amount NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric)) AND (observed_amount IS NULL OR observed_amount NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric)) AND (difference IS NULL OR difference NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric))),
	CONSTRAINT fk_financial_verification_results_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_financial_results_rule_status ON financial_verification_results (tenant_id, rule_id, status)')
    op.execute('CREATE INDEX ix_financial_verification_results_tenant_created ON financial_verification_results (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE financial_discrepancy_evidence (
	verification_run_id UUID NOT NULL,
	result_id UUID NOT NULL,
	discrepancy_id UUID NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_financial_discrepancy_evidence PRIMARY KEY (id),
	CONSTRAINT uq_financial_discrepancy_evidence_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_financial_discrepancy_evidence_tenant_id_result_id_v_d613 FOREIGN KEY(tenant_id, result_id, verification_run_id) REFERENCES financial_verification_results (tenant_id, id, verification_run_id) ON DELETE RESTRICT,
	CONSTRAINT fk_financial_discrepancy_evidence_tenant_id_discrepancy_2550 FOREIGN KEY(tenant_id, discrepancy_id) REFERENCES discrepancies (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_financial_discrepancy_evidence_tenant_id_result_id UNIQUE (tenant_id, result_id),
	CONSTRAINT fk_financial_discrepancy_evidence_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_financial_discrepancy_evidence_tenant_created ON financial_discrepancy_evidence (tenant_id, created_at, id)')
    for table in ['financial_verification_policies','fee_policies','financial_verification_results','financial_discrepancy_evidence']:
        op.execute(f'CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation()')
        op.execute(f'CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON {table} FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation()')
    op.execute("""
CREATE FUNCTION reconx_financial_verification_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' OR (to_jsonb(NEW)-ARRAY['status','verification_status','retry_count','next_retry_at','started_at','completed_at','last_error','statistics','result_hash']) IS DISTINCT FROM
 (to_jsonb(OLD)-ARRAY['status','verification_status','retry_count','next_retry_at','started_at','completed_at','last_error','statistics','result_hash']) THEN
  RAISE EXCEPTION 'Financial verification inputs and source snapshots are immutable' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER financial_verification_input_guard BEFORE UPDATE OR DELETE ON financial_verification_runs FOR EACH ROW EXECUTE FUNCTION reconx_financial_verification_guard();
CREATE FUNCTION reconx_financial_source_links() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='payouts' THEN
  IF NEW.reversal_of_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM payouts p WHERE p.tenant_id=NEW.tenant_id AND p.id=NEW.reversal_of_id AND p.provider_id=NEW.provider_id AND p.currency=NEW.currency AND p.currency_exponent=NEW.currency_exponent) THEN
   RAISE EXCEPTION 'Payout reversal must preserve provider and currency context' USING ERRCODE='23514'; END IF;
 ELSIF TG_TABLE_NAME='ledger_entries' THEN
  IF NEW.financial_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM financial_events e WHERE e.tenant_id=NEW.tenant_id AND e.id=NEW.financial_event_id AND e.currency=NEW.currency AND e.currency_exponent=NEW.currency_exponent AND (NEW.raw_event_id IS NULL OR NEW.raw_event_id=e.raw_event_id)) THEN
   RAISE EXCEPTION 'Ledger financial source must preserve currency and raw evidence' USING ERRCODE='23514'; END IF;
 ELSIF TG_TABLE_NAME='ledger_journals' THEN
  IF NEW.reversal_of_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM ledger_journals j WHERE j.tenant_id=NEW.tenant_id AND j.id=NEW.reversal_of_id AND j.currency=NEW.currency AND j.currency_exponent=NEW.currency_exponent) THEN
   RAISE EXCEPTION 'Journal reversal must preserve currency' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER financial_payout_source BEFORE INSERT ON payouts FOR EACH ROW EXECUTE FUNCTION reconx_financial_source_links();
CREATE TRIGGER financial_ledger_source BEFORE INSERT ON ledger_entries FOR EACH ROW EXECUTE FUNCTION reconx_financial_source_links();
CREATE TRIGGER financial_journal_source BEFORE INSERT ON ledger_journals FOR EACH ROW EXECUTE FUNCTION reconx_financial_source_links();
""")

def downgrade():
    op.execute('DROP FUNCTION reconx_financial_source_links() CASCADE')
    op.execute('DROP FUNCTION reconx_financial_verification_guard() CASCADE')
    op.drop_table('financial_discrepancy_evidence')
    op.drop_table('financial_verification_results')
    op.drop_table('financial_verification_runs')
    op.drop_table('fee_policies')
    op.drop_table('financial_verification_policies')
    op.drop_constraint(op.f('fk_ledger_entries_tenant_id_financial_event_id_financial_events'),'ledger_entries',type_='foreignkey')
    op.drop_column('ledger_entries','financial_event_id')
    op.drop_constraint(op.f('fk_ledger_journals_tenant_id_reversal_of_id_ledger_journals'),'ledger_journals',type_='foreignkey')
    op.drop_constraint(op.f('ck_ledger_journals_no_self_journal_reversal'),'ledger_journals',type_='check')
    op.drop_constraint(op.f('ck_ledger_journals_posting_status_values'),'ledger_journals',type_='check')
    op.drop_column('ledger_journals','reversal_of_id')
    op.drop_column('ledger_journals','posting_status')
    op.drop_constraint(op.f('fk_payouts_tenant_id_raw_event_id_provider_id_raw_events'),'payouts',type_='foreignkey')
    op.drop_constraint(op.f('fk_payouts_tenant_id_reversal_of_id_payouts'),'payouts',type_='foreignkey')
    op.drop_constraint(op.f('ck_payouts_no_self_payout_reversal'),'payouts',type_='check')
    for name in ['raw_event_id','reversal_of_id','adjustment_amount_minor','adjustment_reason']: op.drop_column('payouts',name)
    op.drop_constraint(op.f('ck_settlement_event_allocations_component_values'),'settlement_event_allocations',type_='check')
    op.create_check_constraint(op.f('ck_settlement_event_allocations_component_values'),'settlement_event_allocations',"component IN ('gross','fee','tax','refund','adjustment','net')")
    op.drop_constraint(op.f('fk_settlement_batches_tenant_id_raw_event_id_provider_id_raw_events'),'settlement_batches',type_='foreignkey')
    op.drop_constraint(op.f('ck_settlement_batches_nonnegative_integrity_components'),'settlement_batches',type_='check')
    op.drop_column('settlement_batches','raw_event_id')
    op.drop_column('settlement_batches','chargeback_amount_minor')
    op.drop_column('settlement_batches','chargeback_reversal_amount_minor')
    op.drop_column('settlement_batches','capture_reversal_amount_minor')
    op.drop_column('settlement_batches','refund_reversal_amount_minor')
    op.drop_column('settlement_batches','reserve_amount_minor')
    op.drop_column('settlement_batches','reserve_release_amount_minor')
    op.drop_column('settlement_batches','reserve_adjustment_amount_minor')
