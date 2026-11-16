"""Strict public contracts. Tenant, actor, policies and credentials are never caller inputs."""
from datetime import date as CalendarDate
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)


class PageInput(Strict):
    cursor: str | None = Field(default=None, max_length=512)
    page_size: int = Field(default=25, ge=1, le=50, strict=True)


class TransactionsInput(PageInput):
    provider_id: UUID | None = None
    transaction_id: UUID | None = None
    payment_reference: str | None = Field(default=None, min_length=1, max_length=255)
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    transaction_status: Literal['recorded','pending','completed','failed','reversed','processing','authorized','captured','cancelled','partially_refunded','refunded','disputed','unknown'] | None = None
    currency: str | None = Field(default=None, pattern=r'^[A-Z]{3}$')
    minimum_minor: int | None = Field(default=None, strict=True, ge=-(2**63), le=2**63-1)
    maximum_minor: int | None = Field(default=None, strict=True, ge=-(2**63), le=2**63-1)

    @model_validator(mode='after')
    def ordered(self):
        if self.start and self.end and self.start >= self.end:
            raise ValueError('Increasing date range required')
        if self.minimum_minor is not None and self.maximum_minor is not None and self.minimum_minor > self.maximum_minor:
            raise ValueError('Increasing amount range required')
        return self


class TransactionInput(Strict):
    transaction_id: UUID


class FindingsInput(PageInput):
    evidence_kind: Literal["financial_checks","anomalies"] = "financial_checks"
    reconciliation_run_id: UUID | None = None
    transaction_id: UUID | None = None
    provider_id: UUID | None = None


class ReconcileInput(Strict):
    operation: Literal['inspect','preview','request'] = 'inspect'
    reconciliation_run_id: UUID | None = None
    request_key: UUID | None = None
    source_event_ids: list[UUID] = Field(default_factory=list, max_length=200)
    target_event_ids: list[UUID] = Field(default_factory=list, max_length=200)
    authorize_execution: bool = Field(default=False, strict=True)

    @model_validator(mode='after')
    def coherent(self):
        ids=self.source_event_ids+self.target_event_ids
        if len(ids)>200 or len(ids)!=len(set(ids)):
            raise ValueError('At most 200 distinct canonical inputs')
        if self.operation=='inspect':
            if not self.reconciliation_run_id or ids or self.request_key:
                raise ValueError('Inspect requires only an existing run ID')
        elif self.reconciliation_run_id or not ids:
            raise ValueError('Preview/request requires explicit event selection')
        if self.operation=='request' and (not self.request_key or not self.authorize_execution):
            raise ValueError('Request requires idempotency key and explicit authorization')
        return self


class PayoutInput(Strict):
    operation: Literal['inspect','preview','request'] = 'inspect'
    reconciliation_run_id: UUID
    verification_run_id: UUID | None = None
    settlement_ids: list[UUID] = Field(default_factory=list, max_length=50)
    payout_ids: list[UUID] = Field(default_factory=list, max_length=50)
    journal_ids: list[UUID] = Field(default_factory=list, max_length=50)
    request_key: UUID | None = None
    authorize_execution: bool = Field(default=False, strict=True)

    @model_validator(mode='after')
    def coherent(self):
        for identifiers in (self.settlement_ids,self.payout_ids,self.journal_ids):
            if len(set(identifiers))!=len(identifiers):raise ValueError('Duplicate source IDs')
        if self.operation=='request' and (not self.request_key or not self.authorize_execution):
            raise ValueError('Request requires idempotency key and explicit authorization')
        if self.verification_run_id and self.operation!='inspect':
            raise ValueError('Existing verification is inspection only')
        return self


class HealthInput(Strict):
    settlement_id: UUID | None = None
    date: CalendarDate | None = None
    provider_id: UUID | None = None


class InvestigationInput(Strict):
    discrepancy_id: UUID
    scope: Literal['summary','evidence'] = 'evidence'
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None

    @model_validator(mode='after')
    def coherent(self):
        if self.start and self.end and self.start>=self.end:raise ValueError('Increasing date range required')
        return self


class ReportInput(Strict):
    operation: Literal['preview','generate','retrieve'] = 'preview'
    reconciliation_run_id: UUID
    artifact_id: UUID | None = None
    request_key: UUID | None = None
    authorize_execution: bool = Field(default=False, strict=True)

    @model_validator(mode='after')
    def coherent(self):
        if self.operation=='retrieve' and not self.artifact_id:raise ValueError('Artifact ID required')
        if self.operation=='generate' and (not self.request_key or not self.authorize_execution):
            raise ValueError('Generation requires idempotency key and explicit authorization')
        if self.operation!='retrieve' and self.artifact_id:raise ValueError('Artifact ID is retrieval only')
        return self
