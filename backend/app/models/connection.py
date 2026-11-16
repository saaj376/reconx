"""Tenant-scoped acquisition workflow, immutable page evidence and verification audit."""
from datetime import datetime
from uuid import UUID
from sqlalchemy import String, Integer, DateTime, Text, UniqueConstraint, CheckConstraint, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, Identity, TenantOwned, Updated, scoped, fk, choice


class ProviderConnection(Identity, TenantOwned, Updated, Base):
    __tablename__ = 'provider_connections'
    provider_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(100))
    provider_type: Mapped[str] = mapped_column(String(30))
    environment: Mapped[str] = mapped_column(String(20), default='SANDBOX')
    status: Mapped[str] = mapped_column(String(30), default='CONFIGURED')
    credential_reference: Mapped[str] = mapped_column(String(100))
    capabilities: Mapped[list] = mapped_column(JSONB)
    last_successful_sync: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_status: Mapped[str | None] = mapped_column(String(30))
    __table_args__ = (*scoped(__tablename__), fk('providers','provider_id'),
        UniqueConstraint('tenant_id','provider_id'), UniqueConstraint('tenant_id','name'),
        # One credential slot cannot be assigned to two tenants/providers.
        UniqueConstraint('credential_reference'), UniqueConstraint('tenant_id','id','provider_id'),
        choice('environment',['SANDBOX']), choice('provider_type',['paypal']),
        choice('status',['CONFIGURED','CONNECTED','ERROR','DISCONNECTED']))


class ProviderSync(Identity, TenantOwned, Updated, Base):
    __tablename__ = 'provider_syncs'
    connection_id: Mapped[UUID]
    provider_id: Mapped[UUID]
    request_key: Mapped[UUID]
    request_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(30), default='PENDING')
    kind: Mapped[str] = mapped_column(String(30), default='transactions')
    resource_id: Mapped[str | None] = mapped_column(String(100))
    requested_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    requested_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checkpoint: Mapped[int] = mapped_column(Integer, default=1)
    retrieved: Mapped[int] = mapped_column(Integer, default=0)
    accepted: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(100))
    __table_args__ = (*scoped(__tablename__), fk('provider_connections','connection_id','provider_id'),
        UniqueConstraint('tenant_id','request_key'), UniqueConstraint('tenant_id','id','provider_id'),
        choice('status',['PENDING','RUNNING','COMPLETED','COMPLETED_WITH_WARNINGS','FAILED','PAUSED']),
        choice('kind',['transactions','order','authorization','capture','refund','balances']),
        CheckConstraint('requested_start < requested_end',name='increasing_window'),
        CheckConstraint('checkpoint >= 1 AND retrieved >= 0 AND accepted >= 0 AND rejected >= 0 AND duplicates >= 0 AND failed >= 0 AND retry_count >= 0',name='sync_counters'),
        Index('ix_provider_sync_queue','status','next_retry_at','created_at'))


class ProviderSourcePage(Identity, TenantOwned, Base):
    __tablename__ = 'provider_source_pages'
    sync_id: Mapped[UUID]
    provider_id: Mapped[UUID]
    page: Mapped[int] = mapped_column(Integer)
    endpoint: Mapped[str] = mapped_column(String(500))
    payload: Mapped[dict] = mapped_column(JSONB)
    original_body: Mapped[str] = mapped_column(Text)
    payload_hash: Mapped[str] = mapped_column(String(64))
    adapter_version: Mapped[str] = mapped_column(String(30))
    metadata_details: Mapped[dict] = mapped_column(JSONB)
    __table_args__ = (*scoped(__tablename__), fk('provider_syncs','sync_id','provider_id'),
        UniqueConstraint('tenant_id','sync_id','page'))


class ProviderWebhookAudit(Identity, TenantOwned, Base):
    __tablename__ = 'provider_webhook_audits'
    connection_id: Mapped[UUID]
    outcome: Mapped[str] = mapped_column(String(40))
    body_hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (*scoped(__tablename__), fk('provider_connections','connection_id'),
        choice('outcome',['VERIFIED','INVALID','MALFORMED','UNAVAILABLE','MISSING_METADATA']))
