"""Protected financial verification APIs; no source mutation or financial approval workflow."""
from uuid import UUID
from fastapi import APIRouter,Depends,Query
from sqlalchemy import select,func
from sqlalchemy.orm import Session
from app import models as m
from app.api.access import development_context
from app.database.session import get_db
from app.normalization.service import scoped
from app.services.persistence import TenantContext,RecordNotFound
from app.financial_integrity.service import create_verification,add_fee_policy
from app.financial_integrity.engine import catalogue
from app.schemas.common import Page
from app.schemas.integrity import VerifyRequest,FeeDefinition,RunView,RunDetail,CheckView,FeePolicyView,RuleView,FinancialIssueView
from app.schemas.matching import IssueView
router=APIRouter(tags=['financial integrity'],dependencies=[Depends(development_context)])
Context=Depends(development_context); Database=Depends(get_db)

def page(db,ctx,model,view,limit,offset,*clauses):
    predicates=[model.tenant_id==ctx.tenant_id,*clauses]
    order=(model.ordinal,) if model is m.FinancialVerificationResult else (model.created_at,model.id)
    rows=db.scalars(select(model).where(*predicates).order_by(*order).limit(limit).offset(offset)).all()
    return {'items':[view.model_validate(row) for row in rows],'total':db.scalar(select(func.count()).select_from(model).where(*predicates)),'limit':limit,'offset':offset}

@router.post('/financial-integrity/verify',response_model=RunView,status_code=202)
def verify(data:VerifyRequest,ctx:TenantContext=Context,db:Session=Database):
    row=create_verification(db,ctx,data); db.commit(); return row

@router.get('/financial-integrity/runs',response_model=Page[RunView])
def runs(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),reconciliation_run_id:UUID|None=None,status:str|None=None,
    verification_status:str|None=None,scope:str|None=None,ctx:TenantContext=Context,db:Session=Database):
    clauses=[getattr(m.FinancialVerificationRun,k)==v for k,v in [('reconciliation_run_id',reconciliation_run_id),('status',status),('verification_status',verification_status),('scope',scope)] if v is not None]
    return page(db,ctx,m.FinancialVerificationRun,RunView,limit,offset,*clauses)

@router.get('/financial-integrity/runs/{run_id}',response_model=RunDetail)
def run_detail(run_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    row=scoped(db,ctx,m.FinancialVerificationRun,run_id); return {'run':row,'snapshot':row.snapshot}

@router.get('/financial-integrity/runs/{run_id}/results',response_model=Page[CheckView])
def results(run_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),status:str|None=None,rule_id:str|None=None,
    category:str|None=None,ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.FinancialVerificationRun,run_id)
    clauses=[m.FinancialVerificationResult.verification_run_id==run_id]
    clauses.extend(getattr(m.FinancialVerificationResult,k)==v for k,v in [('status',status),('rule_id',rule_id),('category',category)] if v is not None)
    return page(db,ctx,m.FinancialVerificationResult,CheckView,limit,offset,*clauses)

@router.get('/financial-integrity/runs/{run_id}/summary',response_model=RunView)
def summary(run_id:UUID,ctx:TenantContext=Context,db:Session=Database): return scoped(db,ctx,m.FinancialVerificationRun,run_id)

@router.post('/settlements/{settlement_id}/verify',response_model=RunView,status_code=202)
def verify_settlement(settlement_id:UUID,data:VerifyRequest,ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.SettlementBatch,settlement_id)
    data=data.model_copy(update={'settlement_ids':list(set(data.settlement_ids+[settlement_id]))})
    row=create_verification(db,ctx,data,'settlement'); db.commit(); return row

@router.get('/settlements/{settlement_id}/verification',response_model=Page[CheckView])
def settlement_reports(settlement_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.SettlementBatch,settlement_id)
    return page(db,ctx,m.FinancialVerificationResult,CheckView,limit,offset,m.FinancialVerificationResult.settlement_id==settlement_id)

@router.post('/payouts/{payout_id}/verify',response_model=RunView,status_code=202)
def verify_payout(payout_id:UUID,data:VerifyRequest,ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.Payout,payout_id)
    data=data.model_copy(update={'payout_ids':list(set(data.payout_ids+[payout_id]))})
    row=create_verification(db,ctx,data,'payout'); db.commit(); return row

