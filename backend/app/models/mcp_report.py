"""Immutable, bounded evidence reports; never a new source of financial truth."""
from uuid import UUID
from sqlalchemy import String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, Identity, TenantOwned, scoped, fk


class MCPReportArtifact(Identity,TenantOwned,Base):
    __tablename__='mcp_report_artifacts'
    reconciliation_run_id: Mapped[UUID]
    request_key: Mapped[UUID]
    request_hash: Mapped[str]=mapped_column(String(64))
    report: Mapped[dict]=mapped_column(JSONB)
    report_hash: Mapped[str]=mapped_column(String(64))
    actor_id: Mapped[str]=mapped_column(String(255))
    __table_args__=(*scoped(__tablename__),fk('reconciliation_runs','reconciliation_run_id'),UniqueConstraint('tenant_id','request_key'))
