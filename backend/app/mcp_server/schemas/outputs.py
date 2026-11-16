"""Allowlisted financial projections. Free-form provider payloads are deliberately absent."""
from datetime import datetime
from typing import Generic, Literal, TypeVar
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class View(BaseModel):
    model_config=ConfigDict(extra='forbid', frozen=True)


class EvidenceRef(View):
    kind: str
    id: UUID


class Error(View):
    code: Literal['unauthorized','forbidden','invalid_input','not_found','unsupported_operation','rate_limited','timeout','output_limit','service_unavailable','internal_error']
    message: str
    retryable: bool = False


T=TypeVar('T')
class Response(View,Generic[T]):
    status: Literal['ok','error']
    request_id: UUID
    tenant_scope: UUID | None
    as_of: datetime
    data: T | None = None
    error: Error | None = None
    source_completeness: Literal['PERSISTED_EVIDENCE_ONLY','PARTIAL','NOT_EVALUABLE'] = 'PERSISTED_EVIDENCE_ONLY'
    limitations: list[str] = Field(default_factory=list)
    next_safe_action: str = 'Inspect referenced source evidence before making financial decisions.'


class Transaction(View):
    transaction_id: UUID
    event_type: str
    provider_id: UUID
    amount_minor: int | None
    currency: str
    currency_exponent: int | None
    transaction_status: str
    event_timestamp: datetime
    source_record_id: UUID
    source_reference: str | None = None
    related_references: dict[str,str] = Field(default_factory=dict)
    reconciliation_status: str | None = None
    reconciliation_run_id: UUID | None = None


class TransactionPage(View):
    items: list[Transaction]
    next_cursor: str | None = None


class Check(View):
    id: UUID
    verification_run_id: UUID
    reconciliation_run_id: UUID
    rule_id: str
    rule_version: str
    code: str
    status: str
    expected_minor: int | None
    observed_minor: int | None
    difference_minor: int | None
    currency: str | None
    currency_exponent: int | None
    financial_event_ids: list[UUID]
    settlement_id: UUID | None
    payout_id: UUID | None
    journal_id: UUID | None


class Finding(View):
    id: UUID
    classification: str
    severity: str
    status: str
    reconciliation_run_id: UUID | None = None
    related_transaction_ids: list[UUID] = Field(default_factory=list)
    expected_minor: int | None = None
    observed_minor: int | None = None
    difference_minor: int | None = None
    currency: str | None = None
    rule_id: str | None = None
    rule_version: str | None = None
    detection_method: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)
    indicators: list[str] = Field(default_factory=list)
    comparisons: list[Transaction] = Field(default_factory=list)
    authorization_reference: str | None = None
    capture_reference: str | None = None


class FindingPage(View):
    items: list[Finding]
    next_cursor: str | None = None


class Dimension(View):
    evaluation_id: UUID
    financial_event_id: UUID
    classification: str
    dimension: str
    score: int
    status: str


class Settlement(View):
    id: UUID
    provider_id: UUID
    currency: str
    currency_exponent: int
    gross_minor: int
    fees_minor: int
    refunds_minor: int
    adjustments_minor: int
    reserves_minor: int | None
    net_minor: int
    status: str
    source_record_id: UUID | None


class Payout(View):
    id: UUID
    currency: str
    amount_minor: int
    status: str
    source_record_id: UUID | None


class Detail(View):
    transaction: Transaction
    lifecycle: list[Transaction]
    settlements: list[Settlement]
    payouts: list[Payout]
    match_group_ids: list[UUID]
    checks: list[Check]
    findings: list[Finding]
    trust_dimensions: list[Dimension]
    evidence: list[EvidenceRef]
    truncated_sections: list[str] = Field(default_factory=list)


class RunSummary(View):
    reconciliation_run_id: UUID
    job_id: UUID | None
    status: str
    statistics: dict[str,int | str | None]
    policy_version: str
    engine_version: str
    input_snapshot_reference: str
    financial_verification_status: str
    verification_run_ids: list[UUID]
    evidence: list[EvidenceRef]


class ReconcileResult(View):
    operation: str
    run: RunSummary | None = None
    source_count: int | None = None
    target_count: int | None = None
    will_enqueue: bool = False


class PayoutResult(View):
    operation: str
    reconciliation_run_id: UUID
    job_id: UUID | None = None
    status: str
    verification_status: str
    settlements: list[Settlement]
    payouts: list[Payout]
    checks: list[Check]
    ledger_amount_minor: int | None = None
    variance_minor: int | None = None
    currency: str | None = None
    evidence: list[EvidenceRef]
    limitations: list[str] = Field(default_factory=list)


class Health(View):
    settlements: list[Settlement]
    payouts: list[Payout]
    integrity_checks: list[Check]
    unmatched_transactions: int
    open_discrepancies: int
    settlement_delays: int
    integrity_failures: int
    anomaly_count: int
    trust_dimensions: list[Dimension]
    trust_classifications: dict[str,int]
    totals_by_currency: dict[str,int]
    scope_record_count: int
    pending_ingestion: int
    limitations: list[str] = Field(default_factory=list)


class Investigation(View):
    discrepancy: Finding
    transactions: list[Transaction]
    settlements: list[Settlement]
    payouts: list[Payout]
    checks: list[Check]
    trust_dimensions: list[Dimension]
    anomaly_findings: list[Finding]
    known_facts: list[str]
    missing_evidence: list[str]
    limitations: list[str]
    next_steps: list[str]
    evidence: list[EvidenceRef]


class Report(View):
    operation: str
    artifact_id: UUID | None = None
    run: RunSummary
    provider_ids: list[UUID]
    start: datetime | None
    end: datetime | None
    total_transactions: int
    matched_transactions: int
    unmatched_transactions: int
    ambiguous_transactions: int
    settlement_totals_by_currency: dict[str,int]
    integrity_checks: list[Check]
    anomaly_summary: dict[str,int]
    open_discrepancies: int
    evidence: list[EvidenceRef]
    limitations: list[str]


class Provider(View):
    id: UUID
    provider_type: str
    status: str
    connection_status: str | None
    environment: str | None
    last_successful_sync: datetime | None
    last_sync_status: str | None
    capabilities: list[str]


class ProviderPage(View):
    items: list[Provider]
    next_cursor: str | None = None
