from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models import FinancialEvent
from uuid import UUID
from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, Identity, TenantOwned, scoped, fk


class CanonicalPayment(Identity, TenantOwned, Base):
    """Explicit identity anchor, created only from caller-supplied evidence, never inferred."""

    __tablename__ = "canonical_payments"
    description: Mapped[str | None] = mapped_column(Text)
    references: Mapped[list["PaymentReference"]] = relationship(
        "PaymentReference",
        primaryjoin="and_(CanonicalPayment.tenant_id == PaymentReference.tenant_id, CanonicalPayment.id == PaymentReference.canonical_payment_id)",
        viewonly=True,
    )
    events: Mapped[list["FinancialEvent"]] = relationship(
        "FinancialEvent",
        primaryjoin="and_(CanonicalPayment.tenant_id == FinancialEvent.tenant_id, CanonicalPayment.id == FinancialEvent.canonical_payment_id)",
        viewonly=True,
    )
    __table_args__ = scoped("canonical_payments")


class PaymentReference(Identity, TenantOwned, Base):
    __tablename__ = "payment_references"
    canonical_payment_id: Mapped[UUID]
    provider_id: Mapped[UUID]
    provider_reference: Mapped[str] = mapped_column(String(255))
    merchant_order_id: Mapped[str | None] = mapped_column(String(255))
    reference_type: Mapped[str] = mapped_column(String(50))
    payment: Mapped["CanonicalPayment"] = relationship(
        "CanonicalPayment",
        primaryjoin="and_(PaymentReference.tenant_id == CanonicalPayment.tenant_id, PaymentReference.canonical_payment_id == CanonicalPayment.id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("payment_references"),
        fk("canonical_payments", "canonical_payment_id"),
        fk("providers", "provider_id"),
        UniqueConstraint(
            "tenant_id", "provider_id", "reference_type", "provider_reference"
        ),
        UniqueConstraint("tenant_id", "id", "canonical_payment_id"),
    )


class EventPaymentReference(Identity, TenantOwned, Base):
    __tablename__ = "event_payment_references"
    financial_event_id: Mapped[UUID]
    payment_reference_id: Mapped[UUID]
    canonical_payment_id: Mapped[UUID]
    reference: Mapped["PaymentReference"] = relationship(
        "PaymentReference",
        primaryjoin="and_(EventPaymentReference.tenant_id == PaymentReference.tenant_id, EventPaymentReference.payment_reference_id == PaymentReference.id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("event_payment_references"),
        fk("financial_events", "financial_event_id", "canonical_payment_id"),
        fk("payment_references", "payment_reference_id", "canonical_payment_id"),
        UniqueConstraint("tenant_id", "financial_event_id", "payment_reference_id"),
    )
