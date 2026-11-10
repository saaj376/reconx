"""Protected Stage 4 API contracts; no source bodies or administrative bypass flags."""
from datetime import datetime
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.schemas.common import Page

class View(BaseModel):
    model_config=ConfigDict(from_attributes=True)

class NormalizeRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_key: UUID
    mapping_version: str = Field(default='v1',pattern=r'^[A-Za-z0-9_.-]{1,50}$')
    reason: str = Field(default='Normalization requested',min_length=1,max_length=500)
    payment_reference_id: UUID | None = None

class BatchRequest(NormalizeRequest):
    raw_event_ids: list[UUID] = Field(min_length=1,max_length=100)
    @field_validator('raw_event_ids')
    @classmethod
    def unique_ids(cls,ids):
        if len(ids)!=len(set(ids)):
            raise ValueError('Duplicate source IDs in batch')
        return ids

class JobView(View):
    id: UUID
    tenant_id: UUID
    provider_id: UUID
    raw_event_id: UUID
    mapping_id: UUID
    payment_reference_id: UUID | None
    request_key: UUID
    actor_id: str
    reason: str
    engine_version: str
    policy_version: str
    currency_version: str
    status: str
    retry_count: int
    next_retry_at: datetime | None
    completed_at: datetime | None
    last_error: str | None
    created_at: datetime

class BatchView(BaseModel):
    jobs: list[JobView]

class AttemptView(View):
    id: UUID
    tenant_id: UUID
    job_id: UUID
    raw_event_id: UUID
    provider_id: UUID
    canonical_event_id: UUID | None
    previous_attempt_id: UUID | None
    attempt_number: int
    outcome: str
    output: dict[str,Any] | None
    output_hash: str
    output_changed: bool | None
    provenance: dict[str,Any]
    created_at: datetime

class FindingView(View):
    id: UUID
    raw_event_id: UUID
    attempt_id: UUID
    provider_id: UUID
    rule_id: str
    rule_version: str
    code: str
    severity: str
    field: str
    message: str
    created_at: datetime
    validation_status: str

class AttemptDetail(BaseModel):
    attempt: AttemptView
    findings: list[FindingView]

class MappingView(View):
    id: UUID
    provider_id: UUID
    adapter: str
    mapping_version: str
    schema_version: str
    definition: dict[str,Any]
    definition_hash: str
    created_at: datetime

class ProviderView(BaseModel):
    id: UUID
    name: str
    adapter_type: str
    status: str
    supported_mappings: list[dict[str,Any]]

class SchemaView(BaseModel):
    schemas: list[dict[str,Any]]

class RuleView(BaseModel):
    id: str
    version: str
    category: str
    description: str

class QuarantineView(View):
    id: UUID
    tenant_id: UUID
    attempt_id: UUID
    raw_event_id: UUID
    provider_id: UUID
    status: str
    created_at: datetime

class ReviewRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action: Literal['acknowledge','needs_mapping']
    reason: str = Field(min_length=1,max_length=500)

class ReviewView(View):
    id: UUID
    quarantine_id: UUID
    job_id: UUID | None
    actor_id: str
    action: str
    reason: str
    created_at: datetime

class QuarantineDetail(BaseModel):
    record: QuarantineView
    validation: AttemptDetail

class QualitySummary(BaseModel):
    total_attempts: int
    accepted: int
    accepted_with_warnings: int
    quarantined: int
    rejected: int
    pending_jobs: int
    failed_jobs: int
    open_quarantine: int

class ProviderQuality(BaseModel):
    provider_id: UUID
    outcome: str
    count: int

class ErrorQuality(BaseModel):
    code: str
    severity: str
    rule_id: str
    count: int
