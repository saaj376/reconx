"""Stage 3 workflow records. RawEvent remains the immutable source of event evidence."""
from datetime import datetime
from typing import Any
from uuid import UUID
from sqlalchemy import String, Text, Integer, DateTime, LargeBinary, UniqueConstraint, Index, CheckConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, Identity, TenantOwned, scoped, fk, choice

STATES = ['persisted', 'queued', 'processing', 'completed', 'retry_pending', 'failed', 'dead_letter']

class IngestionJob(Identity, TenantOwned, Base):
    __tablename__ = 'ingestion_jobs'
    provider_id: Mapped[UUID]
    source_type: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(30), default='persisted')
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    checkpoint: Mapped[int] = mapped_column(Integer, default=0)
    generation: Mapped[int] = mapped_column(Integer, default=0)
    correlation_id: Mapped[UUID]
    __table_args__ = (*scoped(__tablename__), fk('providers', 'provider_id'), choice('status', STATES),
        choice('source_type', ['csv', 'json', 'webhook', 'event']), CheckConstraint('attempt_count >= 0 AND checkpoint >= 0 AND generation >= 0', name='job_counters'),
        UniqueConstraint('tenant_id', 'id', 'provider_id'), Index('ix_ingestion_jobs_recovery', 'status', 'lease_until', 'next_retry_at'))

class ImportJob(Identity, TenantOwned, Base):
    __tablename__ = 'import_jobs'
    job_id: Mapped[UUID]
    provider_id: Mapped[UUID]
    original_filename: Mapped[str] = mapped_column(String(255))
    file_checksum: Mapped[str] = mapped_column(String(64))
    source_bytes: Mapped[bytes] = mapped_column(LargeBinary)
    format: Mapped[str] = mapped_column(String(10))
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    accepted_rows: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_rows: Mapped[int] = mapped_column(Integer, default=0)
    rejected_rows: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default='pending')
    __table_args__ = (*scoped(__tablename__), fk('ingestion_jobs', 'job_id', 'provider_id'), UniqueConstraint('tenant_id', 'job_id'),
        choice('format', ['csv', 'json']), choice('status', ['pending', 'processing', 'completed', 'completed_with_warnings', 'failed', 'cancelled']),
        CheckConstraint('total_rows >= 0 AND accepted_rows >= 0 AND duplicate_rows >= 0 AND rejected_rows >= 0', name='import_counters'))

class EventRegistry(Identity, TenantOwned, Base):
    __tablename__ = 'event_registry'
    provider_id: Mapped[UUID]
    external_event_id: Mapped[str | None] = mapped_column(String(255))
    identity_key: Mapped[str] = mapped_column(String(64))
    identity_rule: Mapped[str] = mapped_column(String(30))
    payload_hash: Mapped[str] = mapped_column(String(64))
    source_type: Mapped[str] = mapped_column(String(20))
    raw_event_id: Mapped[UUID]
    job_id: Mapped[UUID]
    first_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    delivery_count: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default='persisted')
    last_error: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (*scoped(__tablename__), fk('raw_events', 'raw_event_id', 'provider_id'), fk('ingestion_jobs', 'job_id', 'provider_id'),
        UniqueConstraint('tenant_id', 'provider_id', 'identity_key'), UniqueConstraint('tenant_id', 'raw_event_id'),
        UniqueConstraint('tenant_id', 'job_id'), UniqueConstraint('tenant_id', 'id', 'provider_id'),
        choice('status', STATES), CheckConstraint('delivery_count > 0', name='positive_deliveries'))

class IngestionDelivery(Identity, TenantOwned, Base):
    __tablename__ = 'ingestion_deliveries'
    provider_id: Mapped[UUID]
    event_id: Mapped[UUID | None]
    submission_job_id: Mapped[UUID | None]
    row_number: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(30))
    payload_hash: Mapped[str] = mapped_column(String(64))
    original_body: Mapped[str] = mapped_column(Text)
    request_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    correlation_id: Mapped[UUID]
    __table_args__ = (*scoped(__tablename__), fk('event_registry', 'event_id', 'provider_id'), fk('ingestion_jobs', 'submission_job_id', 'provider_id'),
        UniqueConstraint('tenant_id', 'submission_job_id', 'row_number'), choice('outcome', ['accepted', 'duplicate', 'conflict', 'rejected']))

class OutboxEvent(Identity, TenantOwned, Base):
    __tablename__ = 'outbox_events'
    job_id: Mapped[UUID]
    generation: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default='pending')
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (*scoped(__tablename__), fk('ingestion_jobs', 'job_id'), UniqueConstraint('tenant_id', 'job_id', 'generation'),
        choice('status', ['pending', 'published', 'consumed']), Index('ix_outbox_dispatch', 'status', 'available_at'))

class IngestionError(Identity, TenantOwned, Base):
    __tablename__ = 'ingestion_errors'
    job_id: Mapped[UUID]
    row_number: Mapped[int | None] = mapped_column(Integer)
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    code: Mapped[str] = mapped_column(String(60))
    message: Mapped[str] = mapped_column(Text)
    retryable: Mapped[bool]
    __table_args__ = (*scoped(__tablename__), fk('ingestion_jobs', 'job_id'))

class ReplayRecord(Identity, TenantOwned, Base):
    __tablename__ = 'replay_records'
    job_id: Mapped[UUID]
    request_key: Mapped[UUID]
    actor_id: Mapped[str] = mapped_column(String(255))
    reason: Mapped[str] = mapped_column(String(500))
    generation: Mapped[int] = mapped_column(Integer)
    __table_args__ = (*scoped(__tablename__), fk('ingestion_jobs', 'job_id'), UniqueConstraint('tenant_id', 'job_id', 'request_key'))

class ProcessingAttempt(Identity, TenantOwned, Base):
    __tablename__ = 'processing_attempts'
    job_id: Mapped[UUID]
    attempt: Mapped[int] = mapped_column(Integer)
    generation: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(30))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (*scoped(__tablename__), fk('ingestion_jobs', 'job_id'), UniqueConstraint('tenant_id', 'job_id', 'attempt'))
