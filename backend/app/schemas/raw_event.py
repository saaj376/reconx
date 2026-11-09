from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import (
    Annotated,
    ConfigDict,
    Name,
    ReadModel,
    Version,
    WriteModel,
)


class RawEventCreate(WriteModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    provider_id: UUID
    provider_event_id: Name | None = None
    payload: dict[str, Any]
    original_body: str | None = None
    source_endpoint: Annotated[str, Field(min_length=1, max_length=500)]
    ingestion_method: Literal["manual", "webhook", "batch"] = "manual"
    source_batch_reference: Name | None = None
    schema_version: Version


class RawEventRead(ReadModel, RawEventCreate):
    payload_hash: str
    hash_method: str
    received_at: datetime
    processing_status: str
