"""Protected reconciliation APIs; legacy Stage 2 writes remain separate supplied-evidence APIs."""
from datetime import datetime,timezone
from uuid import UUID
from fastapi import APIRouter,Depends,Query
from sqlalchemy import select,func,or_
from sqlalchemy.orm import Session,aliased
from app import models as m
from app.api.access import development_context
from app.database.session import get_db
from app.schemas.common import Page
from app.schemas.match_group import MatchGroupRead
from app.schemas.matching import (RunRequest,ExecutionView,RunDetail,CandidateView,CandidateDetail,ResultView,
    AllocationView,GroupEvidence,IssueView,ReviewRequest,ReviewView,ResolveRequest)
from app.normalization.service import scoped
from app.reconciliation.service import create_run,enqueue,review,lock_tenant,audit
from app.services.persistence import TenantContext,RecordNotFound

router=APIRouter(tags=['reconciliation'],dependencies=[Depends(development_context)])
Context=Depends(development_context); Database=Depends(get_db)

def result_view(db,row):
    allocations=db.scalars(select(m.MatchAllocation).where(m.MatchAllocation.tenant_id==row.tenant_id,
        m.MatchAllocation.reconciliation_run_id==row.reconciliation_run_id,
        (m.MatchAllocation.source_event_id==row.financial_event_id)|(m.MatchAllocation.target_event_id==row.financial_event_id))).all()
    used=sum(a.allocated_amount_minor for a in allocations)
    last_review=db.scalar(select(m.ReviewDecision).join(m.MatchCandidate,m.MatchCandidate.id==m.ReviewDecision.candidate_id).where(
        m.ReviewDecision.tenant_id==row.tenant_id,m.MatchCandidate.tenant_id==row.tenant_id,
        m.MatchCandidate.reconciliation_run_id==row.reconciliation_run_id,
        m.MatchCandidate.source_event_ids.contains([str(row.financial_event_id)])|m.MatchCandidate.target_event_ids.contains([str(row.financial_event_id)]))
        .order_by(m.ReviewDecision.created_at.desc(),m.ReviewDecision.id.desc()).limit(1))
    state=('matched' if used==row.eligible_minor else 'partially_matched') if used else row.classification
    if not used and last_review and last_review.action in ['reject','defer']:
        state='pending_review'
    data={key:getattr(row,key) for key in ResultView.model_fields if not key.startswith('effective_')}
    return ResultView(**data,effective_classification=state,effective_allocated_minor=used,effective_remaining_minor=row.eligible_minor-used)

def paged(db,ctx,model,schema,limit,offset,clauses=(),sort='created_at',descending=False):
    predicates=[model.tenant_id==ctx.tenant_id,*clauses]
    order=getattr(model,sort)
    rows=db.scalars(select(model).where(*predicates).order_by(order.desc() if descending else order,model.id).limit(limit).offset(offset)).all()
    return {'items':[result_view(db,row) if model is m.ReconciliationResult else schema.model_validate(row) for row in rows],
        'total':db.scalar(select(func.count()).select_from(model).where(*predicates)),'limit':limit,'offset':offset}

def job_for(db,ctx,run_id):
    row=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.tenant_id==ctx.tenant_id,m.ReconciliationExecution.reconciliation_run_id==run_id))
    if row is None: raise RecordNotFound()
    return row

@router.post('/reconciliation/runs',response_model=ExecutionView,status_code=202)
def new_run(data:RunRequest,ctx:TenantContext=Context,db:Session=Database):
    job=create_run(db,ctx,data); db.commit(); return job

@router.get('/reconciliation/runs',response_model=Page[ExecutionView])
def runs(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),status:str|None=None,
    sort:str=Query('created_at',pattern='^(created_at|started_at|completed_at|status)$'),descending:bool=False,ctx:TenantContext=Context,db:Session=Database):
    return paged(db,ctx,m.ReconciliationExecution,ExecutionView,limit,offset,[m.ReconciliationExecution.status==status] if status else [],sort,descending)

