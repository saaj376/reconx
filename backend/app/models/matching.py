"""Stage 5 additions around the existing immutable run/group/evidence architecture."""
from datetime import datetime
from typing import Any
from uuid import UUID
from sqlalchemy import String,Integer,BigInteger,Text,DateTime,UniqueConstraint,CheckConstraint,Index,ForeignKeyConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base,Identity,TenantOwned,scoped,fk,choice,money_constraints
from app.reconciliation.contracts import STATES

class MatchingPolicyVersion(Identity,TenantOwned,Base):
    __tablename__='matching_policy_versions'
    name: Mapped[str]=mapped_column(String(60))
    version: Mapped[str]=mapped_column(String(40))
    allocation_scope: Mapped[str]=mapped_column(String(80))
    definition: Mapped[dict[str,Any]]=mapped_column(JSONB)
    definition_hash: Mapped[str]=mapped_column(String(64))
    __table_args__=(*scoped(__tablename__),UniqueConstraint('tenant_id','name','version'))

class ReconciliationExecution(Identity,TenantOwned,Base):
    @property
    def financial_verification_status(self):
        from app.financial_integrity.projections import latest_financial_status
        return latest_financial_status(self)

    __tablename__='reconciliation_executions'
    reconciliation_run_id: Mapped[UUID]
    policy_id: Mapped[UUID]
    request_key: Mapped[UUID]
    request_hash: Mapped[str]=mapped_column(String(64))
    snapshot_hash: Mapped[str]=mapped_column(String(64))
    allocation_scope: Mapped[str]=mapped_column(String(80))
    status: Mapped[str]=mapped_column(String(20),default='recorded')
    retry_count: Mapped[int]=mapped_column(Integer,default=0)
    next_retry_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    actor_id: Mapped[str]=mapped_column(String(255))
    statistics: Mapped[dict[str,Any]]=mapped_column(JSONB,default=dict)
    result_hash: Mapped[str|None]=mapped_column(String(64))
    last_error: Mapped[str|None]=mapped_column(String(100))
    __table_args__=(*scoped(__tablename__),fk('reconciliation_runs','reconciliation_run_id'),fk('matching_policy_versions','policy_id'),
        UniqueConstraint('tenant_id','reconciliation_run_id'),UniqueConstraint('tenant_id','request_key'),
        UniqueConstraint('tenant_id','snapshot_hash'),UniqueConstraint('tenant_id','request_hash'),choice('status',['recorded','queued','completed','failed']),
        Index('ix_reconciliation_execution_queue','status','next_retry_at','created_at'))

class MatchCandidate(Identity,TenantOwned,Base):
    __tablename__='match_candidates'
    reconciliation_run_id: Mapped[UUID]
    source_event_ids: Mapped[list[str]]=mapped_column(JSONB)
    target_event_ids: Mapped[list[str]]=mapped_column(JSONB)
    strategy: Mapped[str]=mapped_column(String(40))
    rule_id: Mapped[str]=mapped_column(String(100))
    rule_version: Mapped[str]=mapped_column(String(40))
    decision: Mapped[str]=mapped_column(String(30))
    eligible: Mapped[bool]
    evidence: Mapped[dict[str,Any]]=mapped_column(JSONB)
    allocation_plan: Mapped[list[dict[str,Any]]]=mapped_column(JSONB)
    fingerprint: Mapped[str]=mapped_column(String(64))
    __table_args__=(*scoped(__tablename__),fk('reconciliation_runs','reconciliation_run_id'),
        UniqueConstraint('tenant_id','id','reconciliation_run_id'),UniqueConstraint('tenant_id','reconciliation_run_id','fingerprint'),
        choice('decision',['accepted','ambiguous','conflict','pending_review']),Index('ix_matching_candidates_review','tenant_id','decision'))

