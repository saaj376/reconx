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
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import (
    Base,
    Identity,
    TenantOwned,
    scoped,
    fk,
    money_constraints,
    Snapshot,
)


class LedgerJournal(Snapshot, Identity, TenantOwned, Base):
    """An atomic, single-currency balanced journal, immutable once inserted."""

    __tablename__ = "ledger_journals"
    transaction_reference: Mapped[str] = mapped_column(String(255))
    currency: Mapped[str] = mapped_column(String(3))
    currency_exponent: Mapped[int] = mapped_column(Integer)
    entries: Mapped[list["LedgerEntry"]] = relationship(
        "LedgerEntry",
        primaryjoin="and_(LedgerJournal.tenant_id == LedgerEntry.tenant_id, LedgerJournal.id == LedgerEntry.journal_id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("ledger_journals"),
        *money_constraints(),
        UniqueConstraint("tenant_id", "transaction_reference"),
        UniqueConstraint("tenant_id", "id", "currency", "currency_exponent"),
    )


class LedgerEntry(Identity, TenantOwned, Base):
    __tablename__ = "ledger_entries"
    journal_id: Mapped[UUID]
    raw_event_id: Mapped[UUID | None]
    account_reference: Mapped[str] = mapped_column(String(255))
    transaction_reference: Mapped[str] = mapped_column(String(255))
    debit_minor: Mapped[int] = mapped_column(BigInteger)
    credit_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    currency_exponent: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    journal: Mapped["LedgerJournal"] = relationship(
        "LedgerJournal",
        primaryjoin="and_(LedgerEntry.tenant_id == LedgerJournal.tenant_id, LedgerEntry.journal_id == LedgerJournal.id)",
        viewonly=True,
    )
    __table_args__ = (
        *scoped("ledger_entries"),
        *money_constraints(),
        fk("ledger_journals", "journal_id", "currency", "currency_exponent"),
        fk("raw_events", "raw_event_id"),
        CheckConstraint(
            "(debit_minor > 0 AND credit_minor = 0) OR (credit_minor > 0 AND debit_minor = 0)",
            name="one_positive_side",
        ),
        Index("ix_ledger_entries_journal", "tenant_id", "journal_id"),
    )
