from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import (
    Annotated,
    Currency,
    Exponent,
    Name,
    NonnegativeMoney,
    ReadModel,
    WriteModel,
)


class LedgerLine(WriteModel):
    raw_event_id: UUID | None = None
    financial_event_id: UUID | None = None
    account_reference: Name
    debit_minor: NonnegativeMoney
    credit_minor: NonnegativeMoney
    description: str
    occurred_at: AwareDatetime

    @model_validator(mode="after")
    def one_side(self):
        if not (
            (self.debit_minor > 0 and self.credit_minor == 0)
            or (self.credit_minor > 0 and self.debit_minor == 0)
        ):
            raise ValueError("Exactly one side of a ledger line must be positive")
        return self


class LedgerJournalCreate(WriteModel):
    posting_status: Literal["recorded", "pending", "completed", "failed"] = "recorded"
    reversal_of_id: UUID | None = None
    transaction_reference: Name
    currency: Currency
    currency_exponent: Exponent
    entries: Annotated[list[LedgerLine], Field(min_length=2)]

    @model_validator(mode="after")
    def balanced(self):
        if sum(e.debit_minor for e in self.entries) != sum(
            e.credit_minor for e in self.entries
        ):
            raise ValueError("Journal debits and credits must balance")
        return self


class LedgerEntryRead(ReadModel, LedgerLine):
    journal_id: UUID
    transaction_reference: str
    currency: str
    currency_exponent: int


class LedgerJournalRead(ReadModel):
    posting_status: str
    reversal_of_id: UUID | None
    transaction_reference: str
    currency: str
    currency_exponent: int
    entries: list[LedgerEntryRead]
