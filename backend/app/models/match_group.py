from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models import Discrepancy, FinancialEvent
from decimal import Decimal
from uuid import UUID
from typing import Any
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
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
    Snapshot,
)

from app.models.enums import MatchStatus


class MatchGroup(Snapshot, Identity, Updated, TenantOwned, Base):
    @property
    def financial_verification_status(self):
        from app.financial_integrity.projections import latest_financial_status
        return latest_financial_status(self)

    __tablename__ = "match_groups"
    reconciliation_run_id: Mapped[UUID]
    match_status: Mapped[str] = mapped_column(String(20))
    matching_policy_version: Mapped[str] = mapped_column(String(100))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric())
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB)
    members: Mapped[list["MatchGroupEvent"]] = relationship(
        "MatchGroupEvent",
        primaryjoin="and_(MatchGroup.tenant_id == MatchGroupEvent.tenant_id, MatchGroup.id == MatchGroupEvent.match_group_id)",
        viewonly=True,
    )
    discrepancies: Mapped[list["Discrepancy"]] = relationship(
        "Discrepancy",
        primaryjoin="and_(MatchGroup.tenant_id == Discrepancy.tenant_id, MatchGroup.id == Discrepancy.match_group_id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("match_groups"),
        fk("reconciliation_runs", "reconciliation_run_id"),
        UniqueConstraint("tenant_id", "id", "reconciliation_run_id"),
        choice("match_status", list(MatchStatus)),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1 AND confidence <> 'NaN'::numeric",
            name="confidence_range",
        ),
    )


class MatchGroupEvent(Identity, TenantOwned, Base):
    """An amount on one side of a match, capped per event per historical run."""

    __tablename__ = "match_group_events"
    match_group_id: Mapped[UUID]
    reconciliation_run_id: Mapped[UUID]
    financial_event_id: Mapped[UUID]
    side: Mapped[str] = mapped_column(String(10))
    allocated_amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    currency_exponent: Mapped[int] = mapped_column(Integer)
    event: Mapped["FinancialEvent"] = relationship(
        "FinancialEvent",
        primaryjoin="and_(MatchGroupEvent.tenant_id == FinancialEvent.tenant_id, MatchGroupEvent.financial_event_id == FinancialEvent.id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("match_group_events"),
        *money_constraints(),
        fk("match_groups", "match_group_id", "reconciliation_run_id"),
        fk("financial_events", "financial_event_id", "currency", "currency_exponent"),
        ForeignKeyConstraint(
            ["tenant_id", "reconciliation_run_id", "financial_event_id"],
            [
                "run_input_events.tenant_id",
                "run_input_events.reconciliation_run_id",
                "run_input_events.financial_event_id",
            ],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "match_group_id", "financial_event_id"),
        CheckConstraint("allocated_amount_minor > 0", name="positive_allocation"),
        choice("side", ["left", "right"]),
    )
