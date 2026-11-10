from __future__ import annotations
from datetime import datetime
from uuid import UUID
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from typing import Any
from sqlalchemy.orm import Mapped, mapped_column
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

from app.models.enums import DiscrepancyCategory


class Discrepancy(Identity, Updated, TenantOwned, Base):
    __tablename__ = "discrepancies"
    deduplication_key: Mapped[str | None] = mapped_column(String(64))
    discrepancy_type: Mapped[str | None] = mapped_column(String(50))
    rule_id: Mapped[str | None] = mapped_column(String(100))
    rule_version: Mapped[str | None] = mapped_column(String(40))
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default='{}')
    match_group_id: Mapped[UUID | None]
    reconciliation_run_id: Mapped[UUID]
    category: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(20))
    amount_delta_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(3))
    currency_exponent: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="open")
    description: Mapped[str] = mapped_column(Text)
    assigned_to: Mapped[str | None] = mapped_column(String(255))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        *scoped("discrepancies"),
        UniqueConstraint("tenant_id", "deduplication_key"),
        *money_constraints(),
        fk("reconciliation_runs", "reconciliation_run_id"),
        fk("match_groups", "match_group_id", "reconciliation_run_id"),
        choice("category", list(DiscrepancyCategory)),
        choice("severity", ["low", "medium", "high", "critical"]),
        choice("status", ["open", "investigating", "resolved", "dismissed"]),
        CheckConstraint(
            "(amount_delta_minor IS NULL AND currency IS NULL AND currency_exponent IS NULL) OR (amount_delta_minor IS NOT NULL AND currency IS NOT NULL AND currency_exponent IS NOT NULL)",
            name="delta_currency_required",
        ),
        CheckConstraint(
            "(status IN ('resolved', 'dismissed')) = (resolved_at IS NOT NULL)",
            name="resolution_timestamp",
        ),
        Index("ix_discrepancies_status", "tenant_id", "status", "severity"),
    )
