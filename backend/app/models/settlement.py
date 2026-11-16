from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models import FinancialEvent, PayoutAllocation
from datetime import datetime
from uuid import UUID
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Integer,
    String,
    UniqueConstraint,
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


class SettlementBatch(Identity, Updated, TenantOwned, Base):
    __tablename__ = "settlement_batches"
    provider_id: Mapped[UUID]
    raw_event_id: Mapped[UUID | None]
    external_batch_reference: Mapped[str] = mapped_column(String(255))
    settlement_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    settlement_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    gross_amount_minor: Mapped[int] = mapped_column(BigInteger)
    fee_amount_minor: Mapped[int] = mapped_column(BigInteger)
    tax_amount_minor: Mapped[int] = mapped_column(BigInteger)
    refund_amount_minor: Mapped[int] = mapped_column(BigInteger)
    adjustment_amount_minor: Mapped[int] = mapped_column(BigInteger)
    chargeback_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    chargeback_reversal_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    capture_reversal_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    refund_reversal_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    reserve_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    reserve_release_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    reserve_adjustment_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    net_amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    currency_exponent: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="recorded")
    events: Mapped[list["SettlementEventAllocation"]] = relationship(
        "SettlementEventAllocation",
        primaryjoin="and_(SettlementBatch.tenant_id == SettlementEventAllocation.tenant_id, SettlementBatch.id == SettlementEventAllocation.settlement_batch_id)",
        viewonly=True,
    )
    payout_allocations: Mapped[list["PayoutAllocation"]] = relationship(
        "PayoutAllocation",
        primaryjoin="and_(SettlementBatch.tenant_id == PayoutAllocation.tenant_id, SettlementBatch.id == PayoutAllocation.settlement_batch_id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("settlement_batches"),
        *money_constraints(),
        fk("providers", "provider_id"),
        fk("raw_events", "raw_event_id", "provider_id"),
        UniqueConstraint("tenant_id", "provider_id", "external_batch_reference"),
        UniqueConstraint("tenant_id", "id", "currency", "currency_exponent"),
        CheckConstraint(
            "settlement_period_end >= settlement_period_start", name="period_order"
        ),
        CheckConstraint(
            "gross_amount_minor >= 0 AND fee_amount_minor >= 0 AND tax_amount_minor >= 0 AND refund_amount_minor >= 0 AND net_amount_minor >= 0",
            name="nonnegative_components",
        ),
        CheckConstraint("chargeback_amount_minor >= 0 AND chargeback_reversal_amount_minor >= 0 AND capture_reversal_amount_minor >= 0 AND refund_reversal_amount_minor >= 0 AND reserve_amount_minor >= 0 AND reserve_release_amount_minor >= 0", name="nonnegative_integrity_components"),
        choice("status", ["recorded", "pending", "completed", "failed"]),
    )


class SettlementEventAllocation(Identity, TenantOwned, Base):
    """Magnitude allocation of an explicit event component; no settlement formula is implied."""

    __tablename__ = "settlement_event_allocations"
    settlement_batch_id: Mapped[UUID]
    financial_event_id: Mapped[UUID]
    component: Mapped[str] = mapped_column(String(20))
    allocated_amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    currency_exponent: Mapped[int] = mapped_column(Integer)
    event: Mapped["FinancialEvent"] = relationship(
        "FinancialEvent",
        primaryjoin="and_(SettlementEventAllocation.tenant_id == FinancialEvent.tenant_id, SettlementEventAllocation.financial_event_id == FinancialEvent.id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("settlement_event_allocations"),
        *money_constraints(),
        fk(
            "settlement_batches", "settlement_batch_id", "currency", "currency_exponent"
        ),
        fk("financial_events", "financial_event_id", "currency", "currency_exponent"),
        UniqueConstraint("tenant_id", "settlement_batch_id", "financial_event_id"),
        CheckConstraint("allocated_amount_minor > 0", name="positive_allocation"),
        choice("component", ["gross", "fee", "tax", "refund", "adjustment", "net", "chargeback", "chargeback_reversal", "capture_reversal", "refund_reversal", "reserve", "reserve_release", "reserve_adjustment"]),
    )
