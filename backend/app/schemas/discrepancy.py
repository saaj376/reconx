from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import Currency, Exponent, MoneyInt, Name, ReadModel, WriteModel

from app.models.enums import DiscrepancyCategory


class DiscrepancyCreate(WriteModel):
    match_group_id: UUID | None = None
    reconciliation_run_id: UUID
    category: DiscrepancyCategory
    severity: Literal["low", "medium", "high", "critical"]
    amount_delta_minor: MoneyInt | None = None
    currency: Currency | None = None
    currency_exponent: Exponent | None = None
    description: str
    assigned_to: Name | None = None

    @model_validator(mode="after")
    def delta_currency(self):
        present = [
            self.amount_delta_minor is not None,
            self.currency is not None,
            self.currency_exponent is not None,
        ]
        if any(present) and not all(present):
            raise ValueError(
                "A monetary delta requires amount, currency, and exponent together"
            )
        return self


class DiscrepancyPatch(WriteModel):
    status: Literal["open", "investigating", "resolved", "dismissed"]
    assigned_to: Name | None = None


class DiscrepancyRead(ReadModel, DiscrepancyCreate):
    status: str
    resolved_at: datetime | None
    updated_at: datetime
