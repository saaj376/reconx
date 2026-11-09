from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import Annotated, ReadModel, WriteModel


class ProviderCreate(WriteModel):
    name: Annotated[
        str, Field(min_length=1, max_length=100, pattern=r"^[a-z0-9][a-z0-9 _-]*$")
    ]
    provider_type: Annotated[str, Field(min_length=1, max_length=50)]
    adapter_type: Annotated[str, Field(min_length=1, max_length=100)]
    configuration_version: Annotated[int, Field(strict=True, gt=0)] = 1


class ProviderPatch(WriteModel):
    status: Literal["active", "disabled", "retired"]


class ProviderRead(ReadModel, ProviderCreate):
    status: str
    updated_at: datetime
