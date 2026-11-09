from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import Annotated, ConfigDict, WriteModel


class TenantCreate(WriteModel):
    display_name: Annotated[str, Field(min_length=1, max_length=200)]
    slug: Annotated[str, Field(max_length=100, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    settings: dict[str, Any] = Field(default_factory=dict)


class TenantPatch(WriteModel):
    display_name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    status: Literal["active", "suspended", "archived"] | None = None


class TenantRead(TenantCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    status: str
    created_at: datetime
    updated_at: datetime
