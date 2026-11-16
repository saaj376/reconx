"""Authenticated asynchronous investigations. Private graph state/prompts are not API outputs."""
from uuid import UUID
from fastapi import APIRouter,Depends,Query,HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app import models as m
from app.api.access import development_context
from app.database.session import get_db
from app.services.persistence import TenantContext,InvalidOperation
from app.reconciliation.service import audit
from app.ai_investigator.configuration import InvestigatorSettings
from app.ai_investigator.repository import create,owned,Repository,now
from app.ai_investigator.schemas import CreateInvestigation,ResumeInvestigation,InvestigationView,Report
from app.ingestion.payloads import fingerprint

router=APIRouter(prefix='/investigations',tags=['AI investigator'])


def view(db,row):
    calls=list(db.scalars(select(m.InvestigationCall).where(m.InvestigationCall.tenant_id==row.tenant_id,m.InvestigationCall.investigation_id==row.id)))
    return InvestigationView(id=row.id,status=row.status,classification=row.classification,workflow_version=row.workflow_version,
        model_provider=row.model_provider,model_version=row.model_version,created_at=row.created_at,updated_at=row.updated_at,
        completed_at=row.completed_at,review_reason=row.review_reason,error_code=row.error_code,request_id=row.correlation_id,
        tool_call_count=sum(c.kind!='model' for c in calls),token_usage={'cached_input_tokens':sum(c.usage.get('cached_input_tokens',0) for c in calls),'input_tokens':sum(c.usage.get('input_tokens',0) for c in calls),
            'output_tokens':sum(c.usage.get('output_tokens',0) for c in calls),'reserved_tokens':sum(c.reserved_tokens for c in calls)})


@router.post('',response_model=InvestigationView,status_code=202)
def new(data:CreateInvestigation,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=create(db,ctx,data,InvestigatorSettings());db.commit();return view(db,row)


@router.get('/{identifier}',response_model=InvestigationView)
def detail(identifier:UUID,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    return view(db,owned(db,ctx,identifier))


@router.get('/{identifier}/report',response_model=Report)
def report(identifier:UUID,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=owned(db,ctx,identifier)
    if not row.report:raise HTTPException(409,'Investigation report is not available yet')
    return Report.model_validate(row.report)


@router.get('/{identifier}/evidence')
def evidence(identifier:UUID,limit:int=Query(25,ge=1,le=50),offset:int=Query(0,ge=0),ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    owned(db,ctx,identifier)
    calls=db.scalars(select(m.InvestigationCall).where(m.InvestigationCall.tenant_id==ctx.tenant_id,
        m.InvestigationCall.investigation_id==identifier,m.InvestigationCall.kind!='model').order_by(m.InvestigationCall.created_at,m.InvestigationCall.id).limit(limit).offset(offset)).all()
    return {'items':[{'evidence_id':c.id,'source_type':c.kind,'tool':c.name,'status':c.status,'timestamp':c.created_at,
        'mcp_request_id':c.response.get('request_id') if c.response else None,'source_completeness':c.response.get('source_completeness') if c.response else None,
        'error_code':c.error_code} for c in calls],'limit':limit,'offset':offset}


@router.get('/{identifier}/events')
def events(identifier:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    owned(db,ctx,identifier)
    rows=db.scalars(select(m.InvestigationEvent).where(m.InvestigationEvent.tenant_id==ctx.tenant_id,m.InvestigationEvent.investigation_id==identifier)
        .order_by(m.InvestigationEvent.created_at,m.InvestigationEvent.id).limit(limit).offset(offset)).all()
    return {'items':[{'id':r.id,'name':r.name,'details':r.details,'timestamp':r.created_at} for r in rows],'limit':limit,'offset':offset}


@router.post('/{identifier}/resume',response_model=InvestigationView,status_code=202)
def resume(identifier:UUID,data:ResumeInvestigation,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=owned(db,ctx,identifier,lock=True);key=str(data.request_key);material=fingerprint(data.model_dump(mode='json'))
    if key in row.resume_history:
        if row.resume_history[key]!=material:raise InvalidOperation('Resume request key has different parameters')
        return view(db,row)
    if row.status!='WAITING_FOR_REVIEW':raise InvalidOperation('Investigation is not waiting for review')
    if data.decision=='clarify' and (data.scope is None or not any(data.scope.model_dump(mode='json').values())):raise InvalidOperation('Explicit clarification scope is required')
    if row.review_reason and row.review_reason.startswith('Provide a canonical') and data.decision!='clarify':raise InvalidOperation('Explicit scope clarification is required')
    row.resume_payload=data.model_dump(mode='json',exclude={'request_key'});row.resume_history={**row.resume_history,key:material}
    row.status='PENDING';row.review_reason=None
    audit(db,ctx,'investigator.resume_requested','investigations',row.id,{'request_id':str(row.correlation_id),'decision':data.decision})
    db.commit();return view(db,row)


@router.post('/{identifier}/cancel',response_model=InvestigationView)
def cancel(identifier:UUID,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=owned(db,ctx,identifier,lock=True)
    if row.status in ('PENDING','RUNNING','WAITING_FOR_REVIEW'):
        row.status='CANCELLED';row.completed_at=now();row.lease_until=None
        audit(db,ctx,'investigator.cancelled','investigations',row.id,{'request_id':str(row.correlation_id)})
    db.commit();return view(db,row)
