"""Typed financial verification APIs, amounts explicitly denominated in minor units."""
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID
from pydantic import BaseModel,ConfigDict
from app.financial_integrity.contracts import VerifyRequest,FeeDefinition
from app.schemas.matching import IssueView

class View(BaseModel): model_config=ConfigDict(from_attributes=True)
class RunView(View):
    id:UUID
    reconciliation_run_id:UUID
    policy_id:UUID
    scope:str
    engine_version:str
    rules_version:str
    status:str
    verification_status:str
    request_key:UUID
    snapshot_hash:str
    result_hash:str|None
    retry_count:int
    next_retry_at:datetime|None
    started_at:datetime|None
    completed_at:datetime|None
    last_error:str|None
    statistics:dict[str,Any]
    created_at:datetime
class RunDetail(BaseModel):
    run:RunView
    snapshot:dict[str,Any]
class CheckView(View):
    id:UUID
    verification_run_id:UUID
    reconciliation_run_id:UUID
    ordinal:int
    rule_id:str
    rule_version:str
    category:str
    status:str
    code:str
    severity:str
    explanation:str
    expected_amount:Decimal|None
    observed_amount:Decimal|None
    difference:Decimal|None
    amount_unit:str
    currency:str|None
    currency_exponent:int|None
    financial_event_ids:list[str]
    settlement_id:UUID|None
    payout_id:UUID|None
    journal_id:UUID|None
    evidence:dict[str,Any]
    created_at:datetime
class FeePolicyView(View):
    id:UUID
    provider_id:UUID
    rule_id:str
    version:str
    kind:str
    currency:str
    effective_from:datetime
    effective_to:datetime|None
    definition:dict[str,Any]
    definition_hash:str
    created_at:datetime
class RuleView(BaseModel):
    rule_id:str
    name:str
    category:str
    description:str
    version:str
    severity:str
    enabled:bool
    applicable_event_types:list[str]
    applicable_providers:list[str]
    applicable_currencies:list[str]
    effective_from:datetime|None
    effective_to:datetime|None
class FinancialIssueView(BaseModel):
    id:UUID
    discrepancy:IssueView
    verification_run_id:UUID
    check:CheckView
