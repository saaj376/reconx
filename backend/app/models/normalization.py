"""Stage 4 append-only normalization evidence and mutable scheduling/review state."""
from datetime import datetime
from typing import Any
from uuid import UUID
from sqlalchemy import String, Text, Integer, DateTime, UniqueConstraint, Index, CheckConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, Identity, TenantOwned, scoped, fk, choice

OUTCOMES = ['accepted','accepted_with_warnings','quarantined','rejected']

class ProviderMappingVersion(Identity, TenantOwned, Base):
    __tablename__ = 'provider_mapping_versions'
    provider_id: Mapped[UUID]
    adapter: Mapped[str] = mapped_column(String(100))
    mapping_version: Mapped[str] = mapped_column(String(50))
    schema_version: Mapped[str] = mapped_column(String(100))
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    definition_hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (*scoped(__tablename__), fk('providers','provider_id'),
        UniqueConstraint('tenant_id','id','provider_id'),
        UniqueConstraint('tenant_id','provider_id','adapter','mapping_version','schema_version'))

class CurrencyMetadata(Identity, Base):
    __tablename__ = 'currency_metadata'
    code: Mapped[str] = mapped_column(String(3))
    exponent: Mapped[int] = mapped_column(Integer)
    version: Mapped[str] = mapped_column(String(50))
    source: Mapped[str] = mapped_column(Text)
    __table_args__ = (UniqueConstraint('code','version'), CheckConstraint('exponent BETWEEN 0 AND 18', name='currency_metadata_exponent'),)

class NormalizationJob(Identity, TenantOwned, Base):
    __tablename__ = 'normalization_jobs'
    provider_id: Mapped[UUID]
    raw_event_id: Mapped[UUID]
    mapping_id: Mapped[UUID]
    payment_reference_id: Mapped[UUID | None]
    request_key: Mapped[UUID]
    actor_id: Mapped[str] = mapped_column(String(255))
    reason: Mapped[str] = mapped_column(String(500))
    engine_version: Mapped[str] = mapped_column(String(50))
    policy_version: Mapped[str] = mapped_column(String(50))
    currency_version: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(20), default='pending')
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(100))
    __table_args__ = (*scoped(__tablename__), fk('raw_events','raw_event_id','provider_id'),
        fk('provider_mapping_versions','mapping_id','provider_id'), fk('payment_references','payment_reference_id'),
        UniqueConstraint('tenant_id','raw_event_id','request_key'), UniqueConstraint('tenant_id','id','raw_event_id','provider_id'),
        choice('status',['pending','completed','failed']), CheckConstraint('retry_count >= 0',name='normalization_retries'),
        Index('ix_normalization_jobs_pending','status','next_retry_at','created_at'))

class NormalizationAttempt(Identity, TenantOwned, Base):
    __tablename__ = 'normalization_attempts'
    job_id: Mapped[UUID]
    raw_event_id: Mapped[UUID]
    provider_id: Mapped[UUID]
    canonical_event_id: Mapped[UUID | None]
    previous_attempt_id: Mapped[UUID | None]
    attempt_number: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(30))
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    output_hash: Mapped[str] = mapped_column(String(64))
    output_changed: Mapped[bool | None]
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB)
    __table_args__ = (*scoped(__tablename__), fk('normalization_jobs','job_id','raw_event_id','provider_id'),
        fk('financial_events','canonical_event_id'), fk('normalization_attempts','previous_attempt_id'),
        UniqueConstraint('tenant_id','job_id'), UniqueConstraint('tenant_id','id','raw_event_id','provider_id'),
        UniqueConstraint('tenant_id','raw_event_id','attempt_number'), CheckConstraint('attempt_number > 0',name='positive_normalization_attempt'),
        choice('outcome',OUTCOMES),
        CheckConstraint("(outcome IN ('accepted','accepted_with_warnings') AND canonical_event_id IS NOT NULL AND output IS NOT NULL AND jsonb_typeof(output) = 'object') OR (outcome IN ('quarantined','rejected') AND canonical_event_id IS NULL AND (output IS NULL OR output = 'null'::jsonb))",name='normalization_accepted_output'),
        Index('ix_normalization_attempts_raw','tenant_id','raw_event_id','created_at'))

class ValidationFinding(Identity, TenantOwned, Base):
    __tablename__ = 'validation_findings'
    attempt_id: Mapped[UUID]
    raw_event_id: Mapped[UUID]
    provider_id: Mapped[UUID]
    rule_id: Mapped[str] = mapped_column(String(100))
    rule_version: Mapped[str] = mapped_column(String(50))
    code: Mapped[str] = mapped_column(String(100))
    severity: Mapped[str] = mapped_column(String(20))
    field: Mapped[str] = mapped_column(String(100))
    message: Mapped[str] = mapped_column(Text)
    __table_args__ = (*scoped(__tablename__), fk('normalization_attempts','attempt_id','raw_event_id','provider_id'),
        choice('severity',['info','warning','error']), Index('ix_validation_findings_category','tenant_id','rule_id','code'))

class QuarantinedRecord(Identity, TenantOwned, Base):
    __tablename__ = 'quarantined_records'
    attempt_id: Mapped[UUID]
    raw_event_id: Mapped[UUID]
    provider_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(30), default='open')
    __table_args__ = (*scoped(__tablename__), fk('normalization_attempts','attempt_id','raw_event_id','provider_id'),
        UniqueConstraint('tenant_id','attempt_id'), choice('status',['open','reviewed','reprocessing','resolved']),
        Index('ix_quarantine_provider_status','tenant_id','provider_id','status'))

class QuarantineReview(Identity, TenantOwned, Base):
    __tablename__ = 'quarantine_reviews'
    quarantine_id: Mapped[UUID]
    job_id: Mapped[UUID | None]
    actor_id: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(String(500))
    __table_args__ = (*scoped(__tablename__), fk('quarantined_records','quarantine_id'), fk('normalization_jobs','job_id'),
        choice('action',['acknowledge','needs_mapping','reprocess','validated','validation_failed']))
