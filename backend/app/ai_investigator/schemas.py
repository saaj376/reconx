"""Financial claims are constrained references, not unvalidated model prose."""
from datetime import datetime,date as CalendarDate
from typing import Literal,TypedDict
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,AwareDatetime,model_validator

CLASSIFICATIONS=Literal['CONFIRMED_FINDING','PARTIALLY_CONFIRMED','INSUFFICIENT_EVIDENCE','CONFLICTING_EVIDENCE','INVESTIGATION_REQUIRED','TOOL_EXECUTION_FAILED']
WORKFLOWS=Literal['settlement','transaction','fee','duplicate','daily','general']


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid')


class Scope(Strict):
    transaction_ids:list[UUID]=Field(default_factory=list,max_length=5)
    settlement_ids:list[UUID]=Field(default_factory=list,max_length=5)
    discrepancy_ids:list[UUID]=Field(default_factory=list,max_length=5)
    reconciliation_run_ids:list[UUID]=Field(default_factory=list,max_length=5)
    provider_id:UUID|None=None
    date:CalendarDate|None=None
    start:AwareDatetime|None=None
    end:AwareDatetime|None=None
    @model_validator(mode='after')
    def coherent(self):
        if self.start and self.end and self.start>=self.end:raise ValueError('Increasing reporting range required')
        return self


class CreateInvestigation(Strict):
    request_key:UUID
    query:str=Field(min_length=5,max_length=2000)
    scope:Scope=Field(default_factory=Scope)


class ResumeInvestigation(Strict):
    request_key:UUID
    decision:Literal['clarify','acknowledge']
    scope:Scope|None=None
    @model_validator(mode='after')
    def coherent(self):
        if self.decision=='clarify' and self.scope is None:raise ValueError('Clarification scope is required')
        if self.decision=='acknowledge' and self.scope is not None:raise ValueError('Acknowledgment cannot change scope')
        return self


class Interpretation(Strict):
    workflow:WORKFLOWS
    objective:Literal['investigate','financial_mutation','unsupported']
    scope:Scope
    needs_clarification:bool


class Fact(Strict):
    id:UUID
    evidence_id:UUID
    provider_id:UUID|None=None
    source_timestamp:AwareDatetime|None=None
    dimension:str|None=None
    category:Literal['transaction','reconciliation','integrity','settlement','payout','anomaly','trust','provider']
    entity_id:UUID|None=None
    source_record_ids:list[UUID]=Field(default_factory=list,max_length=30)
    reconciliation_run_id:UUID|None=None
    field:str=Field(max_length=120)
    value:str|int
    currency:str|None=None
    currency_exponent:int|None=None
    authoritative_path:str=Field(max_length=1000)
    timestamp:AwareDatetime
    rule_id:str|None=None
    rule_version:str|None=None
    engine_version:str|None=None
    policy_version:str|None=None
    completeness:str
    statement:str=Field(max_length=1500)


class Draft(Strict):
    selected_fact_ids:list[UUID]=Field(max_length=25)
    hypotheses:list[Literal['missing_source','delayed_reporting','ambiguous_relationship','fee_policy_mismatch']]=Field(max_length=4)


class ToolCall(Strict):
    name:str=Field(max_length=100)
    arguments:dict=Field(default_factory=dict)
    resource:bool=False


class Report(Strict):
    investigation_id:UUID
    query:str
    workflow:WORKFLOWS
    classification:CLASSIFICATIONS
    scope:Scope
    as_of:AwareDatetime
    executive_summary:str
    confirmed_facts:list[Fact]
    calculated_values:list[Fact]
    hypotheses:list[str]
    contradictions:list[str]
    missing_evidence:list[str]
    unresolved_questions:list[str]
    limitations:list[str]
    recommended_next_steps:list[str]
    evidence_citations:list[UUID]
    confidence_explanation:str
    model_provider:str
    model_version:str
    workflow_version:str
    token_usage:dict[str,int]
    cost_usd:str|None=None


class InvestigationView(Strict):
    id:UUID
    status:str
    classification:str|None
    workflow_version:str
    model_provider:str
    model_version:str
    created_at:datetime
    updated_at:datetime
    completed_at:datetime|None
    review_reason:str|None
    error_code:str|None
    tool_call_count:int
    token_usage:dict[str,int]
    request_id:UUID


class GraphState(TypedDict,total=False):
    investigation_id:str
    original_user_query:str
    normalized_query:str
    investigation_type:str
    identified_scope:dict
    authenticated_actor:str
    resolved_tenant_context:str
    permitted_tool_scopes:list[str]
    authorization_context:dict
    investigation_objective:str
    investigation_plan:list[str]
    planned_tool_calls:list[dict]
    completed_tool_calls:list[str]
    selected_tool_call:dict|None
    retrieved_records:list[dict]
    evidence_references:list[str]
    source_record_ids:list[str]
    reconciliation_run_ids:list[str]
    facts:list[dict]
    confirmed_facts:list[dict]
    calculated_values:list[dict]
    hypotheses:list[str]
    contradictions:list[str]
    missing_evidence:list[str]
    unresolved_questions:list[str]
    limitations:list[str]
    classification:str
    review_reason:str|None
    review_acknowledged:bool
    followups:int
    steps:int
    remaining_steps:int
    tool_call_count:int
    token_usage:dict[str,int]
    execution_status:str
    error_details:list[str]
    checkpoint_reference:str
    final_report:dict|None
    draft:dict|None
    needs_clarification:bool
    needs_review:bool
    resume_route:str
    pending_call_key:str|None
    model_version:str
