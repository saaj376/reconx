from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, StringConstraints, model_validator
from app.schemas.common import (
    Annotated,
    Currency,
    ExactDecimal,
    Exponent,
    MoneyInt,
    Name,
    ReadModel,
    Version,
    WriteModel,
)

from app.models.enums import EventType


class FinancialEventCreate(WriteModel):
    provider_id: UUID
    raw_event_id: UUID
    event_type: EventType
    lifecycle_status: Literal[
        "recorded", "pending", "completed", "failed", "reversed", "processing", "authorized", "captured", "cancelled", "partially_refunded", "refunded", "disputed", "unknown"
    ] = "recorded"
    amount_minor: MoneyInt | None = None
    amount_decimal: ExactDecimal
    original_amount: Annotated[
        str, StringConstraints(strip_whitespace=False, min_length=1, max_length=255)
    ]
    currency: Currency
    currency_exponent: Exponent | None = None
    occurred_at: AwareDatetime
    source_reference: Name
    canonical_payment_id: UUID | None = None
    parent_event_id: UUID | None = None
    schema_version: Version
    validation_status: Literal["pending", "valid", "invalid"] = "pending"

    @model_validator(mode="after")
    def exact_amounts(self):
        from decimal import localcontext, InvalidOperation

        try:
            original = Decimal(self.original_amount)
        except InvalidOperation:
            raise ValueError("original_amount must be a finite decimal string")
        if not original.is_finite() or original != self.amount_decimal:
            raise ValueError("original_amount must preserve the supplied decimal value")
        if (self.currency_exponent is None) != (self.amount_minor is None):
            raise ValueError(
                "amount_minor and currency_exponent must both be present or absent"
            )
        if self.currency_exponent is not None:
            with localcontext() as ctx:
                ctx.prec = max(
                    80,
                    len(self.amount_decimal.as_tuple().digits)
                    + self.currency_exponent
                    + 1,
                )
                if (
                    self.amount_decimal * (Decimal(10) ** self.currency_exponent)
                    != self.amount_minor
                ):
                    raise ValueError(
                        "amount_minor must exactly match the decimal and exponent"
                    )
        return self


class FinancialEventRead(ReadModel, FinancialEventCreate):
    ingested_at: datetime
    updated_at: datetime
