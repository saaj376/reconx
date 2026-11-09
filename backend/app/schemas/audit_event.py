from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import Annotated, BaseModel, ConfigDict, WriteModel


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    tenant_id: UUID | None
    financial_event_id: UUID | None
    actor_id: str
    actor_type: str
    action: str
    target_type: str
    target_id: UUID
    before_state: dict[str, Any] | None
    after_state: dict[str, Any] | None
    metadata: dict[str, Any] = Field(validation_alias="event_metadata")
    occurred_at: datetime
    created_at: datetime


class AuditEventCreate(WriteModel):
    """Internal-only audit append contract; actor and tenant always come from context."""

    action: Annotated[str, Field(min_length=1, max_length=100)]
    target_type: Annotated[str, Field(min_length=1, max_length=100)]
    target_id: UUID
    financial_event_id: UUID | None = None
    before_state: dict[str, Any] | None = None
    after_state: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