class ReconciliationResult(Identity,TenantOwned,Base):
    __tablename__='reconciliation_results'
    reconciliation_run_id: Mapped[UUID]
    financial_event_id: Mapped[UUID]
    side: Mapped[str]=mapped_column(String(10))
    classification: Mapped[str]=mapped_column(String(30))
    eligible_minor: Mapped[int]=mapped_column(BigInteger)
    allocated_minor: Mapped[int]=mapped_column(BigInteger)
    remaining_minor: Mapped[int]=mapped_column(BigInteger)
    reason: Mapped[str]=mapped_column(String(100))
    evidence: Mapped[dict[str,Any]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('reconciliation_runs','reconciliation_run_id'),fk('financial_events','financial_event_id'),
        ForeignKeyConstraint(['tenant_id','reconciliation_run_id','financial_event_id'],['run_input_events.tenant_id','run_input_events.reconciliation_run_id','run_input_events.financial_event_id'],ondelete='RESTRICT'),
        UniqueConstraint('tenant_id','reconciliation_run_id','financial_event_id'),choice('classification',STATES),choice('side',['left','right']),
        CheckConstraint('eligible_minor >= 0 AND allocated_minor >= 0 AND remaining_minor >= 0 AND allocated_minor + remaining_minor = eligible_minor',name='result_conservation'),
        Index('ix_reconciliation_result_classification','tenant_id','classification'))

class MatchAllocation(Identity,TenantOwned,Base):
    __tablename__='match_allocations'
    reconciliation_run_id: Mapped[UUID]
    match_group_id: Mapped[UUID]
    candidate_id: Mapped[UUID]
    source_event_id: Mapped[UUID]
    target_event_id: Mapped[UUID]
    allocation_scope: Mapped[str]=mapped_column(String(80))
    allocated_amount_minor: Mapped[int]=mapped_column(BigInteger)
    currency: Mapped[str]=mapped_column(String(3))
    currency_exponent: Mapped[int]=mapped_column(Integer)
    allocation_type: Mapped[str]=mapped_column(String(40))
    evidence: Mapped[dict[str,Any]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),*money_constraints(),fk('match_groups','match_group_id','reconciliation_run_id'),
        fk('match_candidates','candidate_id','reconciliation_run_id'),fk('financial_events','source_event_id','currency','currency_exponent'),
        fk('financial_events','target_event_id','currency','currency_exponent'),UniqueConstraint('tenant_id','candidate_id','source_event_id','target_event_id'),
        CheckConstraint('allocated_amount_minor > 0 AND source_event_id <> target_event_id',name='matching_positive_allocation'),
        Index('ix_match_allocations_source','tenant_id','allocation_scope','source_event_id'),
        Index('ix_match_allocations_target','tenant_id','allocation_scope','target_event_id'))

class ReviewDecision(Identity,TenantOwned,Base):
    __tablename__='matching_review_decisions'
    candidate_id: Mapped[UUID]
    request_key: Mapped[UUID]
    actor_id: Mapped[str]=mapped_column(String(255))
    decision_number: Mapped[int]=mapped_column(Integer)
    action: Mapped[str]=mapped_column(String(20))
    comments: Mapped[str]=mapped_column(String(1000))
    match_group_id: Mapped[UUID|None]
    __table_args__=(*scoped(__tablename__),fk('match_candidates','candidate_id'),fk('match_groups','match_group_id'),
        UniqueConstraint('tenant_id','candidate_id','request_key'),UniqueConstraint('tenant_id','candidate_id','decision_number'),choice('action',['accept','reject','defer']),CheckConstraint("(action = 'accept') = (match_group_id IS NOT NULL)",name='review_accept_group'),
        Index('ix_matching_review_candidate','tenant_id','candidate_id','created_at'))

class ReconciliationIssueOccurrence(Identity,TenantOwned,Base):
    __tablename__='reconciliation_issue_occurrences'
    discrepancy_id: Mapped[UUID]
    reconciliation_run_id: Mapped[UUID]
    evidence: Mapped[dict[str,Any]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('discrepancies','discrepancy_id'),fk('reconciliation_runs','reconciliation_run_id'),
        UniqueConstraint('tenant_id','discrepancy_id','reconciliation_run_id'))
