"""Versioned deterministic policy and immutable input/output contracts."""
from datetime import datetime
from typing import Literal
from uuid import UUID
from app.schemas.common import Currency
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator

ENGINE_VERSION = 'matching-1.0.0'
STATES = ['matched','partially_matched','unmatched','ambiguous','conflict','pending_review','excluded']
REFERENCE_FIELDS = ['provider_transaction_id','provider_event_id','payment_reference','parent_transaction_reference',
                    'settlement_batch_reference','payout_reference','internal_ledger_reference','merchant_order_id']

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

class ReferenceBridge(Strict):
    source_provider_id: UUID
    target_provider_id: UUID
    source_field: Literal['provider_transaction_id','provider_event_id','payment_reference','parent_transaction_reference','settlement_batch_reference','payout_reference','internal_ledger_reference']
    target_field: Literal['provider_transaction_id','provider_event_id','payment_reference','parent_transaction_reference','settlement_batch_reference','payout_reference','internal_ledger_reference']
    namespace: str = Field(min_length=1,max_length=100)
    guaranteed: Literal[True] = True
    batch_identity: bool = False

class Policy(Strict):
    name: str = Field(default='strict',pattern=r'^[a-zA-Z0-9_.-]{1,60}$')
    version: str = Field(default='v1',pattern=r'^[a-zA-Z0-9_.-]{1,40}$')
    allocation_scope: str = Field(default='provider_ledger',pattern=r'^[a-zA-Z0-9_.-]{1,80}$')
    bridges: list[ReferenceBridge] = Field(default_factory=list,max_length=50)
    allowed_event_pairs: list[tuple[str,str]] = Field(default_factory=list,max_length=32)
    provider_pairs: list[tuple[UUID,UUID]] = Field(default_factory=list,max_length=50)
    composite_fields: list[Literal['merchant_order_id','payment_reference','internal_ledger_reference']] = Field(default_factory=lambda:['merchant_order_id'],max_length=3)
    composite_auto_accept: bool = False
    composite_unique_business_key: bool = False
    amount_tolerance_minor: int = Field(default=0,ge=0,le=1000000,strict=True)
    exact_window_seconds: int = Field(default=0,ge=0,le=86400)
    time_window_seconds: int = Field(default=86400,ge=0,le=2678400)
    allow_partial: bool = False
    allow_batch: bool = False
    max_records: int = Field(default=2000,ge=1,le=10000)
    max_candidates_per_record: int = Field(default=50,ge=1,le=200)
    max_candidates: int = Field(default=10000,ge=1,le=100000)
    max_batch_records: int = Field(default=100,ge=2,le=500)

    @model_validator(mode='after')
    def coherent(self):
        from app.models.enums import EventType
        if self.exact_window_seconds>self.time_window_seconds:
            raise ValueError('Exact window exceeds temporal window')
        if self.composite_auto_accept and (not self.composite_unique_business_key or not self.composite_fields or not self.provider_pairs):
            raise ValueError('Automatic composite matching requires an explicit unique business key and provider pairs')
        if len(set(self.composite_fields))!=len(self.composite_fields):
            raise ValueError('Duplicate composite fields')
        for left,right in self.allowed_event_pairs:
            if left not in list(EventType) or right not in list(EventType):
                raise ValueError('Unsupported event type pair')
        return self

class Record(Strict):
    id: str
    tenant_id: str
    provider_id: str
    side: Literal['left','right']
    event_type: str
    amount_minor: int | None = Field(default=None,strict=True)
    currency: str
    exponent: int | None = Field(default=None,strict=True,ge=0,le=18)
    occurred_at: str | None
    lifecycle_status: str
    validation_status: str
    references: dict[str,str] = Field(default_factory=dict)
    canonical_payment_id: str | None = None
    original_timestamp: str | None = None
    source_timezone: str | None = None
    timestamp_semantics: str | None = None
    normalization_attempt_id: str | None = None
    available_minor: int = Field(ge=0,strict=True)
    exclusion: str | None = None

class RunRequest(Strict):
    request_key: UUID
    snapshot_revision: UUID | None = None
    source_event_ids: list[UUID] = Field(default_factory=list,max_length=10000)
    target_event_ids: list[UUID] = Field(default_factory=list,max_length=10000)
    source_dataset: str = Field(min_length=1,max_length=100)
    target_dataset: str = Field(min_length=1,max_length=100)
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    provider_ids: list[UUID] = Field(default_factory=list,max_length=100)
    currencies: list[Currency] = Field(default_factory=list,max_length=100)
    policy: Policy = Field(default_factory=Policy)

    @model_validator(mode='after')
    def distinct(self):
        ids=self.source_event_ids+self.target_event_ids
        if not ids:
            raise ValueError('A run requires at least one canonical input')
        if len(ids)!=len(set(ids)):
            raise ValueError('Each input must appear once on exactly one side')
        if len(ids)>self.policy.max_records:
            raise ValueError('Run exceeds configured record budget')
        if self.start_at and self.end_at and self.end_at<self.start_at:
            raise ValueError('Date range is reversed')
        return self
