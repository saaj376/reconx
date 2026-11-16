from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models import FinancialEvent, Provider
from datetime import datetime
from uuid import UUID
from typing import Any
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, Identity, TenantOwned, scoped, fk, choice


class RawEvent(Identity, TenantOwned, Base):
    """Immutable JSON evidence plus optional exact wire body. Mutable workflow state belongs elsewhere."""

    __tablename__ = "raw_events"
    provider_id: Mapped[UUID]
    provider_event_id: Mapped[str | None] = mapped_column(String(255))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    original_body: Mapped[str | None] = mapped_column(Text)
    payload_hash: Mapped[str] = mapped_column(String(64))
    hash_method: Mapped[str] = mapped_column(
        String(30), default="canonical_json_sha256"
    )
    source_endpoint: Mapped[str] = mapped_column(String(500))
    ingestion_method: Mapped[str] = mapped_column(String(20), default="manual")
    source_batch_reference: Mapped[str | None] = mapped_column(String(255))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    schema_version: Mapped[str] = mapped_column(String(50))
    processing_status: Mapped[str] = mapped_column(String(20), default="received")
    provider: Mapped["Provider"] = relationship(
        "Provider",
        primaryjoin="and_(RawEvent.tenant_id == Provider.tenant_id, RawEvent.provider_id == Provider.id)",
        viewonly=True,
    )
    financial_events: Mapped[list["FinancialEvent"]] = relationship(
        "FinancialEvent",
        primaryjoin="and_(RawEvent.tenant_id == FinancialEvent.tenant_id, RawEvent.id == FinancialEvent.raw_event_id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("raw_events"),
        fk("providers", "provider_id"),
        UniqueConstraint("tenant_id", "id", "provider_id"),
        UniqueConstraint("tenant_id", "provider_id", "provider_event_id"),
        Index(
            "ix_raw_events_payload_duplicate",
            "tenant_id",
            "provider_id",
            "payload_hash",
        ),
        CheckConstraint("payload_hash ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        choice("hash_method", ["canonical_json_sha256", "wire_utf8_sha256"]),
        choice("processing_status", ["received"]),
        choice("ingestion_method", ["manual", "webhook", "batch"]),
    )
