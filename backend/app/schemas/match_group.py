from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import (
    Annotated,
    Currency,
    ExactDecimal,
    Exponent,
    PositiveMoney,
    ReadModel,
    WriteModel,
)

from app.models.enums import MatchStatus


class MatchMemberCreate(WriteModel):
    financial_event_id: UUID
    side: Literal["left", "right"]
    allocated_amount_minor: PositiveMoney
    currency: Currency
    currency_exponent: Exponent


class MatchGroupCreate(WriteModel):
    reconciliation_run_id: UUID
    match_status: MatchStatus
    matching_policy_version: Annotated[str, Field(min_length=1, max_length=100)]
    confidence: Annotated[ExactDecimal, Field(ge=0, le=1)] | None = None
    evidence: dict[str, Any]
    members: Annotated[list[MatchMemberCreate], Field(min_length=1)]


class MatchMemberRead(ReadModel, MatchMemberCreate):
    match_group_id: UUID
    reconciliation_run_id: UUID


class MatchGroupRead(ReadModel):
    financial_verification_status: str = "PENDING"
    matching_semantics: str = "relationship_only"
    reconciliation_run_id: UUID
    match_status: MatchStatus
    matching_policy_version: str
    confidence: Decimal | None
    evidence: dict[str, Any]
    members: list[MatchMemberRead]
    updated_at: datetime
