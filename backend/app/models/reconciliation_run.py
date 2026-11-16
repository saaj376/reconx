from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models import FinancialEvent, MatchGroup
from datetime import datetime
from uuid import UUID
from typing import Any
from sqlalchemy import CheckConstraint, DateTime, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, Identity, TenantOwned, scoped, fk, choice, Snapshot


class ReconciliationRun(Snapshot, Identity, TenantOwned, Base):
    __tablename__ = "reconciliation_runs"
    run_reference: Mapped[str] = mapped_column(String(255))
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    engine_version: Mapped[str] = mapped_column(String(100))
    policy_version: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="recorded")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    match_groups: Mapped[list["MatchGroup"]] = relationship(
        "MatchGroup",
        primaryjoin="and_(ReconciliationRun.tenant_id == MatchGroup.tenant_id, ReconciliationRun.id == MatchGroup.reconciliation_run_id)",
        viewonly=True,
    )
    inputs: Mapped[list["RunInputEvent"]] = relationship(
        "RunInputEvent",
        primaryjoin="and_(ReconciliationRun.tenant_id == RunInputEvent.tenant_id, ReconciliationRun.id == RunInputEvent.reconciliation_run_id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("reconciliation_runs"),
        UniqueConstraint("tenant_id", "run_reference"),
        CheckConstraint(
            "completed_at IS NULL OR (started_at IS NOT NULL AND completed_at >= started_at)",
            name="completion_order",
        ),
        choice("status", ["recorded", "running", "completed", "failed"]),
    )


class RunInputEvent(Identity, TenantOwned, Base):
    """Explicit immutable snapshot membership, avoiding mutable query-based inputs."""

    __tablename__ = "run_input_events"
    reconciliation_run_id: Mapped[UUID]
    financial_event_id: Mapped[UUID]
    event: Mapped["FinancialEvent"] = relationship(
        "FinancialEvent",
        primaryjoin="and_(RunInputEvent.tenant_id == FinancialEvent.tenant_id, RunInputEvent.financial_event_id == FinancialEvent.id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("run_input_events"),
        fk("reconciliation_runs", "reconciliation_run_id"),
        fk("financial_events", "financial_event_id"),
        UniqueConstraint("tenant_id", "reconciliation_run_id", "financial_event_id"),
    )
