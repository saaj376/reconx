"""Versioned evidence assessment contracts. No client-supplied tenant selection."""
from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,AwareDatetime,model_validator
from app.schemas.common import ExactDecimal
ENGINE_VERSION='trust-anomaly-1.0.0'
DIMENSIONS=['match_confidence','data_completeness','evidence_quality','data_freshness','financial_integrity']
CLASSIFICATIONS=['HIGH_TRUST','MODERATE_TRUST','LOW_TRUST','INSUFFICIENT_EVIDENCE','BLOCKED']
STATES=['NEW','ACKNOWLEDGED','INVESTIGATING','CONFIRMED','FALSE_POSITIVE','RESOLVED','DISMISSED']
class Strict(BaseModel): model_config=ConfigDict(extra='forbid',frozen=True,validate_default=True,str_strip_whitespace=True)
class PredicateWeights(Strict):
    match_confidence:dict[str,int]=Field(default_factory=lambda:{'unambiguous':3,'constraints':3,'amount_currency':3,'identity':2,'temporal':1,'review':1})
    data_completeness:dict[str,int]=Field(default_factory=lambda:{'mandatory_fields':3,'normalization':3,'references':1,'workflow':2})
    evidence_quality:dict[str,int]=Field(default_factory=lambda:{'raw':3,'normalization':2,'provenance':3,'matching':1,'financial':2,'audit':1})
    data_freshness:dict[str,int]=Field(default_factory=lambda:{'ingestion_delay':2,'report_age':2,'reconciliation_age':1,'verification_age':1})
    financial_integrity:dict[str,int]=Field(default_factory=lambda:{'verification':4,'coverage':3,'unresolved_issues':3})
    @model_validator(mode='after')
    def valid(self):
        defaults=type(self).model_construct()
        for dimension in DIMENSIONS:
            values=getattr(self,dimension)
            if set(values)!=set(getattr(defaults,dimension)) or any(type(v) is not int or not 1<=v<=100 for v in values.values()): raise ValueError('Weights must define each documented predicate using positive integers <=100')
        return self
class TrustPolicy(Strict):
    high_min:int=Field(default=90,ge=1,le=100)
    moderate_min:int=Field(default=60,ge=0,le=100)
    max_ingestion_delay_seconds:int=Field(default=86400,ge=0)
    max_pending_report_age_seconds:int=Field(default=172800,ge=1)
    max_reconciliation_age_seconds:int=Field(default=86400,ge=1)
    max_verification_age_seconds:int=Field(default=86400,ge=1)
    closed_lifecycle_statuses:list[str]=Field(default_factory=lambda:['completed','refunded','reversed','captured'])
    weights:PredicateWeights=Field(default_factory=PredicateWeights)
    @model_validator(mode='after')
    def ordered(self):
        if self.moderate_min>self.high_min: raise ValueError('Trust thresholds must be ordered')
        return self
class CompletenessProfile(Strict):
    provider_id:UUID|None=None
    event_types:list[str]=Field(default_factory=list,max_length=16)
    workflow:Literal['transaction','settlement','payout','ledger']='transaction'
    source_type:Literal['any','webhook','batch','manual']='any'
    required_fields:list[str]=Field(default_factory=lambda:['amount_minor','currency','occurred_at','raw_event_id'],max_length=30)
    optional_fields:list[str]=Field(default_factory=lambda:['references.merchant_order_id'],max_length=30)
    @model_validator(mode='after')
    def fields(self):
        allowed={'amount_minor','currency','occurred_at','raw_event_id','references.provider_event_id','references.provider_transaction_id','references.merchant_order_id','references.parent_transaction_reference','settlement_reference','payout_reference','ledger_reference'}
        if not set(self.required_fields+self.optional_fields)<=allowed: raise ValueError('Unsupported completeness field')
        from app.models.enums import EventType
        if not all(v in list(EventType) for v in self.event_types):raise ValueError('Unsupported completeness event type')
        if set(self.required_fields)&set(self.optional_fields):raise ValueError('A field cannot be both mandatory and optional')
        return self
