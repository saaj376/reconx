from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models import RawEvent, Tenant
from sqlalchemy import CheckConstraint, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, Identity, Updated, TenantOwned, scoped, choice


class Provider(Identity, Updated, TenantOwned, Base):
    """A tenant's versioned source definition; credentials are never stored here."""

    __tablename__ = "providers"
    name: Mapped[str] = mapped_column(String(100))
    provider_type: Mapped[str] = mapped_column(String(50))
    adapter_type: Mapped[str] = mapped_column(String(100))
    configuration_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="active")
    tenant: Mapped["Tenant"] = relationship("Tenant", viewonly=True)
    raw_events: Mapped[list["RawEvent"]] = relationship(
        "RawEvent",
        primaryjoin="and_(Provider.tenant_id == RawEvent.tenant_id, Provider.id == RawEvent.provider_id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("providers"),
        UniqueConstraint("tenant_id", "name", "configuration_version"),
        CheckConstraint(
            "name = lower(name) AND length(trim(name)) > 0", name="normalized_name"
        ),
        CheckConstraint("configuration_version > 0", name="positive_version"),
        choice("status", ["active", "disabled", "retired"]),
    )
