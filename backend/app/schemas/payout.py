from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import (
    Currency,
    Exponent,
    Name,
    NonnegativeMoney,
    PositiveMoney,
    ReadModel,
    WriteModel,
)


class PayoutCreate(WriteModel):
    provider_id: UUID
    external_payout_reference: Name
    destination_reference: Name
    amount_minor: NonnegativeMoney
    currency: Currency
    currency_exponent: Exponent
    status: Literal["recorded", "pending", "completed", "failed", "reversed"] = (
        "recorded"
    )
    initiated_at: AwareDatetime
    completed_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def completion_order(self):
        if self.completed_at is not None and self.completed_at < self.initiated_at:
            raise ValueError("Payout completion precedes initiation")
        return self


class PayoutRead(ReadModel, PayoutCreate):
    pass


class PayoutAllocationCreate(WriteModel):
    payout_id: UUID
    settlement_batch_id: UUID
    allocated_amount_minor: PositiveMoney
    currency: Currency
    currency_exponent: Exponent


class PayoutAllocationRead(ReadModel, PayoutAllocationCreate):
    pass
