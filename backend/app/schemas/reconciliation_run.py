from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import AwareDatetime, Field, model_validator
from app.schemas.common import Annotated, Name, ReadModel, WriteModel


class ReconciliationRunCreate(WriteModel):
    run_reference: Name
    input_snapshot: dict[str, Any]
    input_event_ids: Annotated[list[UUID], Field(min_length=1)]
    engine_version: Annotated[str, Field(min_length=1, max_length=100)]
    policy_version: Annotated[str, Field(min_length=1, max_length=100)]
    status: Literal["recorded", "running", "completed", "failed"] = "recorded"
    started_at: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def ordered(self):
        if len(set(self.input_event_ids)) != len(self.input_event_ids):
            raise ValueError("Duplicate run input events")
        if self.completed_at is not None and (
            self.started_at is None or self.completed_at < self.started_at
        ):
            raise ValueError("Invalid run completion timestamp")
        return self


class RunInputRead(ReadModel):
    reconciliation_run_id: UUID
    financial_event_id: UUID


class ReconciliationRunRead(ReadModel):
    run_reference: str
    input_snapshot: dict[str, Any]
    engine_version: str
    policy_version: str
    status: str
    started_at: datetime | None
    completed_at: datetime | None
    inputs: list[RunInputRead]
