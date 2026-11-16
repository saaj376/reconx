from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models import SettlementBatch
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
    TenantOwned,
    scoped,
    fk,
    choice,
    money_constraints,
)


class Payout(Identity, TenantOwned, Base):
    __tablename__ = "payouts"
    provider_id: Mapped[UUID]
    raw_event_id: Mapped[UUID | None]
    reversal_of_id: Mapped[UUID | None]
    adjustment_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    adjustment_reason: Mapped[str | None] = mapped_column(String(500))
    external_payout_reference: Mapped[str] = mapped_column(String(255))
    destination_reference: Mapped[str] = mapped_column(String(255))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    currency_exponent: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="recorded")
    initiated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    allocations: Mapped[list["PayoutAllocation"]] = relationship(
        "PayoutAllocation",
        primaryjoin="and_(Payout.tenant_id == PayoutAllocation.tenant_id, Payout.id == PayoutAllocation.payout_id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("payouts"),
        *money_constraints(),
        fk("providers", "provider_id"),
        fk("raw_events", "raw_event_id", "provider_id"),
        fk("payouts", "reversal_of_id"),
        CheckConstraint("reversal_of_id IS NULL OR reversal_of_id <> id", name="no_self_payout_reversal"),
        UniqueConstraint("tenant_id", "provider_id", "external_payout_reference"),
        UniqueConstraint("tenant_id", "id", "currency", "currency_exponent"),
        CheckConstraint("amount_minor >= 0", name="nonnegative_amount"),
        CheckConstraint(
            "completed_at IS NULL OR completed_at >= initiated_at",
            name="completion_order",
        ),
        choice("status", ["recorded", "pending", "completed", "failed", "reversed"]),
    )


class PayoutAllocation(Identity, TenantOwned, Base):
    __tablename__ = "payout_allocations"
    payout_id: Mapped[UUID]
    settlement_batch_id: Mapped[UUID]
    allocated_amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    currency_exponent: Mapped[int] = mapped_column(Integer)
    payout: Mapped["Payout"] = relationship(
        "Payout",
        primaryjoin="and_(PayoutAllocation.tenant_id == Payout.tenant_id, PayoutAllocation.payout_id == Payout.id)",
        viewonly=True,
    )
    batch: Mapped["SettlementBatch"] = relationship(
        "SettlementBatch",
        primaryjoin="and_(PayoutAllocation.tenant_id == SettlementBatch.tenant_id, PayoutAllocation.settlement_batch_id == SettlementBatch.id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("payout_allocations"),
        *money_constraints(),
        fk("payouts", "payout_id", "currency", "currency_exponent"),
        fk(
            "settlement_batches", "settlement_batch_id", "currency", "currency_exponent"
        ),
        UniqueConstraint("tenant_id", "payout_id", "settlement_batch_id"),
        CheckConstraint("allocated_amount_minor > 0", name="positive_allocation"),
    )