@router.get('/reconciliation/runs/{run_id}',response_model=RunDetail)
def run_detail(run_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    job=job_for(db,ctx,run_id); run=scoped(db,ctx,m.ReconciliationRun,run_id)
    return {'execution':job,'snapshot':run.input_snapshot,'engine_version':run.engine_version,'policy_version':run.policy_version}

@router.post('/reconciliation/runs/{run_id}/execute',response_model=ExecutionView,status_code=202)
def execute_run(run_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    job=enqueue(db,ctx,run_id); db.commit(); return job

@router.get('/reconciliation/runs/{run_id}/summary',response_model=ExecutionView)
def summary(run_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    return job_for(db,ctx,run_id)

@router.get('/reconciliation/runs/{run_id}/results',response_model=Page[ResultView])
def results(run_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),classification:str|None=None,
    sort:str=Query('created_at',pattern='^(created_at|classification|remaining_minor)$'),descending:bool=False,ctx:TenantContext=Context,db:Session=Database):
    job_for(db,ctx,run_id)
    clauses=[m.ReconciliationResult.reconciliation_run_id==run_id]
    if classification: clauses.append(m.ReconciliationResult.classification==classification)
    return paged(db,ctx,m.ReconciliationResult,ResultView,limit,offset,clauses,sort,descending)

@router.get('/reconciliation/runs/{run_id}/candidates',response_model=Page[CandidateView])
def candidates(run_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),decision:str|None=None,ctx:TenantContext=Context,db:Session=Database):
    job_for(db,ctx,run_id); clauses=[m.MatchCandidate.reconciliation_run_id==run_id]
    if decision: clauses.append(m.MatchCandidate.decision==decision)
    return paged(db,ctx,m.MatchCandidate,CandidateView,limit,offset,clauses)

@router.get('/match-groups',response_model=Page[MatchGroupRead])
def groups(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),reconciliation_run_id:UUID|None=None,match_status:str|None=None,
    sort:str=Query('created_at',pattern='^(created_at|match_status)$'),descending:bool=False,ctx:TenantContext=Context,db:Session=Database):
    clauses=[getattr(m.MatchGroup,k)==v for k,v in [('reconciliation_run_id',reconciliation_run_id),('match_status',match_status)] if v is not None]
    return paged(db,ctx,m.MatchGroup,MatchGroupRead,limit,offset,clauses,sort,descending)

@router.get('/match-groups/{match_group_id}',response_model=MatchGroupRead)
def group_detail(match_group_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    return scoped(db,ctx,m.MatchGroup,match_group_id)

@router.get('/match-groups/{match_group_id}/evidence',response_model=GroupEvidence)
def group_evidence(match_group_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    group=scoped(db,ctx,m.MatchGroup,match_group_id)
    allocations=db.scalars(select(m.MatchAllocation).where(m.MatchAllocation.tenant_id==ctx.tenant_id,m.MatchAllocation.match_group_id==group.id).order_by(m.MatchAllocation.id)).all()
    ids={a.candidate_id for a in allocations}
    rows=db.scalars(select(m.MatchCandidate).where(m.MatchCandidate.tenant_id==ctx.tenant_id,m.MatchCandidate.id.in_(ids))).all()
    return {'group':group,'allocations':allocations,'candidates':rows}

def classified(db,ctx,kind,limit,offset,run_id=None):
    clauses=[m.ReconciliationResult.classification==kind]
    if run_id: clauses.append(m.ReconciliationResult.reconciliation_run_id==run_id)
    return paged(db,ctx,m.ReconciliationResult,ResultView,limit,offset,clauses)

@router.get('/reconciliation/unmatched',response_model=Page[ResultView])
def unmatched(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),run_id:UUID|None=None,ctx:TenantContext=Context,db:Session=Database):
    return classified(db,ctx,'unmatched',limit,offset,run_id)

@router.get('/reconciliation/ambiguous',response_model=Page[ResultView])
def ambiguous(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),run_id:UUID|None=None,ctx:TenantContext=Context,db:Session=Database):
    return classified(db,ctx,'ambiguous',limit,offset,run_id)

@router.get('/reconciliation/conflicts',response_model=Page[ResultView])
def conflicts(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),run_id:UUID|None=None,ctx:TenantContext=Context,db:Session=Database):
    return classified(db,ctx,'conflict',limit,offset,run_id)

