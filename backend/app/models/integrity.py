"""Stage 6 immutable policy/check evidence around existing financial source entities."""
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID
from sqlalchemy import String,DateTime,Integer,Numeric,UniqueConstraint,CheckConstraint,Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base,Identity,TenantOwned,scoped,fk,choice
from app.financial_integrity.contracts import STATUSES

class FinancialVerificationPolicy(Identity,TenantOwned,Base):
    __tablename__='financial_verification_policies'
    name: Mapped[str]=mapped_column(String(60))
    version: Mapped[str]=mapped_column(String(40))
    definition: Mapped[dict[str,Any]]=mapped_column(JSONB)
    definition_hash: Mapped[str]=mapped_column(String(64))
    __table_args__=(*scoped(__tablename__),UniqueConstraint('tenant_id','name','version'))

class FeePolicy(Identity,TenantOwned,Base):
    __tablename__='fee_policies'
    provider_id: Mapped[UUID]
    rule_id: Mapped[str]=mapped_column(String(80))
    version: Mapped[str]=mapped_column(String(40))
    kind: Mapped[str]=mapped_column(String(30))
    currency: Mapped[str]=mapped_column(String(3))
    effective_from: Mapped[datetime]=mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    definition: Mapped[dict[str,Any]]=mapped_column(JSONB)
    definition_hash: Mapped[str]=mapped_column(String(64))
    __table_args__=(*scoped(__tablename__),fk('providers','provider_id'),UniqueConstraint('tenant_id','provider_id','rule_id','version'),
        Index('ix_fee_policy_applicability','tenant_id','provider_id','currency','kind','effective_from'),
        CheckConstraint('effective_to IS NULL OR effective_to > effective_from',name='fee_effective_range'))

class FinancialVerificationRun(Identity,TenantOwned,Base):
    __tablename__='financial_verification_runs'
    reconciliation_run_id: Mapped[UUID]
    policy_id: Mapped[UUID]
    request_key: Mapped[UUID]
    request_hash: Mapped[str]=mapped_column(String(64))
    snapshot_hash: Mapped[str]=mapped_column(String(64))
    snapshot: Mapped[dict[str,Any]]=mapped_column(JSONB)
    scope: Mapped[str]=mapped_column(String(20))
    engine_version: Mapped[str]=mapped_column(String(50))
    rules_version: Mapped[str]=mapped_column(String(40))
    status: Mapped[str]=mapped_column(String(20),default='queued')
    verification_status: Mapped[str]=mapped_column(String(30),default='PENDING')
    actor_id: Mapped[str]=mapped_column(String(255))
    retry_count: Mapped[int]=mapped_column(Integer,default=0)
    next_retry_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    last_error: Mapped[str|None]=mapped_column(String(100))
    statistics: Mapped[dict[str,Any]]=mapped_column(JSONB,default=dict)
    result_hash: Mapped[str|None]=mapped_column(String(64))
    __table_args__=(*scoped(__tablename__),fk('reconciliation_runs','reconciliation_run_id'),fk('financial_verification_policies','policy_id'),
        UniqueConstraint('tenant_id','request_key'),UniqueConstraint('tenant_id','snapshot_hash'),UniqueConstraint('tenant_id','id','reconciliation_run_id'),
        choice('scope',['reconciliation','settlement','payout','ledger']),choice('status',['queued','completed','failed']),choice('verification_status',STATUSES),
        Index('ix_financial_verification_queue','status','next_retry_at','created_at'),
        Index('ix_financial_verification_reconciliation','tenant_id','reconciliation_run_id','scope','created_at'))

class FinancialVerificationResult(Identity,TenantOwned,Base):
    __tablename__='financial_verification_results'
    verification_run_id: Mapped[UUID]
    reconciliation_run_id: Mapped[UUID]
    ordinal: Mapped[int]=mapped_column(Integer)
    rule_id: Mapped[str]=mapped_column(String(100))
    rule_version: Mapped[str]=mapped_column(String(40))
    category: Mapped[str]=mapped_column(String(40))
    status: Mapped[str]=mapped_column(String(30))
    code: Mapped[str]=mapped_column(String(60))
    severity: Mapped[str]=mapped_column(String(20))
    explanation: Mapped[str]=mapped_column(String(2000))
    expected_amount: Mapped[Decimal|None]=mapped_column(Numeric())
    observed_amount: Mapped[Decimal|None]=mapped_column(Numeric())
    difference: Mapped[Decimal|None]=mapped_column(Numeric())
    amount_unit: Mapped[str]=mapped_column(String(10),default='minor')
    currency: Mapped[str|None]=mapped_column(String(3))
    currency_exponent: Mapped[int|None]=mapped_column(Integer)
    financial_event_ids: Mapped[list[str]]=mapped_column(JSONB)
    settlement_id: Mapped[UUID|None]
    payout_id: Mapped[UUID|None]
    journal_id: Mapped[UUID|None]
    evidence: Mapped[dict[str,Any]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('financial_verification_runs','verification_run_id','reconciliation_run_id'),
        fk('settlement_batches','settlement_id'),fk('payouts','payout_id'),fk('ledger_journals','journal_id'),
        UniqueConstraint('tenant_id','verification_run_id','ordinal'),UniqueConstraint('tenant_id','id','verification_run_id'),
        choice('status',STATUSES+['SKIPPED']),CheckConstraint('ordinal > 0',name='positive_financial_check_ordinal'),
        CheckConstraint("(expected_amount IS NULL OR expected_amount NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric)) AND (observed_amount IS NULL OR observed_amount NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric)) AND (difference IS NULL OR difference NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric))",name='finite_verification_amounts'),
        Index('ix_financial_results_rule_status','tenant_id','rule_id','status'))

class FinancialDiscrepancyEvidence(Identity,TenantOwned,Base):
    __tablename__='financial_discrepancy_evidence'
    verification_run_id: Mapped[UUID]
    result_id: Mapped[UUID]
    discrepancy_id: Mapped[UUID]
    __table_args__=(*scoped(__tablename__),fk('financial_verification_results','result_id','verification_run_id'),fk('discrepancies','discrepancy_id'),
        UniqueConstraint('tenant_id','result_id'))
