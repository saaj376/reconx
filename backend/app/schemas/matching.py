"""Typed Stage 5 API views; source evidence and financial inputs are never editable by review."""
from datetime import datetime
from typing import Any,Literal
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field
from app.reconciliation.contracts import RunRequest
from app.schemas.match_group import MatchGroupRead
from app.schemas.discrepancy import DiscrepancyRead

class View(BaseModel):
    model_config=ConfigDict(from_attributes=True)

class ExecutionView(View):
    financial_verification_status: str = "PENDING"
    matching_semantics: str = "relationship_only"
    id: UUID
    reconciliation_run_id: UUID
    policy_id: UUID
    status: str
    allocation_scope: str
    request_key: UUID
    snapshot_hash: str
    started_at: datetime|None
    completed_at: datetime|None
    created_at: datetime
    retry_count: int
    next_retry_at: datetime|None
    last_error: str|None
    statistics: dict[str,Any]
    result_hash: str|None

class RunDetail(BaseModel):
    execution: ExecutionView
    snapshot: dict[str,Any]
    engine_version: str
    policy_version: str

class CandidateView(View):
    id: UUID
    reconciliation_run_id: UUID
    source_event_ids: list[str]
    target_event_ids: list[str]
    strategy: str
    rule_id: str
    rule_version: str
    decision: str
    eligible: bool
    evidence: dict[str,Any]
    allocation_plan: list[dict[str,Any]]
    created_at: datetime

class CandidateDetail(BaseModel):
    candidate: CandidateView
    source_records: list[dict[str,Any]]
    target_records: list[dict[str,Any]]

class ResultView(View):
    id: UUID
    reconciliation_run_id: UUID
    financial_event_id: UUID
    side: str
    classification: str
    eligible_minor: int
    allocated_minor: int
    remaining_minor: int
    reason: str
    evidence: dict[str,Any]
    created_at: datetime
    effective_classification: str
    effective_allocated_minor: int
    effective_remaining_minor: int

class AllocationView(View):
    id: UUID
    reconciliation_run_id: UUID
    match_group_id: UUID
    candidate_id: UUID
    source_event_id: UUID
    target_event_id: UUID
    allocated_amount_minor: int
    allocation_scope: str
    currency: str
    currency_exponent: int
    allocation_type: str
    evidence: dict[str,Any]
    created_at: datetime

class GroupEvidence(BaseModel):
    group: MatchGroupRead
    allocations: list[AllocationView]
    candidates: list[CandidateView]

class IssueView(DiscrepancyRead):
    deduplication_key: str|None
    discrepancy_type: str|None
    rule_id: str|None
    rule_version: str|None
    evidence: dict[str,Any]

class ReviewRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_key: UUID
    comments: str=Field(min_length=1,max_length=1000)

class ReviewView(View):
    id: UUID
    candidate_id: UUID
    request_key: UUID
    actor_id: str
    action: str
    comments: str
    decision_number: int
    match_group_id: UUID|None
    created_at: datetime

class ResolveRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    status: Literal['resolved','dismissed']='resolved'
    comments: str=Field(min_length=1,max_length=1000)
