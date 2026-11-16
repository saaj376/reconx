from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models import FinancialEvent, Provider
from typing import Any
from sqlalchemy import CheckConstraint, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, Identity, Updated, choice


class Tenant(Identity, Updated, Base):
    """Organization boundary; provisioning is operator-only."""

    __tablename__ = "tenants"
    display_name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    providers: Mapped[list["Provider"]] = relationship("Provider", viewonly=True)
    financial_events: Mapped[list["FinancialEvent"]] = relationship(
        "FinancialEvent", viewonly=True
    )
    __table_args__ = (
        CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="slug_format"),
        choice("status", ["active", "suspended", "archived"]),
    )
