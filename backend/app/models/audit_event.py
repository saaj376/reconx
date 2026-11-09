from __future__ import annotations
from datetime import datetime
from uuid import UUID
from typing import Any
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, Identity, fk, choice


class AuditEvent(Identity, Base):
    """Append-only history. Nullable tenant is limited to explicit system lifecycle events."""

    __tablename__ = "audit_events"
    tenant_id: Mapped[UUID | None] = mapped_column()
    financial_event_id: Mapped[UUID | None]
    actor_id: Mapped[str] = mapped_column(String(255))
    actor_type: Mapped[str] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(100))
    target_type: Mapped[str] = mapped_column(String(100))
    target_id: Mapped[UUID]
    before_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    event_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        fk("financial_events", "financial_event_id"),
        CheckConstraint(
            "tenant_id IS NOT NULL OR (actor_type = 'system' AND action IN ('system.startup', 'system.shutdown') AND financial_event_id IS NULL)",
            name="system_scope_only",
        ),
        choice("actor_type", ["user", "service", "system"]),
        Index(
            "ix_audit_events_target",
            "tenant_id",
            "target_type",
            "target_id",
            "occurred_at",
        ),
        Index("ix_audit_events_financial", "tenant_id", "financial_event_id"),
    )
