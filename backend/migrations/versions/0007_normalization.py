"""Stage 4 normalization, validation and quarantine history; preserve all prior evidence."""
from alembic import op
revision = '0007_normalization'
down_revision = '0006_ingestion'
branch_labels = None
depends_on = None

def upgrade():
    op.drop_constraint(op.f('ck_financial_events_lifecycle_status_values'), 'financial_events', type_='check')
    op.create_check_constraint(op.f('ck_financial_events_lifecycle_status_values'), 'financial_events', "lifecycle_status IN ('recorded','pending','completed','failed','reversed','processing','authorized','captured','cancelled','partially_refunded','refunded','disputed','unknown')")
    op.execute("""
CREATE TABLE provider_mapping_versions (
	provider_id UUID NOT NULL,
	adapter VARCHAR(100) NOT NULL,
	mapping_version VARCHAR(50) NOT NULL,
	schema_version VARCHAR(100) NOT NULL,
	definition JSONB NOT NULL,
	definition_hash VARCHAR(64) NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_provider_mapping_versions PRIMARY KEY (id),
	CONSTRAINT uq_provider_mapping_versions_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_provider_mapping_versions_tenant_id_provider_id_providers FOREIGN KEY(tenant_id, provider_id) REFERENCES providers (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_provider_mapping_versions_tenant_id_id_provider_id UNIQUE (tenant_id, id, provider_id),
	CONSTRAINT uq_provider_mapping_versions_tenant_id_provider_id_adap_f6dc UNIQUE (tenant_id, provider_id, adapter, mapping_version, schema_version),
	CONSTRAINT fk_provider_mapping_versions_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_provider_mapping_versions_tenant_created ON provider_mapping_versions (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE currency_metadata (
	code VARCHAR(3) NOT NULL,
	exponent INTEGER NOT NULL,
	version VARCHAR(50) NOT NULL,
	source TEXT NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	CONSTRAINT pk_currency_metadata PRIMARY KEY (id),
	CONSTRAINT uq_currency_metadata_code_version UNIQUE (code, version),
	CONSTRAINT ck_currency_metadata_currency_metadata_exponent CHECK (exponent BETWEEN 0 AND 18)
)

""")
    op.execute("""
CREATE TABLE normalization_jobs (
	provider_id UUID NOT NULL,
	raw_event_id UUID NOT NULL,
	mapping_id UUID NOT NULL,
	payment_reference_id UUID,
	request_key UUID NOT NULL,
	actor_id VARCHAR(255) NOT NULL,
	reason VARCHAR(500) NOT NULL,
	engine_version VARCHAR(50) NOT NULL,
	policy_version VARCHAR(50) NOT NULL,
	currency_version VARCHAR(50) NOT NULL,
	status VARCHAR(20) NOT NULL,
	retry_count INTEGER NOT NULL,
	next_retry_at TIMESTAMP WITH TIME ZONE,
	completed_at TIMESTAMP WITH TIME ZONE,
	last_error VARCHAR(100),
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_normalization_jobs PRIMARY KEY (id),
	CONSTRAINT uq_normalization_jobs_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_normalization_jobs_tenant_id_raw_event_id_provider_i_3408 FOREIGN KEY(tenant_id, raw_event_id, provider_id) REFERENCES raw_events (tenant_id, id, provider_id) ON DELETE RESTRICT,
	CONSTRAINT fk_normalization_jobs_tenant_id_mapping_id_provider_id__790b FOREIGN KEY(tenant_id, mapping_id, provider_id) REFERENCES provider_mapping_versions (tenant_id, id, provider_id) ON DELETE RESTRICT,
	CONSTRAINT fk_normalization_jobs_tenant_id_payment_reference_id_pa_a413 FOREIGN KEY(tenant_id, payment_reference_id) REFERENCES payment_references (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_normalization_jobs_tenant_id_raw_event_id_request_key UNIQUE (tenant_id, raw_event_id, request_key),
	CONSTRAINT uq_normalization_jobs_tenant_id_id_raw_event_id_provider_id UNIQUE (tenant_id, id, raw_event_id, provider_id),
	CONSTRAINT ck_normalization_jobs_status_values CHECK (status IN ('pending','completed','failed')),
	CONSTRAINT ck_normalization_jobs_normalization_retries CHECK (retry_count >= 0),
	CONSTRAINT fk_normalization_jobs_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_normalization_jobs_pending ON normalization_jobs (status, next_retry_at, created_at)')
    op.execute('CREATE INDEX ix_normalization_jobs_tenant_created ON normalization_jobs (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE normalization_attempts (
	job_id UUID NOT NULL,
	raw_event_id UUID NOT NULL,
	provider_id UUID NOT NULL,
	canonical_event_id UUID,
	previous_attempt_id UUID,
	attempt_number INTEGER NOT NULL,
	outcome VARCHAR(30) NOT NULL,
	output JSONB,
	output_hash VARCHAR(64) NOT NULL,
	output_changed BOOLEAN,
	provenance JSONB NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_normalization_attempts PRIMARY KEY (id),
	CONSTRAINT uq_normalization_attempts_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_normalization_attempts_tenant_id_job_id_raw_event_id_a5b7 FOREIGN KEY(tenant_id, job_id, raw_event_id, provider_id) REFERENCES normalization_jobs (tenant_id, id, raw_event_id, provider_id) ON DELETE RESTRICT,
	CONSTRAINT fk_normalization_attempts_tenant_id_canonical_event_id__0d64 FOREIGN KEY(tenant_id, canonical_event_id) REFERENCES financial_events (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_normalization_attempts_tenant_id_previous_attempt_id_abc8 FOREIGN KEY(tenant_id, previous_attempt_id) REFERENCES normalization_attempts (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT uq_normalization_attempts_tenant_id_job_id UNIQUE (tenant_id, job_id),
	CONSTRAINT uq_normalization_attempts_tenant_id_id_raw_event_id_provider_id UNIQUE (tenant_id, id, raw_event_id, provider_id),
	CONSTRAINT uq_normalization_attempts_tenant_id_raw_event_id_attempt_number UNIQUE (tenant_id, raw_event_id, attempt_number),
	CONSTRAINT ck_normalization_attempts_positive_normalization_attempt CHECK (attempt_number > 0),
	CONSTRAINT ck_normalization_attempts_outcome_values CHECK (outcome IN ('accepted','accepted_with_warnings','quarantined','rejected')),
	CONSTRAINT ck_normalization_attempts_normalization_accepted_output CHECK ((outcome IN ('accepted','accepted_with_warnings')) = (canonical_event_id IS NOT NULL AND output IS NOT NULL)),
	CONSTRAINT fk_normalization_attempts_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_normalization_attempts_raw ON normalization_attempts (tenant_id, raw_event_id, created_at)')
    op.execute('CREATE INDEX ix_normalization_attempts_tenant_created ON normalization_attempts (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE validation_findings (
	attempt_id UUID NOT NULL,
	raw_event_id UUID NOT NULL,
	provider_id UUID NOT NULL,
	rule_id VARCHAR(100) NOT NULL,
	rule_version VARCHAR(50) NOT NULL,
	code VARCHAR(100) NOT NULL,
	severity VARCHAR(20) NOT NULL,
	field VARCHAR(100) NOT NULL,
	message TEXT NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_validation_findings PRIMARY KEY (id),
	CONSTRAINT uq_validation_findings_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_validation_findings_tenant_id_attempt_id_raw_event_i_2df8 FOREIGN KEY(tenant_id, attempt_id, raw_event_id, provider_id) REFERENCES normalization_attempts (tenant_id, id, raw_event_id, provider_id) ON DELETE RESTRICT,
	CONSTRAINT ck_validation_findings_severity_values CHECK (severity IN ('info','warning','error')),
	CONSTRAINT fk_validation_findings_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_validation_findings_category ON validation_findings (tenant_id, rule_id, code)')
    op.execute('CREATE INDEX ix_validation_findings_tenant_created ON validation_findings (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE quarantined_records (
	attempt_id UUID NOT NULL,
	raw_event_id UUID NOT NULL,
	provider_id UUID NOT NULL,
	status VARCHAR(30) NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_quarantined_records PRIMARY KEY (id),
	CONSTRAINT uq_quarantined_records_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_quarantined_records_tenant_id_attempt_id_raw_event_i_208e FOREIGN KEY(tenant_id, attempt_id, raw_event_id, provider_id) REFERENCES normalization_attempts (tenant_id, id, raw_event_id, provider_id) ON DELETE RESTRICT,
	CONSTRAINT uq_quarantined_records_tenant_id_attempt_id UNIQUE (tenant_id, attempt_id),
	CONSTRAINT ck_quarantined_records_status_values CHECK (status IN ('open','reviewed','reprocessing','resolved')),
	CONSTRAINT fk_quarantined_records_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_quarantine_provider_status ON quarantined_records (tenant_id, provider_id, status)')
    op.execute('CREATE INDEX ix_quarantined_records_tenant_created ON quarantined_records (tenant_id, created_at, id)')
    op.execute("""
CREATE TABLE quarantine_reviews (
	quarantine_id UUID NOT NULL,
	job_id UUID,
	actor_id VARCHAR(255) NOT NULL,
	action VARCHAR(30) NOT NULL,
	reason VARCHAR(500) NOT NULL,
	id UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	tenant_id UUID NOT NULL,
	CONSTRAINT pk_quarantine_reviews PRIMARY KEY (id),
	CONSTRAINT uq_quarantine_reviews_tenant_id UNIQUE (tenant_id, id),
	CONSTRAINT fk_quarantine_reviews_tenant_id_quarantine_id_quarantin_f6e1 FOREIGN KEY(tenant_id, quarantine_id) REFERENCES quarantined_records (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_quarantine_reviews_tenant_id_job_id_normalization_jobs FOREIGN KEY(tenant_id, job_id) REFERENCES normalization_jobs (tenant_id, id) ON DELETE RESTRICT,
	CONSTRAINT ck_quarantine_reviews_action_values CHECK (action IN ('acknowledge','needs_mapping','reprocess','validated')),
	CONSTRAINT fk_quarantine_reviews_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

""")
    op.execute('CREATE INDEX ix_quarantine_reviews_tenant_created ON quarantine_reviews (tenant_id, created_at, id)')
    for table in ['provider_mapping_versions','currency_metadata','normalization_attempts','validation_findings','quarantine_reviews']:
        op.execute(f'CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation()')
        op.execute(f'CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON {table} FOR EACH STATEMENT EXECUTE FUNCTION reconx_reject_mutation()')
    op.execute("""
CREATE FUNCTION reconx_normalization_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME = 'normalization_jobs' THEN
  IF TG_OP = 'DELETE' OR (to_jsonb(NEW) - ARRAY['status','retry_count','next_retry_at','completed_at','last_error']) IS DISTINCT FROM
    (to_jsonb(OLD) - ARRAY['status','retry_count','next_retry_at','completed_at','last_error']) THEN
   RAISE EXCEPTION 'Pinned normalization input is immutable' USING ERRCODE = '23514';
  END IF;
 ELSIF TG_TABLE_NAME = 'quarantined_records' THEN
  IF NEW.status = 'resolved' AND NOT EXISTS (
   SELECT 1 FROM normalization_attempts a JOIN normalization_attempts original ON original.id = OLD.attempt_id AND original.tenant_id = OLD.tenant_id
   WHERE a.tenant_id = OLD.tenant_id AND a.raw_event_id = OLD.raw_event_id AND a.outcome IN ('accepted','accepted_with_warnings') AND a.attempt_number > original.attempt_number
  ) THEN RAISE EXCEPTION 'Resolution requires a successful new validation attempt' USING ERRCODE = '23514'; END IF;
  IF TG_OP = 'DELETE' OR (to_jsonb(NEW) - 'status') IS DISTINCT FROM (to_jsonb(OLD) - 'status') THEN
   RAISE EXCEPTION 'Quarantine evidence is immutable' USING ERRCODE = '23514';
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER normalization_input_guard BEFORE UPDATE OR DELETE ON normalization_jobs FOR EACH ROW EXECUTE FUNCTION reconx_normalization_guard();
CREATE TRIGGER quarantine_source_guard BEFORE UPDATE OR DELETE ON quarantined_records FOR EACH ROW EXECUTE FUNCTION reconx_normalization_guard();
CREATE FUNCTION reconx_normalization_links() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.canonical_event_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM financial_events f WHERE f.id = NEW.canonical_event_id AND f.tenant_id = NEW.tenant_id AND f.raw_event_id = NEW.raw_event_id AND f.provider_id = NEW.provider_id) THEN
  RAISE EXCEPTION 'Canonical event must share normalization source and provider' USING ERRCODE = '23514';
 END IF;
 IF NEW.previous_attempt_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM normalization_attempts a WHERE a.id = NEW.previous_attempt_id AND a.tenant_id = NEW.tenant_id AND a.raw_event_id = NEW.raw_event_id AND a.attempt_number = NEW.attempt_number - 1) THEN
  RAISE EXCEPTION 'Previous attempt must share source and precede this attempt' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER normalization_event_link BEFORE INSERT ON normalization_attempts FOR EACH ROW EXECUTE FUNCTION reconx_normalization_links();
""")

def downgrade():
    # Fail safely if Stage 4-only statuses remain; never rewrite immutable financial events.
    op.drop_constraint(op.f('ck_financial_events_lifecycle_status_values'), 'financial_events', type_='check')
    op.create_check_constraint(op.f('ck_financial_events_lifecycle_status_values'), 'financial_events', "lifecycle_status IN ('recorded','pending','completed','failed','reversed')")
    op.drop_table('quarantine_reviews')
    op.drop_table('quarantined_records')
    op.drop_table('validation_findings')
    op.drop_table('normalization_attempts')
    op.drop_table('normalization_jobs')
    op.drop_table('currency_metadata')
    op.drop_table('provider_mapping_versions')
    op.execute('DROP FUNCTION reconx_normalization_guard()')
    op.execute('DROP FUNCTION reconx_normalization_links()')
