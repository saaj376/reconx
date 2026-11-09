"""Strict write contracts exclude tenant and actor identity supplied by untrusted clients."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, TypeVar
from uuid import UUID
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def reject_float(value: Any) -> Any:
    if isinstance(value, (float, bool)):
        raise ValueError("Supply a decimal string or integer, never a binary float")
    return value


MoneyInt = Annotated[int, Field(strict=True, ge=-(2**63), le=2**63 - 1)]
PositiveMoney = Annotated[MoneyInt, Field(gt=0)]
NonnegativeMoney = Annotated[MoneyInt, Field(ge=0)]
ExactDecimal = Annotated[
    Decimal, BeforeValidator(reject_float), Field(allow_inf_nan=False)
]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Exponent = Annotated[int, Field(strict=True, ge=0, le=18)]
Name = Annotated[str, Field(min_length=1, max_length=255)]
Version = Annotated[str, Field(min_length=1, max_length=50)]


class WriteModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    tenant_id: UUID
    created_at: datetime


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