@router.get('/payouts/{payout_id}/verification',response_model=Page[CheckView])
def payout_reports(payout_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.Payout,payout_id)
    return page(db,ctx,m.FinancialVerificationResult,CheckView,limit,offset,m.FinancialVerificationResult.payout_id==payout_id)

@router.post('/ledger/verify',response_model=RunView,status_code=202)
def verify_ledger(data:VerifyRequest,ctx:TenantContext=Context,db:Session=Database):
    row=create_verification(db,ctx,data,'ledger'); db.commit(); return row

@router.get('/ledger/verification/{run_id}',response_model=RunDetail)
def ledger_report(run_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    row=scoped(db,ctx,m.FinancialVerificationRun,run_id)
    if row.scope!='ledger': raise RecordNotFound()
    return {'run':row,'snapshot':row.snapshot}

@router.get('/financial-integrity/fee-policies',response_model=Page[FeePolicyView])
def fee_policies(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),provider_id:UUID|None=None,currency:str|None=None,kind:str|None=None,ctx:TenantContext=Context,db:Session=Database):
    clauses=[getattr(m.FeePolicy,k)==v for k,v in [('provider_id',provider_id),('currency',currency),('kind',kind)] if v is not None]
    return page(db,ctx,m.FeePolicy,FeePolicyView,limit,offset,*clauses)

@router.post('/financial-integrity/fee-policies',response_model=FeePolicyView,status_code=201)
def new_fee_policy(data:FeeDefinition,ctx:TenantContext=Context,db:Session=Database):
    row=add_fee_policy(db,ctx,data); db.commit(); return row

@router.get('/financial-integrity/rules',response_model=Page[RuleView])
def rules(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),category:str|None=None):
    items=[r for r in catalogue() if not category or r['category']==category]
    return {'items':items[offset:offset+limit],'total':len(items),'limit':limit,'offset':offset}

@router.get('/financial-integrity/rules/{rule_id}',response_model=RuleView)
def rule(rule_id:str):
    for item in catalogue():
        if item['rule_id']==rule_id: return item
    raise RecordNotFound()


def financial_issue(db,ctx,row):
    return FinancialIssueView(id=row.id,discrepancy=IssueView.model_validate(scoped(db,ctx,m.Discrepancy,row.discrepancy_id)),
        verification_run_id=row.verification_run_id,check=CheckView.model_validate(scoped(db,ctx,m.FinancialVerificationResult,row.result_id)))

@router.get('/financial-integrity/discrepancies',response_model=Page[FinancialIssueView])
def discrepancies(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),verification_run_id:UUID|None=None,code:str|None=None,
    reconciliation_run_id:UUID|None=None,ctx:TenantContext=Context,db:Session=Database):
    predicates=[m.FinancialDiscrepancyEvidence.tenant_id==ctx.tenant_id]
    if verification_run_id: predicates.append(m.FinancialDiscrepancyEvidence.verification_run_id==verification_run_id)
    if code or reconciliation_run_id:
        checks=select(m.FinancialVerificationResult.id).where(m.FinancialVerificationResult.tenant_id==ctx.tenant_id)
        if code: checks=checks.where(m.FinancialVerificationResult.code==code)
        if reconciliation_run_id: checks=checks.where(m.FinancialVerificationResult.reconciliation_run_id==reconciliation_run_id)
        predicates.append(m.FinancialDiscrepancyEvidence.result_id.in_(checks))
    rows=db.scalars(select(m.FinancialDiscrepancyEvidence).where(*predicates).order_by(m.FinancialDiscrepancyEvidence.created_at,m.FinancialDiscrepancyEvidence.id).limit(limit).offset(offset)).all()
    return {'items':[financial_issue(db,ctx,row) for row in rows],'total':db.scalar(select(func.count()).select_from(m.FinancialDiscrepancyEvidence).where(*predicates)),'limit':limit,'offset':offset}

@router.get('/financial-integrity/discrepancies/{discrepancy_id}',response_model=FinancialIssueView)
def discrepancy_detail(discrepancy_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    return financial_issue(db,ctx,scoped(db,ctx,m.FinancialDiscrepancyEvidence,discrepancy_id))
