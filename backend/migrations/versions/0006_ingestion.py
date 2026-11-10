"""Add Stage 3 ingestion workflow. Frozen DDL; Stage 2 evidence stays unchanged."""
from alembic import op
revision = '0006_ingestion'
down_revision = '0005_snapshot_completeness'
branch_labels = None
depends_on = None

def upgrade():
    op.execute(r"""
CREATE TABLE ingestion_jobs (
	provider_id UUID NOT NULL, 
	source_type VARCHAR(20) NOT NULL, 
	status VARCHAR(30) NOT NULL, 
	attempt_count INTEGER NOT NULL, 
	retry_count INTEGER NOT NULL, 
	next_retry_at TIMESTAMP WITH TIME ZONE, 
	started_at TIMESTAMP WITH TIME ZONE, 
	completed_at TIMESTAMP WITH TIME ZONE, 
	last_success_at TIMESTAMP WITH TIME ZONE, 
	lease_until TIMESTAMP WITH TIME ZONE, 
	last_error TEXT, 
	checkpoint INTEGER NOT NULL, 
	generation INTEGER NOT NULL, 
	correlation_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	tenant_id UUID NOT NULL, 
	CONSTRAINT pk_ingestion_jobs PRIMARY KEY (id), 
	CONSTRAINT uq_ingestion_jobs_tenant_id UNIQUE (tenant_id, id), 
	CONSTRAINT fk_ingestion_jobs_tenant_id_provider_id_providers FOREIGN KEY(tenant_id, provider_id) REFERENCES providers (tenant_id, id) ON DELETE RESTRICT, 
	CONSTRAINT ck_ingestion_jobs_status_values CHECK (status IN ('persisted','queued','processing','completed','retry_pending','failed','dead_letter')), 
	CONSTRAINT ck_ingestion_jobs_source_type_values CHECK (source_type IN ('csv','json','webhook','event')), 
	CONSTRAINT ck_ingestion_jobs_job_counters CHECK (attempt_count >= 0 AND checkpoint >= 0 AND generation >= 0), 
	CONSTRAINT uq_ingestion_jobs_tenant_id_id_provider_id UNIQUE (tenant_id, id, provider_id), 
	CONSTRAINT fk_ingestion_jobs_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_ingestion_jobs_recovery ON ingestion_jobs (status, lease_until, next_retry_at);
CREATE INDEX ix_ingestion_jobs_tenant_created ON ingestion_jobs (tenant_id, created_at, id);

CREATE TABLE import_jobs (
	job_id UUID NOT NULL, 
	provider_id UUID NOT NULL, 
	original_filename VARCHAR(255) NOT NULL, 
	file_checksum VARCHAR(64) NOT NULL, 
	source_bytes BYTEA NOT NULL, 
	format VARCHAR(10) NOT NULL, 
	options JSONB NOT NULL, 
	total_rows INTEGER NOT NULL, 
	accepted_rows INTEGER NOT NULL, 
	duplicate_rows INTEGER NOT NULL, 
	rejected_rows INTEGER NOT NULL, 
	status VARCHAR(30) NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	tenant_id UUID NOT NULL, 
	CONSTRAINT pk_import_jobs PRIMARY KEY (id), 
	CONSTRAINT uq_import_jobs_tenant_id UNIQUE (tenant_id, id), 
	CONSTRAINT fk_import_jobs_tenant_id_job_id_provider_id_ingestion_jobs FOREIGN KEY(tenant_id, job_id, provider_id) REFERENCES ingestion_jobs (tenant_id, id, provider_id) ON DELETE RESTRICT, 
	CONSTRAINT uq_import_jobs_tenant_id_job_id UNIQUE (tenant_id, job_id), 
	CONSTRAINT ck_import_jobs_format_values CHECK (format IN ('csv','json')), 
	CONSTRAINT ck_import_jobs_status_values CHECK (status IN ('pending','processing','completed','completed_with_warnings','failed','cancelled')), 
	CONSTRAINT ck_import_jobs_import_counters CHECK (total_rows >= 0 AND accepted_rows >= 0 AND duplicate_rows >= 0 AND rejected_rows >= 0), 
	CONSTRAINT fk_import_jobs_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_import_jobs_tenant_created ON import_jobs (tenant_id, created_at, id);

CREATE TABLE event_registry (
	provider_id UUID NOT NULL, 
	external_event_id VARCHAR(255), 
	identity_key VARCHAR(64) NOT NULL, 
	identity_rule VARCHAR(30) NOT NULL, 
	payload_hash VARCHAR(64) NOT NULL, 
	source_type VARCHAR(20) NOT NULL, 
	raw_event_id UUID NOT NULL, 
	job_id UUID NOT NULL, 
	first_received_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	last_received_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	delivery_count INTEGER NOT NULL, 
	status VARCHAR(30) NOT NULL, 
	last_error TEXT, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	tenant_id UUID NOT NULL, 
	CONSTRAINT pk_event_registry PRIMARY KEY (id), 
	CONSTRAINT uq_event_registry_tenant_id UNIQUE (tenant_id, id), 
	CONSTRAINT fk_event_registry_tenant_id_raw_event_id_provider_id_raw_events FOREIGN KEY(tenant_id, raw_event_id, provider_id) REFERENCES raw_events (tenant_id, id, provider_id) ON DELETE RESTRICT, 
	CONSTRAINT fk_event_registry_tenant_id_job_id_provider_id_ingestion_jobs FOREIGN KEY(tenant_id, job_id, provider_id) REFERENCES ingestion_jobs (tenant_id, id, provider_id) ON DELETE RESTRICT, 
	CONSTRAINT uq_event_registry_tenant_id_provider_id_identity_key UNIQUE (tenant_id, provider_id, identity_key), 
	CONSTRAINT uq_event_registry_tenant_id_raw_event_id UNIQUE (tenant_id, raw_event_id), 
	CONSTRAINT uq_event_registry_tenant_id_job_id UNIQUE (tenant_id, job_id), 
	CONSTRAINT uq_event_registry_tenant_id_id_provider_id UNIQUE (tenant_id, id, provider_id), 
	CONSTRAINT ck_event_registry_status_values CHECK (status IN ('persisted','queued','processing','completed','retry_pending','failed','dead_letter')), 
	CONSTRAINT ck_event_registry_positive_deliveries CHECK (delivery_count > 0), 
	CONSTRAINT fk_event_registry_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_event_registry_tenant_created ON event_registry (tenant_id, created_at, id);

CREATE TABLE ingestion_deliveries (
	provider_id UUID NOT NULL, 
	event_id UUID, 
	submission_job_id UUID, 
	row_number INTEGER, 
	outcome VARCHAR(30) NOT NULL, 
	payload_hash VARCHAR(64) NOT NULL, 
	original_body TEXT NOT NULL, 
	request_metadata JSONB NOT NULL, 
	correlation_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	tenant_id UUID NOT NULL, 
	CONSTRAINT pk_ingestion_deliveries PRIMARY KEY (id), 
	CONSTRAINT uq_ingestion_deliveries_tenant_id UNIQUE (tenant_id, id), 
	CONSTRAINT fk_ingestion_deliveries_tenant_id_event_id_provider_id__3b3a FOREIGN KEY(tenant_id, event_id, provider_id) REFERENCES event_registry (tenant_id, id, provider_id) ON DELETE RESTRICT, 
	CONSTRAINT fk_ingestion_deliveries_tenant_id_submission_job_id_pro_8636 FOREIGN KEY(tenant_id, submission_job_id, provider_id) REFERENCES ingestion_jobs (tenant_id, id, provider_id) ON DELETE RESTRICT, 
	CONSTRAINT uq_ingestion_deliveries_tenant_id_submission_job_id_row_number UNIQUE (tenant_id, submission_job_id, row_number), 
	CONSTRAINT ck_ingestion_deliveries_outcome_values CHECK (outcome IN ('accepted','duplicate','conflict','rejected')), 
	CONSTRAINT fk_ingestion_deliveries_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_ingestion_deliveries_tenant_created ON ingestion_deliveries (tenant_id, created_at, id);

CREATE TABLE outbox_events (
	job_id UUID NOT NULL, 
	generation INTEGER NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	available_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	published_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	tenant_id UUID NOT NULL, 
	CONSTRAINT pk_outbox_events PRIMARY KEY (id), 
	CONSTRAINT uq_outbox_events_tenant_id UNIQUE (tenant_id, id), 
	CONSTRAINT fk_outbox_events_tenant_id_job_id_ingestion_jobs FOREIGN KEY(tenant_id, job_id) REFERENCES ingestion_jobs (tenant_id, id) ON DELETE RESTRICT, 
	CONSTRAINT uq_outbox_events_tenant_id_job_id_generation UNIQUE (tenant_id, job_id, generation), 
	CONSTRAINT ck_outbox_events_status_values CHECK (status IN ('pending','published','consumed')), 
	CONSTRAINT fk_outbox_events_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_outbox_dispatch ON outbox_events (status, available_at);
CREATE INDEX ix_outbox_events_tenant_created ON outbox_events (tenant_id, created_at, id);

CREATE TABLE ingestion_errors (
	job_id UUID NOT NULL, 
	row_number INTEGER, 
	attempt INTEGER NOT NULL, 
	code VARCHAR(60) NOT NULL, 
	message TEXT NOT NULL, 
	retryable BOOLEAN NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	tenant_id UUID NOT NULL, 
	CONSTRAINT pk_ingestion_errors PRIMARY KEY (id), 
	CONSTRAINT uq_ingestion_errors_tenant_id UNIQUE (tenant_id, id), 
	CONSTRAINT fk_ingestion_errors_tenant_id_job_id_ingestion_jobs FOREIGN KEY(tenant_id, job_id) REFERENCES ingestion_jobs (tenant_id, id) ON DELETE RESTRICT, 
	CONSTRAINT fk_ingestion_errors_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_ingestion_errors_tenant_created ON ingestion_errors (tenant_id, created_at, id);

CREATE TABLE replay_records (
	job_id UUID NOT NULL, 
	request_key UUID NOT NULL, 
	actor_id VARCHAR(255) NOT NULL, 
	reason VARCHAR(500) NOT NULL, 
	generation INTEGER NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	tenant_id UUID NOT NULL, 
	CONSTRAINT pk_replay_records PRIMARY KEY (id), 
	CONSTRAINT uq_replay_records_tenant_id UNIQUE (tenant_id, id), 
	CONSTRAINT fk_replay_records_tenant_id_job_id_ingestion_jobs FOREIGN KEY(tenant_id, job_id) REFERENCES ingestion_jobs (tenant_id, id) ON DELETE RESTRICT, 
	CONSTRAINT uq_replay_records_tenant_id_job_id_request_key UNIQUE (tenant_id, job_id, request_key), 
	CONSTRAINT fk_replay_records_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_replay_records_tenant_created ON replay_records (tenant_id, created_at, id);

CREATE TABLE processing_attempts (
	job_id UUID NOT NULL, 
	attempt INTEGER NOT NULL, 
	generation INTEGER NOT NULL, 
	outcome VARCHAR(30) NOT NULL, 
	finished_at TIMESTAMP WITH TIME ZONE, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	tenant_id UUID NOT NULL, 
	CONSTRAINT pk_processing_attempts PRIMARY KEY (id), 
	CONSTRAINT uq_processing_attempts_tenant_id UNIQUE (tenant_id, id), 
	CONSTRAINT fk_processing_attempts_tenant_id_job_id_ingestion_jobs FOREIGN KEY(tenant_id, job_id) REFERENCES ingestion_jobs (tenant_id, id) ON DELETE RESTRICT, 
	CONSTRAINT uq_processing_attempts_tenant_id_job_id_attempt UNIQUE (tenant_id, job_id, attempt), 
	CONSTRAINT fk_processing_attempts_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_processing_attempts_tenant_created ON processing_attempts (tenant_id, created_at, id);""")
    for table in ['ingestion_deliveries', 'ingestion_errors', 'replay_records']:
        op.execute(f'CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation()')
    op.execute('''
CREATE FUNCTION reconx_import_source_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR (to_jsonb(NEW) - ARRAY['total_rows','accepted_rows','duplicate_rows','rejected_rows','status']) IS DISTINCT FROM
 (to_jsonb(OLD) - ARRAY['total_rows','accepted_rows','duplicate_rows','rejected_rows','status']) THEN
 RAISE EXCEPTION 'Import source evidence is immutable' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER immutable_import_source BEFORE UPDATE OR DELETE ON import_jobs FOR EACH ROW EXECUTE FUNCTION reconx_import_source_guard();
''')

def downgrade():
    op.execute('DROP FUNCTION reconx_import_source_guard() CASCADE')
    op.drop_table('processing_attempts')
    op.drop_table('replay_records')
    op.drop_table('ingestion_errors')
    op.drop_table('outbox_events')
    op.drop_table('ingestion_deliveries')
    op.drop_table('event_registry')
    op.drop_table('import_jobs')
    op.drop_table('ingestion_jobs')
