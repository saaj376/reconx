from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import Annotated, Name, ReadModel, WriteModel


class CanonicalPaymentCreate(WriteModel):
    description: str | None = None


class CanonicalPaymentRead(ReadModel, CanonicalPaymentCreate):
    pass


class PaymentReferenceCreate(WriteModel):
    canonical_payment_id: UUID
    provider_id: UUID
    provider_reference: Name
    merchant_order_id: Name | None = None
    reference_type: Annotated[str, Field(min_length=1, max_length=50)]


class PaymentReferenceRead(ReadModel, PaymentReferenceCreate):
    pass


class EventPaymentReferenceCreate(WriteModel):
    financial_event_id: UUID
    payment_reference_id: UUID
    canonical_payment_id: UUID


class EventPaymentReferenceRead(ReadModel, EventPaymentReferenceCreate):
    pass
