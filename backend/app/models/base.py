"""Shared typed columns and constraints; the Stage 1 metadata remains authoritative."""

from datetime import datetime
from uuid import UUID, uuid4
from sqlalchemy import (
    BigInteger,
    text,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, declared_attr, mapped_column
from app.database.base import Base


class Identity:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Updated:
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TenantOwned:
    @declared_attr
    def tenant_id(cls) -> Mapped[UUID]:
        return mapped_column(
            ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False
        )


def scoped(table: str) -> tuple:
    return (
        UniqueConstraint("tenant_id", "id", name=f"uq_{table}_tenant_id"),
        Index(f"ix_{table}_tenant_created", "tenant_id", "created_at", "id"),
    )


def fk(table: str, local: str, *extra: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id", local, *extra],
        [f"{table}.tenant_id", f"{table}.id", *[f"{table}.{c}" for c in extra]],
        ondelete="RESTRICT",
    )


def choice(column: str, values: list[str]) -> CheckConstraint:
    options = ",".join(repr(str(v)) for v in values)
    return CheckConstraint(f"{column} IN ({options})", name=f"{column}_values")


# ISO 4217 alphabetic code shape; active/historical code eligibility belongs to provider policy.
def money_constraints() -> tuple:
    return (
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_code"),
        CheckConstraint(
            "currency_exponent BETWEEN 0 AND 18", name="currency_exponent_range"
        ),
    )


class Snapshot:
    """Top-level transaction identity freezes membership across savepoints as well as commits."""

    write_transaction_id: Mapped[int] = mapped_column(
        BigInteger, server_default=text("txid_current()")
    )
