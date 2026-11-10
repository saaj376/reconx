"""Public workflow schemas deliberately exclude raw bodies, source blobs and credentials."""
from datetime import datetime
from typing import Generic, TypeVar, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

class View(BaseModel):
    model_config = ConfigDict(from_attributes=True)

class ImportOptions(BaseModel):
    model_config = ConfigDict(extra='forbid')
    records_key: str | None = Field(default=None, max_length=255)
    required_columns: list[str] = Field(default_factory=list, max_length=1000)
    allowed_columns: list[str] = Field(default_factory=list, max_length=1000)

class ImportView(View):
    id: UUID
    original_filename: str
    file_checksum: str
    total_rows: int
    accepted_rows: int
    duplicate_rows: int
    rejected_rows: int
    status: str

class JobView(View):
    id: UUID
    tenant_id: UUID
    provider_id: UUID
    source_type: str
    status: str
    attempt_count: int
    retry_count: int
    checkpoint: int
    generation: int
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    next_retry_at: datetime | None
    last_success_at: datetime | None
    last_error: str | None
    correlation_id: UUID
    import_job: ImportView | None = None

class EventView(View):
    id: UUID
    tenant_id: UUID
    provider_id: UUID
    external_event_id: str | None
    identity_rule: str
    payload_hash: str
    source_type: str
    raw_event_id: UUID
    job_id: UUID
    delivery_count: int
    first_received_at: datetime
    last_received_at: datetime
    status: str
    last_error: str | None

class DeliveryView(View):
    id: UUID
    event_id: UUID | None
    submission_job_id: UUID | None
    row_number: int | None
    outcome: str
    payload_hash: str
    correlation_id: UUID
    created_at: datetime

class ErrorView(View):
    id: UUID
    job_id: UUID
    row_number: int | None
    attempt: int
    code: str
    message: str
    retryable: bool
    created_at: datetime

class AttemptView(View):
    id: UUID
    job_id: UUID
    attempt: int
    generation: int
    outcome: str
    created_at: datetime
    finished_at: datetime | None

class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_key: UUID
    reason: str = Field(min_length=1, max_length=500)

class ReplayView(View):
    id: UUID
    job_id: UUID
    request_key: UUID
    generation: int
    actor_id: str
    reason: str
    created_at: datetime

class Accepted(BaseModel):
    event_id: UUID
    job_id: UUID
    outcome: Literal['accepted', 'duplicate', 'conflict']

T = TypeVar('T')
class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int

class QueueStatus(BaseModel):
    pending: int
    queued: int
    processing: int
    retry_pending: int
    dead_letter: int
    redis_available: bool
    worker_healthy: bool
    last_success_at: datetime | None

class Metrics(BaseModel):
    received: int
    accepted: int
    duplicates: int
    rejected: int
    failed_attempts: int
    retry_count: int
    dead_letter_count: int
    average_processing_seconds: float | None
    import_completion_rate: float | None
    queue_depth: int
    last_success_at: datetime | None

class IngestionHealth(BaseModel):
    database: bool
    redis: bool
    worker: bool
