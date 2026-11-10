from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import (
    Currency,
    Exponent,
    MoneyInt,
    Name,
    NonnegativeMoney,
    PositiveMoney,
    ReadModel,
    WriteModel,
)


class SettlementCreate(WriteModel):
    provider_id: UUID
    raw_event_id: UUID | None = None
    external_batch_reference: Name
    settlement_period_start: AwareDatetime
    settlement_period_end: AwareDatetime
    gross_amount_minor: NonnegativeMoney
    fee_amount_minor: NonnegativeMoney
    tax_amount_minor: NonnegativeMoney
    refund_amount_minor: NonnegativeMoney
    adjustment_amount_minor: MoneyInt
    chargeback_amount_minor: NonnegativeMoney | None = None
    chargeback_reversal_amount_minor: NonnegativeMoney | None = None
    capture_reversal_amount_minor: NonnegativeMoney | None = None
    refund_reversal_amount_minor: NonnegativeMoney | None = None
    reserve_amount_minor: NonnegativeMoney | None = None
    reserve_release_amount_minor: NonnegativeMoney | None = None
    reserve_adjustment_amount_minor: MoneyInt | None = None
    net_amount_minor: NonnegativeMoney
    currency: Currency
    currency_exponent: Exponent
    status: Literal["recorded", "pending", "completed", "failed"] = "recorded"

    @model_validator(mode="after")
    def period_order(self):
        if self.settlement_period_end < self.settlement_period_start:
            raise ValueError("Settlement period end precedes start")
        return self


class SettlementRead(ReadModel, SettlementCreate):
    updated_at: datetime


class SettlementAllocationCreate(WriteModel):
    settlement_batch_id: UUID
    financial_event_id: UUID
    component: Literal["gross", "fee", "tax", "refund", "adjustment", "net", "chargeback", "chargeback_reversal", "capture_reversal", "refund_reversal", "reserve", "reserve_release", "reserve_adjustment"]
    allocated_amount_minor: PositiveMoney
    currency: Currency
    currency_exponent: Exponent


class SettlementAllocationRead(ReadModel, SettlementAllocationCreate):
    pass
