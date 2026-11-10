"""Deterministic reconciliation execution, evidence, conservation and auditable review."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision='0009_matching'
down_revision='0008_normalization_guards'
branch_labels=None
depends_on=None

def upgrade():
    for name,length in [('deduplication_key',64),('discrepancy_type',50),('rule_id',100),('rule_version',40)]:
        op.add_column('discrepancies',sa.Column(name,sa.String(length),nullable=True))
    op.add_column('discrepancies',sa.Column('evidence',postgresql.JSONB(),server_default=sa.text("'{}'::jsonb"),nullable=False))
    op.create_unique_constraint(op.f('uq_discrepancies_tenant_id_deduplication_key'),'discrepancies',['tenant_id','deduplication_key'])
    op.execute("""
CREATE TABLE matching_policy_versions (
	name VARCHAR(60) NOT NULL,
	version VARCHAR(40) NOT NULL,
	allocation_scope VARCHAR(80) NOT NULL,
	definition JSONB NOT NULL,
	definition_hash VARCHAR(64) NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_matching_policy_versions PRIMARY KEY (id),
	CONSTRAINT uq_matching_policy_versions_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT uq_matching_policy_versions_tenant_id_name_version UNIQUE (tenant_id, name, version),
	CONSTRAINT fk_matching_policy_versions_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_matching_policy_versions_tenant_created ON matching_policy_versions (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE reconciliation_executions (
	reconciliation_run_id UUID NOT NULL,
	policy_id UUID NOT NULL,
	request_key UUID NOT NULL,
	request_hash VARCHAR(64) NOT NULL,
	snapshot_hash VARCHAR(64) NOT NULL,
	allocation_scope VARCHAR(80) NOT NULL,
	status VARCHAR(20) NOT NULL,
	retry_count INTEGER NOT NULL,
	next_retry_at TIMESTAMP WITH TIME ZONE,
	started_at TIMESTAMP WITH TIME ZONE,
	completed_at TIMESTAMP WITH TIME ZONE,
	actor_id VARCHAR(255) NOT NULL,
	statistics JSONB NOT NULL,
	result_hash VARCHAR(64),
	last_error VARCHAR(100),
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_reconciliation_executions PRIMARY KEY (id),
	CONSTRAINT uq_reconciliation_executions_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_reconciliation_executions_tenant_id_reconciliation_r_45e7 FOREIGN KEY(tenant_id, reconciliation_run_id) REFERENCES reconciliation_runs (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_reconciliation_executions_tenant_id_policy_id_matchi_b3b4 FOREIGN KEY(tenant_id, policy_id) REFERENCES matching_policy_versions (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_reconciliation_executions_tenant_id_reconciliation_run_id UNIQUE (tenant_id, reconciliation_run_id),
	CONSTRAINT uq_reconciliation_executions_tenant_id_request_key UNIQUE (tenant_id, request_key),
	CONSTRAINT uq_reconciliation_executions_tenant_id_snapshot_hash UNIQUE (tenant_id, snapshot_hash),
	CONSTRAINT uq_reconciliation_executions_tenant_id_request_hash UNIQUE (tenant_id, request_hash),
	CONSTRAINT ck_reconciliation_executions_status_values CHECK (status IN ('recorded','queued','completed','failed')),
	CONSTRAINT fk_reconciliation_executions_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_reconciliation_execution_queue ON reconciliation_executions (status, next_retry_at, created_at)')
    op.execute('CREATE INDEX ix_reconciliation_executions_tenant_created ON reconciliation_executions (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE match_candidates (
	reconciliation_run_id UUID NOT NULL,
	source_event_ids JSONB NOT NULL,
	target_event_ids JSONB NOT NULL,
	strategy VARCHAR(40) NOT NULL,
	rule_id VARCHAR(100) NOT NULL,
	rule_version VARCHAR(40) NOT NULL,
	decision VARCHAR(30) NOT NULL,
	eligible BOOLEAN NOT NULL,
	evidence JSONB NOT NULL,
	allocation_plan JSONB NOT NULL,
	fingerprint VARCHAR(64) NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_match_candidates PRIMARY KEY (id),
	CONSTRAINT uq_match_candidates_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_match_candidates_tenant_id_reconciliation_run_id_rec_0551 FOREIGN KEY(tenant_id, reconciliation_run_id) REFERENCES reconciliation_runs (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_match_candidates_tenant_id_id_reconciliation_run_id UNIQUE (tenant_id, id, reconciliation_run_id),
	CONSTRAINT uq_match_candidates_tenant_id_reconciliation_run_id_fingerprint UNIQUE (tenant_id, reconciliation_run_id, fingerprint),
	CONSTRAINT ck_match_candidates_decision_values CHECK (decision IN ('accepted','ambiguous','conflict','pending_review')),
	CONSTRAINT fk_match_candidates_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_match_candidates_tenant_created ON match_candidates (tenant_id, created_at, id)')
    op.execute('CREATE INDEX ix_matching_candidates_review ON match_candidates (tenant_id, decision)')
    op.execute("""
CREATE TABLE reconciliation_results (
	reconciliation_run_id UUID NOT NULL,
	financial_event_id UUID NOT NULL,
	side VARCHAR(10) NOT NULL,
	classification VARCHAR(30) NOT NULL,
	eligible_minor BIGINT NOT NULL,
	allocated_minor BIGINT NOT NULL,
	remaining_minor BIGINT NOT NULL,
	reason VARCHAR(100) NOT NULL,
	evidence JSONB NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_reconciliation_results PRIMARY KEY (id),
	CONSTRAINT uq_reconciliation_results_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_reconciliation_results_tenant_id_reconciliation_run__7ca1 FOREIGN KEY(tenant_id, reconciliation_run_id) REFERENCES reconciliation_runs (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_reconciliation_results_tenant_id_financial_event_id__d34e FOREIGN KEY(tenant_id, financial_event_id) REFERENCES financial_events (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_reconciliation_results_tenant_id_reconciliation_run__e2e2 FOREIGN KEY(tenant_id, reconciliation_run_id, financial_event_id) REFERENCES run_input_events (tenant_id, reconciliation_run_id, financial_event_id) ON DELETE RESTRICT,
	CONSTRAINT uq_reconciliation_results_tenant_id_reconciliation_run__5361 UNIQUE (tenant_id, reconciliation_run_id, financial_event_id),
	CONSTRAINT ck_reconciliation_results_classification_values CHECK (classification IN ('matched','partially_matched','unmatched','ambiguous','conflict','pending_review','excluded')),
	CONSTRAINT ck_reconciliation_results_side_values CHECK (side IN ('left','right')),
	CONSTRAINT ck_reconciliation_results_result_conservation CHECK (eligible_minor >= 0 AND allocated_minor >= 0 AND remaining_minor >= 0 AND allocated_minor + remaining_minor = eligible_minor),
	CONSTRAINT fk_reconciliation_results_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_reconciliation_result_classification ON reconciliation_results (tenant_id, classification)')
    op.execute('CREATE INDEX ix_reconciliation_results_tenant_created ON reconciliation_results (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE match_allocations (
	reconciliation_run_id UUID NOT NULL,
	match_group_id UUID NOT NULL,
	candidate_id UUID NOT NULL,
	source_event_id UUID NOT NULL,
	target_event_id UUID NOT NULL,
	allocation_scope VARCHAR(80) NOT NULL,
	allocated_amount_minor BIGINT NOT NULL,
	currency VARCHAR(3) NOT NULL,
	currency_exponent INTEGER NOT NULL,
	allocation_type VARCHAR(40) NOT NULL,
	evidence JSONB NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_match_allocations PRIMARY KEY (id),
	CONSTRAINT uq_match_allocations_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT ck_match_allocations_currency_code CHECK (currency ~ '^[A-Z]{3}$'),
	CONSTRAINT ck_match_allocations_currency_exponent_range CHECK (currency_exponent BETWEEN 0 AND 18),
	CONSTRAINT fk_match_allocations_tenant_id_match_group_id_reconcili_a748 FOREIGN KEY(tenant_id, match_group_id, reconciliation_run_id) REFERENCES match_groups (tenant_id, id, reconciliation_run_id) ON DELETE RESTRICT,
	CONSTRAINT fk_match_allocations_tenant_id_candidate_id_reconciliat_f56d FOREIGN KEY(tenant_id, candidate_id, reconciliation_run_id) REFERENCES match_candidates (tenant_id, id, reconciliation_run_id) ON DELETE RESTRICT,
	CONSTRAINT fk_match_allocations_tenant_id_source_event_id_currency_cbbe FOREIGN KEY(tenant_id, source_event_id, currency, currency_exponent) REFERENCES financial_events (tenant_id, id, currency, currency_exponent) ON DELETE RESTRICT,
	CONSTRAINT fk_match_allocations_tenant_id_target_event_id_currency_a9d8 FOREIGN KEY(tenant_id, target_event_id, currency, currency_exponent) REFERENCES financial_events (tenant_id, id, currency, currency_exponent) ON DELETE RESTRICT,
	CONSTRAINT uq_match_allocations_tenant_id_candidate_id_source_even_18e1 UNIQUE (tenant_id, candidate_id, source_event_id, target_event_id),
	CONSTRAINT ck_match_allocations_matching_positive_allocation CHECK (allocated_amount_minor > 0 AND source_event_id <> target_event_id),
	CONSTRAINT fk_match_allocations_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_match_allocations_source ON match_allocations (tenant_id, allocation_scope, source_event_id)')
    op.execute('CREATE INDEX ix_match_allocations_target ON match_allocations (tenant_id, allocation_scope, target_event_id)')
    op.execute('CREATE INDEX ix_match_allocations_tenant_created ON match_allocations (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE matching_review_decisions (
	candidate_id UUID NOT NULL,
	request_key UUID NOT NULL,
	actor_id VARCHAR(255) NOT NULL,
	decision_number INTEGER NOT NULL,
	action VARCHAR(20) NOT NULL,
	comments VARCHAR(1000) NOT NULL,
	match_group_id UUID,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_matching_review_decisions PRIMARY KEY (id),
	CONSTRAINT uq_matching_review_decisions_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_matching_review_decisions_tenant_id_candidate_id_mat_790d FOREIGN KEY(tenant_id, candidate_id) REFERENCES match_candidates (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_matching_review_decisions_tenant_id_match_group_id_m_3322 FOREIGN KEY(tenant_id, match_group_id) REFERENCES match_groups (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_matching_review_decisions_tenant_id_candidate_id_request_key UNIQUE (tenant_id, candidate_id, request_key),
	CONSTRAINT uq_matching_review_decisions_tenant_id_candidate_id_dec_2f0a UNIQUE (tenant_id, candidate_id, decision_number),
	CONSTRAINT ck_matching_review_decisions_action_values CHECK (action IN ('accept','reject','defer')),
	CONSTRAINT ck_matching_review_decisions_review_accept_group CHECK ((action = 'accept') = (match_group_id IS NOT NULL)),
	CONSTRAINT fk_matching_review_decisions_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_matching_review_candidate ON matching_review_decisions (tenant_id, candidate_id, created_at)')
    op.execute('CREATE INDEX ix_matching_review_decisions_tenant_created ON matching_review_decisions (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE reconciliation_issue_occurrences (
	discrepancy_id UUID NOT NULL,
	reconciliation_run_id UUID NOT NULL,
	evidence JSONB NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_reconciliation_issue_occurrences PRIMARY KEY (id),
	CONSTRAINT uq_reconciliation_issue_occurrences_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_reconciliation_issue_occurrences_tenant_id_discrepan_b92b FOREIGN KEY(tenant_id, discrepancy_id) REFERENCES discrepancies (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_reconciliation_issue_occurrences_tenant_id_reconcili_3a29 FOREIGN KEY(tenant_id, reconciliation_run_id) REFERENCES reconciliation_runs (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_reconciliation_issue_occurrences_tenant_id_discrepan_9c67 UNIQUE (tenant_id, discrepancy_id, reconciliation_run_id),
	CONSTRAINT fk_reconciliation_issue_occurrences_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_reconciliation_issue_occurrences_tenant_created ON reconciliation_issue_occurrences (tenant_id, created_at, id)')
    for table in ['matching_policy_versions','match_candidates','reconciliation_results','match_allocations','matching_review_decisions','reconciliation_issue_occurrences']:
        op.execute(f'CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation()')
        op.execute(f'CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON {table} FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation()')
    op.execute("""
CREATE FUNCTION reconx_execution_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR (to_jsonb(NEW) - ARRAY['status','retry_count','next_retry_at','started_at','completed_at','statistics','result_hash','last_error']) IS DISTINCT FROM
 (to_jsonb(OLD) - ARRAY['status','retry_count','next_retry_at','started_at','completed_at','statistics','result_hash','last_error']) THEN
  RAISE EXCEPTION 'Reconciliation execution inputs are immutable' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER execution_input_guard BEFORE UPDATE OR DELETE ON reconciliation_executions FOR EACH ROW EXECUTE FUNCTION reconx_execution_guard();
CREATE FUNCTION reconx_candidate_members() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE event_id text; side_name text;
BEGIN
 IF jsonb_array_length(NEW.source_event_ids)=0 OR jsonb_array_length(NEW.target_event_ids)=0 THEN
  RAISE EXCEPTION 'Candidate requires both sides' USING ERRCODE = '23514'; END IF;
 FOR side_name IN SELECT unnest(ARRAY['left','right']) LOOP
  FOR event_id IN SELECT jsonb_array_elements_text(CASE WHEN side_name='left' THEN NEW.source_event_ids ELSE NEW.target_event_ids END) LOOP
   IF NOT EXISTS (SELECT 1 FROM reconciliation_runs r JOIN run_input_events i ON i.tenant_id=r.tenant_id AND i.reconciliation_run_id=r.id
     WHERE r.id=NEW.reconciliation_run_id AND r.tenant_id=NEW.tenant_id AND i.financial_event_id=event_id::uuid
     AND EXISTS (SELECT 1 FROM jsonb_array_elements(r.input_snapshot->'records') v WHERE v->>'id'=event_id AND v->>'side'=side_name)) THEN
    RAISE EXCEPTION 'Candidate member must belong to the scoped run dataset' USING ERRCODE='23514';
   END IF;
  END LOOP;
 END LOOP;
 RETURN NEW;
END $$;
CREATE TRIGGER candidate_members BEFORE INSERT ON match_candidates FOR EACH ROW EXECUTE FUNCTION reconx_candidate_members();
CREATE FUNCTION reconx_match_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE source financial_events; target financial_events; used numeric; policy jsonb; proposed match_candidates;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE EXCEPTION 'Allocation writes require READ COMMITTED isolation' USING ERRCODE='23514'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(NEW.tenant_id::text,73915005));
 PERFORM id FROM financial_events WHERE tenant_id=NEW.tenant_id AND id IN (NEW.source_event_id,NEW.target_event_id) ORDER BY id FOR UPDATE;
 SELECT * INTO source FROM financial_events WHERE tenant_id=NEW.tenant_id AND id=NEW.source_event_id;
 SELECT * INTO target FROM financial_events WHERE tenant_id=NEW.tenant_id AND id=NEW.target_event_id;
 SELECT p.definition INTO policy FROM reconciliation_executions e JOIN matching_policy_versions p ON p.id=e.policy_id AND p.tenant_id=e.tenant_id
  WHERE e.tenant_id=NEW.tenant_id AND e.reconciliation_run_id=NEW.reconciliation_run_id AND e.allocation_scope=NEW.allocation_scope;
 IF policy IS NULL OR policy->>'allocation_scope'<>NEW.allocation_scope THEN RAISE EXCEPTION 'Allocation scope must match the pinned policy' USING ERRCODE='23514'; END IF;
 IF source.validation_status<>'valid' OR target.validation_status<>'valid' OR source.lifecycle_status IN ('recorded','pending','processing','unknown','failed','cancelled') OR target.lifecycle_status IN ('recorded','pending','processing','unknown','failed','cancelled') OR sign(source.amount_minor::numeric)<>sign(target.amount_minor::numeric) THEN
  RAISE EXCEPTION 'Ineligible financial lifecycle or amount direction' USING ERRCODE='23514'; END IF;
 IF source.event_type<>target.event_type AND NOT (policy->'allowed_event_pairs' @> jsonb_build_array(jsonb_build_array(source.event_type,target.event_type))) THEN
  RAISE EXCEPTION 'Event types are incompatible with the pinned policy' USING ERRCODE='23514'; END IF;
 SELECT * INTO proposed FROM match_candidates WHERE tenant_id=NEW.tenant_id AND id=NEW.candidate_id AND reconciliation_run_id=NEW.reconciliation_run_id;
 IF NOT proposed.eligible OR NOT proposed.allocation_plan @> jsonb_build_array(jsonb_build_object('source_id',NEW.source_event_id::text,'target_id',NEW.target_event_id::text,'amount_minor',NEW.allocated_amount_minor)) THEN
  RAISE EXCEPTION 'Allocation must implement an eligible frozen candidate plan' USING ERRCODE='23514'; END IF;
 IF NOT EXISTS(SELECT 1 FROM match_group_events WHERE tenant_id=NEW.tenant_id AND match_group_id=NEW.match_group_id AND financial_event_id=NEW.source_event_id AND side='left') OR
 NOT EXISTS(SELECT 1 FROM match_group_events WHERE tenant_id=NEW.tenant_id AND match_group_id=NEW.match_group_id AND financial_event_id=NEW.target_event_id AND side='right') THEN
  RAISE EXCEPTION 'Allocation endpoints must have explicit group membership' USING ERRCODE='23514'; END IF;
 SELECT coalesce(sum(allocated_amount_minor::numeric),0) INTO used FROM match_allocations WHERE tenant_id=NEW.tenant_id AND (source_event_id=NEW.source_event_id OR target_event_id=NEW.source_event_id);
 IF source.amount_minor IS NULL OR used+NEW.allocated_amount_minor>abs(source.amount_minor::numeric) THEN RAISE EXCEPTION 'Source allocation exceeds remaining capacity' USING ERRCODE='23514'; END IF;
 SELECT coalesce(sum(allocated_amount_minor::numeric),0) INTO used FROM match_allocations WHERE tenant_id=NEW.tenant_id AND (source_event_id=NEW.target_event_id OR target_event_id=NEW.target_event_id);
 IF target.amount_minor IS NULL OR used+NEW.allocated_amount_minor>abs(target.amount_minor::numeric) THEN RAISE EXCEPTION 'Target allocation exceeds remaining capacity' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER matching_allocation_guard BEFORE INSERT ON match_allocations FOR EACH ROW EXECUTE FUNCTION reconx_match_allocation_guard();
CREATE FUNCTION reconx_match_conservation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS (SELECT 1 FROM match_group_events m WHERE m.tenant_id=NEW.tenant_id AND m.match_group_id=NEW.match_group_id AND
   m.allocated_amount_minor <> (SELECT coalesce(sum(a.allocated_amount_minor::numeric),0) FROM match_allocations a WHERE a.tenant_id=m.tenant_id AND a.match_group_id=m.match_group_id AND ((m.side='left' AND a.source_event_id=m.financial_event_id) OR (m.side='right' AND a.target_event_id=m.financial_event_id)))) THEN
  RAISE EXCEPTION 'Pair allocations must conserve every group member amount' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER matching_conservation AFTER INSERT ON match_allocations DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconx_match_conservation();
""")

def downgrade():
    op.execute('DROP FUNCTION reconx_match_conservation() CASCADE')
    op.execute('DROP FUNCTION reconx_match_allocation_guard() CASCADE')
    op.execute('DROP FUNCTION reconx_candidate_members() CASCADE')
    op.execute('DROP FUNCTION reconx_execution_guard() CASCADE')
    op.drop_table('reconciliation_issue_occurrences')
    op.drop_table('matching_review_decisions')
    op.drop_table('match_allocations')
    op.drop_table('reconciliation_results')
    op.drop_table('match_candidates')
    op.drop_table('reconciliation_executions')
    op.drop_table('matching_policy_versions')
    op.drop_constraint(op.f('uq_discrepancies_tenant_id_deduplication_key'),'discrepancies',type_='unique')
    op.drop_column('discrepancies','deduplication_key')
    op.drop_column('discrepancies','discrepancy_type')
    op.drop_column('discrepancies','rule_id')
    op.drop_column('discrepancies','rule_version')
    op.drop_column('discrepancies','evidence')