@router.get('/discrepancies',response_model=Page[IssueView])
def discrepancies(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),reconciliation_run_id:UUID|None=None,status:str|None=None,
    category:str|None=None,discrepancy_type:str|None=None,match_group_id:UUID|None=None,
    sort:str=Query('created_at',pattern='^(created_at|severity|status)$'),descending:bool=False,ctx:TenantContext=Context,db:Session=Database):
    clauses=[getattr(m.Discrepancy,k)==v for k,v in [('status',status),('category',category),('discrepancy_type',discrepancy_type),('match_group_id',match_group_id)] if v is not None]
    if reconciliation_run_id:
        ids=select(m.ReconciliationIssueOccurrence.discrepancy_id).where(m.ReconciliationIssueOccurrence.tenant_id==ctx.tenant_id,
            m.ReconciliationIssueOccurrence.reconciliation_run_id==reconciliation_run_id)
        clauses.append((m.Discrepancy.reconciliation_run_id==reconciliation_run_id)|m.Discrepancy.id.in_(ids))
    return paged(db,ctx,m.Discrepancy,IssueView,limit,offset,clauses,sort,descending)

@router.get('/discrepancies/{discrepancy_id}',response_model=IssueView)
def discrepancy_detail(discrepancy_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    return scoped(db,ctx,m.Discrepancy,discrepancy_id)

@router.post('/discrepancies/{discrepancy_id}/resolve',response_model=IssueView)
def resolve(discrepancy_id:UUID,data:ResolveRequest,ctx:TenantContext=Context,db:Session=Database):
    lock_tenant(db,ctx.tenant_id); row=scoped(db,ctx,m.Discrepancy,discrepancy_id,lock=True)
    row.status=data.status; row.resolved_at=datetime.now(timezone.utc)
    audit(db,ctx,'reconciliation.issue_resolution','discrepancies',row.id,{'status':data.status,'comments':data.comments})
    db.commit(); return row

@router.get('/reviews/pending',response_model=Page[CandidateView])
def pending_reviews(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),run_id:UUID|None=None,ctx:TenantContext=Context,db:Session=Database):
    latest=aliased(m.ReviewDecision); later=aliased(m.ReviewDecision)
    rejected=select(latest.candidate_id).where(latest.tenant_id==ctx.tenant_id,latest.action=='reject',
        ~select(later.id).where(later.tenant_id==latest.tenant_id,later.candidate_id==latest.candidate_id,later.decision_number>latest.decision_number).exists())
    allocated=select(m.MatchAllocation.candidate_id).where(m.MatchAllocation.tenant_id==ctx.tenant_id)
    clauses=[m.MatchCandidate.decision.in_(['ambiguous','pending_review','conflict']),~m.MatchCandidate.id.in_(rejected),~m.MatchCandidate.id.in_(allocated)]
    if run_id: clauses.append(m.MatchCandidate.reconciliation_run_id==run_id)
    return paged(db,ctx,m.MatchCandidate,CandidateView,limit,offset,clauses)

@router.get('/reviews/{candidate_id}',response_model=CandidateDetail)
def compare(candidate_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    candidate=scoped(db,ctx,m.MatchCandidate,candidate_id); run=scoped(db,ctx,m.ReconciliationRun,candidate.reconciliation_run_id)
    return {'candidate':candidate,'source_records':[r for r in run.input_snapshot['records'] if r['id'] in candidate.source_event_ids],
        'target_records':[r for r in run.input_snapshot['records'] if r['id'] in candidate.target_event_ids]}

@router.get('/reviews/{candidate_id}/history',response_model=Page[ReviewView])
def history(candidate_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.MatchCandidate,candidate_id)
    return paged(db,ctx,m.ReviewDecision,ReviewView,limit,offset,[m.ReviewDecision.candidate_id==candidate_id],sort='decision_number')

def review_action(action):
    def decide(candidate_id:UUID,data:ReviewRequest,ctx:TenantContext=Context,db:Session=Database):
        decision=review(db,ctx,candidate_id,action,data.request_key,data.comments); db.commit(); return decision
    return decide

for action in ['accept','reject','defer']:
    router.add_api_route('/reviews/{candidate_id}/'+action,review_action(action),methods=['POST'],response_model=ReviewView,name='review_'+action)
