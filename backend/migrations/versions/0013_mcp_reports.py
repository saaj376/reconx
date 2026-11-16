"""Immutable bounded MCP/application reconciliation report artifacts."""
from alembic import op
revision="0013_mcp_reports"
down_revision="0012_provider_connections"
branch_labels=None
depends_on=None

def upgrade():
    op.execute('\nCREATE TABLE mcp_report_artifacts (\n\treconciliation_run_id UUID NOT NULL, \n\trequest_key UUID NOT NULL, \n\trequest_hash VARCHAR(64) NOT NULL, \n\treport JSONB NOT NULL, \n\treport_hash VARCHAR(64) NOT NULL, \n\tactor_id VARCHAR(255) NOT NULL, \n\tid UUID NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\ttenant_id UUID NOT NULL, \n\tCONSTRAINT pk_mcp_report_artifacts PRIMARY KEY (id), \n\tCONSTRAINT uq_mcp_report_artifacts_tenant_id UNIQUE (tenant_id, id), \n\tCONSTRAINT fk_mcp_report_artifacts_tenant_id_reconciliation_run_id_4c42 FOREIGN KEY(tenant_id, reconciliation_run_id) REFERENCES reconciliation_runs (tenant_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT uq_mcp_report_artifacts_tenant_id_request_key UNIQUE (tenant_id, request_key), \n\tCONSTRAINT fk_mcp_report_artifacts_tenant_id_tenants FOREIGN KEY(tenant_id) REFERENCES tenants (id) ON DELETE RESTRICT\n)\n\n')
    op.execute('CREATE INDEX ix_mcp_report_artifacts_tenant_created ON mcp_report_artifacts (tenant_id, created_at, id)')
    op.execute("CREATE TRIGGER immutable_evidence BEFORE UPDATE OR DELETE ON mcp_report_artifacts FOR EACH ROW EXECUTE FUNCTION reconx_reject_mutation()")

def downgrade():
    op.drop_table("mcp_report_artifacts")