class AnomalyPolicy(Strict):
    min_samples:int=Field(default=20,ge=5,le=100000)
    min_amount_minor:int|None=Field(default=None,ge=0,strict=True)
    max_amount_minor:int|None=Field(default=None,ge=0,strict=True)
    thresholds_currency:str|None=None
    z_threshold:ExactDecimal=Field(default='3',gt=0,le=100)
    modified_z_threshold:ExactDecimal=Field(default='3.5',gt=0,le=100)
    iqr_multiplier:ExactDecimal=Field(default='1.5',gt=0,le=100)
    max_trend_horizon_ratio:ExactDecimal=Field(default='1',gt=0,le=10)
    window_ratio:ExactDecimal=Field(default='2',gt=1,le=100)
    rate_delta:ExactDecimal=Field(default='0.2',gt=0,le=1)
    duplicate_count:int=Field(default=2,ge=2,le=10000)
    burst_count:int=Field(default=100,ge=2,le=100000)
    failure_count:int=Field(default=5,ge=1)
    max_fee_ratio:ExactDecimal=Field(default='0.2',ge=0,le=10)
    max_reporting_delay_seconds:int=Field(default=172800,ge=1)
    max_adjustment_minor:int|None=Field(default=None,ge=0,strict=True)
    seasonality:Literal['none','weekday_hour']='none'
    enabled_rule_ids:list[str]|None=None
    severity_overrides:dict[str,Literal['INFO','LOW','MEDIUM','HIGH','CRITICAL']]=Field(default_factory=dict)
    methods:list[Literal['z_score','modified_z_score','iqr','rolling','moving_window','trend']]=Field(default_factory=lambda:['z_score','modified_z_score','iqr','rolling','moving_window','trend'])
    @model_validator(mode='after')
    def bounded(self):
        if (self.min_amount_minor is not None or self.max_amount_minor is not None or self.max_adjustment_minor is not None) and not self.thresholds_currency: raise ValueError('Absolute money thresholds require an explicit currency')
        if self.min_amount_minor is not None and self.max_amount_minor is not None and self.min_amount_minor>self.max_amount_minor: raise ValueError('Amount thresholds must increase')
        from app.anomaly_detection.engine import RULES
        from app.normalization.currency_normalizer import EXPONENTS
        if self.thresholds_currency is not None and self.thresholds_currency not in EXPONENTS:raise ValueError('Unsupported threshold currency')
        if not set((self.enabled_rule_ids or [])+list(self.severity_overrides))<=set(RULES):raise ValueError('Unsupported anomaly rule ID')
        return self
class ConfigRequest(Strict):
    name:str=Field(pattern=r'^[A-Za-z0-9_.-]{1,80}$')
    version:str=Field(pattern=r'^[A-Za-z0-9_.-]{1,40}$')
    kind:Literal['trust','completeness','anomaly']
    source:str=Field(min_length=1,max_length=1000)
    definition:dict
class EvaluationRequest(Strict):
    request_key:UUID
    entity_ids:list[UUID]=Field(default_factory=list,max_length=2000)
    reconciliation_run_id:UUID|None=None
    verification_run_id:UUID|None=None
    policy_id:UUID|None=None
    profile_ids:list[UUID]=Field(default_factory=list,max_length=100)
    as_of:AwareDatetime|None=None
    @model_validator(mode='after')
    def scope(self):
        if not self.entity_ids and not self.reconciliation_run_id and not self.verification_run_id: raise ValueError('An explicit entity or run scope is required')
        if len(self.entity_ids)!=len(set(self.entity_ids)): raise ValueError('Duplicate entity IDs')
        return self
class DetectRequest(Strict):
    request_key:UUID
    provider_ids:list[UUID]=Field(min_length=1,max_length=100)
    window_start:AwareDatetime
    window_end:AwareDatetime
    as_of:AwareDatetime|None=None
    baseline_days:int=Field(default=30,ge=1,le=365)
    policy_id:UUID|None=None
    model_version_id:UUID|None=None
    @model_validator(mode='after')
    def window(self):
        if self.window_start>=self.window_end or (self.window_end-self.window_start).days>31: raise ValueError('Detection window must increase and be <=31 days')
        return self
class ReviewRequest(Strict):
    request_key:UUID
    comments:str=Field(min_length=1,max_length=2000)
class ModelConfig(Strict):
    n_estimators:int=Field(default=50,ge=10,le=200)
    max_samples:int=Field(default=256,ge=20,le=2048)
    min_samples:int=Field(default=20,ge=5,le=100000)
    min_distinct_values:int=Field(default=20,ge=2,le=100000)
    contamination:ExactDecimal=Field(default='0.05',gt=0,le='0.5')
    random_seed:int=Field(default=42,ge=0,le=2**31-1)
    min_precision:ExactDecimal=Field(default='0.8',ge=0,le=1)
    min_recall:ExactDecimal=Field(default='0.8',ge=0,le=1)
    max_false_positive_rate:ExactDecimal=Field(default='0.2',ge=0,le=1)
class ModelRequest(Strict):
    name:str=Field(pattern=r'^[A-Za-z0-9_.-]{1,80}$')
    provider_id:UUID
    currency:str=Field(pattern=r'^[A-Z]{3}$')
    event_type:str
    account_reference:str|None=Field(default=None,max_length=255)
    configuration:ModelConfig=Field(default_factory=ModelConfig)
class TrainRequest(Strict):
    request_key:UUID
    version:str=Field(pattern=r'^[A-Za-z0-9_.-]{1,40}$')
    start:AwareDatetime
    end:AwareDatetime
    as_of:AwareDatetime|None=None
    @model_validator(mode='after')
    def window(self):
        if self.start>=self.end: raise ValueError('Training interval must increase')
        return self
class ModelEvaluationRequest(Strict):
    request_key:UUID
    version_id:UUID
    labels:dict[UUID,bool]=Field(min_length=2,max_length=2000)
    label_source:str=Field(min_length=1,max_length=1000)
    source_kind:Literal['synthetic','operator_labelled']
    as_of:AwareDatetime|None=None
class ActivationRequest(Strict):
    request_key:UUID
    version_id:UUID|None=None
    comments:str=Field(min_length=1,max_length=1000)
