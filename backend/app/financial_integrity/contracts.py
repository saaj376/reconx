"""Explicit financial contracts; decimal rates are strings/Decimal, never binary floats."""
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,AwareDatetime,model_validator
from app.schemas.common import ExactDecimal,Currency,NonnegativeMoney

ENGINE_VERSION='integrity-1.0.0'
RULE_VERSION='1'
STATUSES=['VERIFIED','VERIFIED_WITH_WARNINGS','FAILED','PARTIALLY_VERIFIED','NOT_VERIFIABLE','PENDING']
COMPONENTS={'gross':1,'fee':-1,'tax':-1,'refund':-1,'capture_reversal':-1,'refund_reversal':1,
    'chargeback':-1,'chargeback_reversal':1,'reserve':-1,'reserve_release':1,'reserve_adjustment':-1,'adjustment':1}
COMPONENT_EVENTS={'gross':'capture','fee':'processing_fee','tax':'tax_on_fee','refund':'refund','capture_reversal':'capture_reversal',
    'refund_reversal':'refund_reversal','chargeback':'chargeback','chargeback_reversal':'chargeback_reversal','reserve':'reserve',
    'reserve_release':'reserve_release','reserve_adjustment':'adjustment','adjustment':'adjustment','net':'settlement'}
ROUNDINGS=Literal['EXACT','ROUND_HALF_EVEN','ROUND_HALF_UP','ROUND_DOWN','ROUND_UP']
DOMAINS=['currency','allocations','fees','lifecycle','reserves','settlements','payouts','ledger']

class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)

class FeeTier(Strict):
    up_to_minor: NonnegativeMoney|None=None
    rate: ExactDecimal=Field(ge=0,le=1)
    fixed_minor: NonnegativeMoney=0

class FeeDefinition(Strict):
    rule_id: str=Field(pattern=r'^[A-Za-z0-9_.-]{1,80}$')
    version: str=Field(pattern=r'^[A-Za-z0-9_.-]{1,40}$')
    provider_id: UUID
    kind: Literal['processing_fee','fee_tax','reserve']
    event_types: list[str]=Field(min_length=1,max_length=16)
    currency: Currency
    exponent: int=Field(ge=0,le=18,strict=True)
    model: Literal['fixed','percentage','fixed_percentage','tiered','minimum','maximum','provider_reported']
    fixed_minor: NonnegativeMoney|None=None
    rate: ExactDecimal|None=Field(default=None,ge=0,le=1)
    minimum_minor: NonnegativeMoney|None=None
    maximum_minor: NonnegativeMoney|None=None
    tiers: list[FeeTier]=Field(default_factory=list,max_length=50)
    tier_mode: Literal['progressive','volume']|None=None
    effective_from: AwareDatetime
    effective_to: AwareDatetime|None=None
    rounding: ROUNDINGS
    source: str=Field(min_length=1,max_length=1000)
    source_kind: Literal['synthetic','documented']
    configuration_status: Literal['active','draft','retired']='draft'

    @model_validator(mode='after')
    def configured(self):
        from app.models.enums import EventType
        if not all(value in list(EventType) for value in self.event_types): raise ValueError('Unsupported applicable canonical event type')
        if self.effective_to and self.effective_to<=self.effective_from: raise ValueError('Fee date range must be increasing, end exclusive')
        if self.model in ['fixed','fixed_percentage'] and self.fixed_minor is None: raise ValueError('Fixed component is required')
        if self.model in ['percentage','fixed_percentage','minimum','maximum'] and self.rate is None: raise ValueError('Rate is required')
        if self.model=='minimum' and self.minimum_minor is None: raise ValueError('Minimum bound is required')
        if self.model=='maximum' and self.maximum_minor is None: raise ValueError('Maximum bound is required')
        if self.minimum_minor is not None and self.maximum_minor is not None and self.minimum_minor>self.maximum_minor: raise ValueError('Fee bounds are reversed')
        if self.model=='tiered':
            if not self.tiers or self.tier_mode is None: raise ValueError('Tiered rules require explicit tiers and interpretation')
            bounds=[t.up_to_minor for t in self.tiers]
            if bounds[-1] is not None or any(b is None for b in bounds[:-1]): raise ValueError('Last tier must be unbounded')
            if any(a>=b for a,b in zip(bounds[:-2],bounds[1:-1])) or any(b<=0 for b in bounds[:-1]): raise ValueError('Tier bounds must increase')
        for value in [self.rate,*[t.rate for t in self.tiers]]:
            if value is not None and len(value.as_tuple().digits)>60: raise ValueError('Rate precision exceeds supported 60 digits')
        return self

class VerificationPolicy(Strict):
    name: str=Field(default='explicit-financial-model',pattern=r'^[A-Za-z0-9_.-]{1,60}$')
    version: str=Field(default='v1',pattern=r'^[A-Za-z0-9_.-]{1,40}$')
    source: str=Field(default='ReconX explicit component model; illustrative until a documented provider/product policy is selected',min_length=1,max_length=1000)
    source_kind: Literal['synthetic','documented']='synthetic'
    equation: dict[str,Literal[-1,1]]=Field(default_factory=lambda:dict(COMPONENTS))
    tolerance_minor: int=Field(default=0,strict=True,ge=0,le=1000000)
    lifecycle_clock_skew_seconds: int=Field(default=0,ge=0,le=86400)
    capture_requires_authorization: bool=False
    valid_account_references: list[str]=Field(default_factory=list,max_length=10000)
    account_registry_source: str|None=Field(default=None,max_length=1000)
    fee_provider_ids: list[UUID]=Field(default_factory=list,max_length=100)
    fee_scope_reason: str|None=Field(default=None,max_length=1000)
    require_source_documents: bool=True
    max_records: int=Field(default=10000,ge=1,le=200000)

    @model_validator(mode='after')
    def documented(self):
        if set(self.equation)!=set(COMPONENTS): raise ValueError('All components must have explicit signs; missing components cannot be omitted')
        if self.valid_account_references and not self.account_registry_source: raise ValueError('Account registry source is required')
        if self.fee_provider_ids and not self.fee_scope_reason: raise ValueError('Document selected fee-provider scope')
        if not self.require_source_documents: raise ValueError('Source-document requirements cannot be disabled for financial verification')
        return self

class VerifyRequest(Strict):
    request_key: UUID
    reconciliation_run_id: UUID
    snapshot_revision: UUID|None=None
    settlement_ids: list[UUID]=Field(default_factory=list,max_length=2000)
    payout_ids: list[UUID]=Field(default_factory=list,max_length=2000)
    journal_ids: list[UUID]=Field(default_factory=list,max_length=2000)
    fee_policy_ids: list[UUID]=Field(default_factory=list,max_length=2000)
    policy: VerificationPolicy=Field(default_factory=VerificationPolicy)

    @model_validator(mode='after')
    def unique(self):
        for ids in [self.settlement_ids,self.payout_ids,self.journal_ids,self.fee_policy_ids]:
            if len(ids)!=len(set(ids)): raise ValueError('Duplicate source IDs')
        return self
