from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models import AuditEvent, CanonicalPayment, EventPaymentReference, RawEvent
from datetime import datetime
from decimal import Decimal
from uuid import UUID
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import (
    Base,
    Identity,
    Updated,
    TenantOwned,
    scoped,
    fk,
    choice,
    money_constraints,
)

from app.models.enums import EventType


class FinancialEvent(Identity, Updated, TenantOwned, Base):
    """Append-only normalized observation. Corrections are new evidence-backed events."""

    __tablename__ = "financial_events"
    provider_id: Mapped[UUID]
    raw_event_id: Mapped[UUID]
    event_type: Mapped[str] = mapped_column(String(40))
    lifecycle_status: Mapped[str] = mapped_column(String(20), default="recorded")
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    amount_decimal: Mapped[Decimal] = mapped_column(Numeric())
    original_amount: Mapped[str] = mapped_column(String(255))
    currency: Mapped[str] = mapped_column(String(3))
    currency_exponent: Mapped[int | None] = mapped_column(Integer)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    source_reference: Mapped[str] = mapped_column(String(255))
    canonical_payment_id: Mapped[UUID | None]
    parent_event_id: Mapped[UUID | None]
    schema_version: Mapped[str] = mapped_column(String(50))
    validation_status: Mapped[str] = mapped_column(String(20), default="pending")
    raw_event: Mapped["RawEvent"] = relationship(
        "RawEvent",
        primaryjoin="and_(FinancialEvent.tenant_id == RawEvent.tenant_id, FinancialEvent.raw_event_id == RawEvent.id)",
        viewonly=True,
    )
    payment: Mapped["CanonicalPayment | None"] = relationship(
        "CanonicalPayment",
        primaryjoin="and_(FinancialEvent.tenant_id == CanonicalPayment.tenant_id, FinancialEvent.canonical_payment_id == CanonicalPayment.id)",
        viewonly=True,
    )
    parent: Mapped["FinancialEvent | None"] = relationship(
        "FinancialEvent",
        remote_side="[FinancialEvent.id, FinancialEvent.tenant_id]",
        primaryjoin="and_(FinancialEvent.tenant_id == FinancialEvent.tenant_id, FinancialEvent.parent_event_id == FinancialEvent.id)",
        viewonly=True,
    )
    payment_references: Mapped[list["EventPaymentReference"]] = relationship(
        "EventPaymentReference",
        primaryjoin="and_(FinancialEvent.tenant_id == EventPaymentReference.tenant_id, FinancialEvent.id == EventPaymentReference.financial_event_id)",
        viewonly=True,
    )
    audit_history: Mapped[list["AuditEvent"]] = relationship(
        "AuditEvent",
        primaryjoin="and_(FinancialEvent.tenant_id == AuditEvent.tenant_id, FinancialEvent.id == AuditEvent.financial_event_id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("financial_events"),
        *money_constraints(),
        fk("providers", "provider_id"),
        fk("raw_events", "raw_event_id", "provider_id"),
        fk("canonical_payments", "canonical_payment_id"),
        fk("financial_events", "parent_event_id"),
        UniqueConstraint("tenant_id", "id", "canonical_payment_id"),
        UniqueConstraint("tenant_id", "id", "currency", "currency_exponent"),
        UniqueConstraint(
            "tenant_id",
            "raw_event_id",
            "event_type",
            "source_reference",
            "schema_version",
        ),
        Index("ix_financial_events_payment", "tenant_id", "canonical_payment_id"),
        Index("ix_financial_events_occurred", "tenant_id", "occurred_at"),
        CheckConstraint(
            "parent_event_id IS NULL OR parent_event_id <> id", name="no_self_parent"
        ),
        CheckConstraint(
            "amount_decimal NOT IN ('NaN'::numeric, 'Infinity'::numeric, '-Infinity'::numeric)",
            name="finite_amount",
        ),
        CheckConstraint(
            "(currency_exponent IS NULL AND amount_minor IS NULL) OR (currency_exponent IS NOT NULL AND amount_minor IS NOT NULL AND amount_decimal * power(10::numeric, currency_exponent) = amount_minor)",
            name="exact_minor_units",
        ),
        choice("event_type", list(EventType)),
        choice(
            "lifecycle_status",
            ["recorded", "pending", "completed", "failed", "reversed", "processing", "authorized", "captured", "cancelled", "partially_refunded", "refunded", "disputed", "unknown"],
        ),
        choice("validation_status", ["pending", "valid", "invalid"]),
    )
