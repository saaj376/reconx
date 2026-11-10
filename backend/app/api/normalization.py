"""Versioned tenant-scoped normalization operations using existing operator authorization."""
from uuid import UUID
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from app import models as m
from app.api.access import development_context
from app.database.session import get_db
from app.services.persistence import TenantContext, RecordNotFound, InvalidOperation
from app.normalization.service import schedule, scoped, reprocess, review
from app.normalization.registry import registry
from app.normalization.engine import RULES
from app.schemas.common import Page
from app.schemas.normalization import (NormalizeRequest,BatchRequest,BatchView,JobView,AttemptView,AttemptDetail,
    FindingView,MappingView,ProviderView,SchemaView,RuleView,QuarantineView,QuarantineDetail,ReviewRequest,
    ReviewView,QualitySummary,ProviderQuality,ErrorQuality)

router=APIRouter(dependencies=[Depends(development_context)],tags=['normalization'])
Context=Depends(development_context)
Database=Depends(get_db)

def finding_view(db,row):
    data={name:getattr(row,name) for name in FindingView.model_fields if name!='validation_status'}
    data['validation_status']=db.get(m.NormalizationAttempt,row.attempt_id).outcome
    return FindingView(**data)

def page(db,ctx,model,view,limit,offset,*clauses):
    filters=[model.tenant_id==ctx.tenant_id,*clauses]
    ordering = (model.attempt_number,) if model is m.NormalizationAttempt else (model.created_at,model.id)
    rows=db.scalars(select(model).where(*filters).order_by(*ordering).limit(limit).offset(offset)).all()
    return {'items':[finding_view(db,row) if model is m.ValidationFinding else view.model_validate(row) for row in rows],
            'total':db.scalar(select(func.count()).select_from(model).where(*filters)), 'limit':limit,'offset':offset}

def detail(db,attempt):
    rows=db.scalars(select(m.ValidationFinding).where(m.ValidationFinding.tenant_id==attempt.tenant_id,
        m.ValidationFinding.attempt_id==attempt.id).order_by(m.ValidationFinding.rule_id,m.ValidationFinding.code)).all()
    return AttemptDetail(attempt=AttemptView.model_validate(attempt),findings=[finding_view(db,row) for row in rows])

@router.post('/normalization/events/{raw_event_id}',response_model=JobView,status_code=202)
def request_event(raw_event_id:UUID,data:NormalizeRequest,ctx:TenantContext=Context,db:Session=Database):
    job=schedule(db,ctx,raw_event_id,**data.model_dump())
    db.commit()
    return job

@router.post('/normalization/batches',response_model=BatchView,status_code=202)
def request_batch(data:BatchRequest,ctx:TenantContext=Context,db:Session=Database):
    options=data.model_dump(exclude={'raw_event_ids'})
    # Stable order avoids cross-batch source-lock inversion; response retains caller order.
    by_id={raw_id:schedule(db,ctx,raw_id,**options) for raw_id in sorted(data.raw_event_ids)}
    db.commit()
    return {'jobs':[by_id[identifier] for identifier in data.raw_event_ids]}

@router.get('/normalization/jobs',response_model=Page[JobView])
def jobs(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),provider_id:UUID|None=None,
         status:str|None=None,ctx:TenantContext=Context,db:Session=Database):
    clauses=[getattr(m.NormalizationJob,k)==v for k,v in [('provider_id',provider_id),('status',status)] if v is not None]
    return page(db,ctx,m.NormalizationJob,JobView,limit,offset,*clauses)

@router.get('/normalization/jobs/{job_id}',response_model=JobView)
def job_detail(job_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    return scoped(db,ctx,m.NormalizationJob,job_id)

@router.get('/normalization/events/{event_id}',response_model=AttemptDetail)
def event_detail(event_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    # Canonical event IDs are distinct from raw IDs; attempt IDs also locate quarantined results.
    attempt=db.scalar(select(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==ctx.tenant_id,
        (m.NormalizationAttempt.canonical_event_id==event_id)|(m.NormalizationAttempt.id==event_id))
        .order_by(m.NormalizationAttempt.attempt_number.desc()).limit(1))
    if attempt is None:
        raise RecordNotFound()
    return detail(db,attempt)

@router.get('/normalization/history/{raw_event_id}',response_model=Page[AttemptView])
def history(raw_event_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.RawEvent,raw_event_id)
    return page(db,ctx,m.NormalizationAttempt,AttemptView,limit,offset,m.NormalizationAttempt.raw_event_id==raw_event_id)

@router.get('/normalization/providers',response_model=Page[ProviderView])
def providers(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    rows=db.scalars(select(m.Provider).where(m.Provider.tenant_id==ctx.tenant_id).order_by(m.Provider.created_at,m.Provider.id).limit(limit).offset(offset)).all()
    return {'items':[{'id':row.id,'name':row.name,'adapter_type':row.adapter_type,'status':row.status,
        'supported_mappings':registry.describe(row.adapter_type)} for row in rows],
        'total':db.scalar(select(func.count()).select_from(m.Provider).where(m.Provider.tenant_id==ctx.tenant_id)), 'limit':limit,'offset':offset}

@router.get('/normalization/providers/{provider_id}/mappings',response_model=Page[MappingView])
def mappings(provider_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.Provider,provider_id)
    return page(db,ctx,m.ProviderMappingVersion,MappingView,limit,offset,m.ProviderMappingVersion.provider_id==provider_id)

@router.get('/normalization/providers/{provider_id}/schemas',response_model=SchemaView)
def schemas(provider_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    provider=scoped(db,ctx,m.Provider,provider_id)
    return {'schemas':registry.describe(provider.adapter_type)}

@router.get('/normalization/validation-rules',response_model=list[RuleView])
def rules():
    return RULES

@router.get('/normalization/validation-results/{event_id}',response_model=Page[FindingView])
def validation_results(event_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    found=event_detail(event_id,ctx,db)
    # Return this exact attempt's results; previous attempts remain available by their IDs/history.
    return page(db,ctx,m.ValidationFinding,FindingView,limit,offset,m.ValidationFinding.attempt_id==found.attempt.id)

@router.get('/quarantine',response_model=Page[QuarantineView])
def quarantine(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),provider_id:UUID|None=None,
               category:str|None=Query(None,pattern=r'^(structural|financial|temporal|semantic)$'),
               status:str|None=None,ctx:TenantContext=Context,db:Session=Database):
    clauses=[getattr(m.QuarantinedRecord,k)==v for k,v in [('provider_id',provider_id),('status',status)] if v is not None]
    if category:
        ids=select(m.ValidationFinding.attempt_id).where(m.ValidationFinding.tenant_id==ctx.tenant_id,
            m.ValidationFinding.severity=='error',m.ValidationFinding.rule_id.like(category+'.%'))
        clauses.append(m.QuarantinedRecord.attempt_id.in_(ids))
    return page(db,ctx,m.QuarantinedRecord,QuarantineView,limit,offset,*clauses)

@router.get('/quarantine/{record_id}',response_model=QuarantineDetail)
def quarantine_detail(record_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    record=scoped(db,ctx,m.QuarantinedRecord,record_id)
    return {'record':record,'validation':detail(db,scoped(db,ctx,m.NormalizationAttempt,record.attempt_id))}

@router.get('/quarantine/{record_id}/reviews',response_model=Page[ReviewView])
def reviews(record_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.QuarantinedRecord,record_id)
    return page(db,ctx,m.QuarantineReview,ReviewView,limit,offset,m.QuarantineReview.quarantine_id==record_id)

@router.post('/quarantine/{record_id}/review',response_model=ReviewView)
def review_record(record_id:UUID,data:ReviewRequest,ctx:TenantContext=Context,db:Session=Database):
    result=review(db,ctx,record_id,data.action,data.reason)
    db.commit()
    return result

@router.post('/quarantine/{record_id}/reprocess',response_model=JobView,status_code=202)
def reprocess_record(record_id:UUID,data:NormalizeRequest,ctx:TenantContext=Context,db:Session=Database):
    if data.payment_reference_id:
        raise InvalidOperation('Reprocessing quarantine does not add payment identity; schedule an explicit normalization job instead')
    result=reprocess(db,ctx,record_id,data.request_key,data.mapping_version,data.reason)
    db.commit()
    return result

@router.get('/data-quality/summary',response_model=QualitySummary)
def quality_summary(ctx:TenantContext=Context,db:Session=Database):
    counts=dict(db.execute(select(m.NormalizationAttempt.outcome,func.count()).where(m.NormalizationAttempt.tenant_id==ctx.tenant_id)
        .group_by(m.NormalizationAttempt.outcome)).all())
    jobs=dict(db.execute(select(m.NormalizationJob.status,func.count()).where(m.NormalizationJob.tenant_id==ctx.tenant_id)
        .group_by(m.NormalizationJob.status)).all())
    return dict(total_attempts=sum(counts.values()),accepted=counts.get('accepted',0),accepted_with_warnings=counts.get('accepted_with_warnings',0),
        quarantined=counts.get('quarantined',0),rejected=counts.get('rejected',0),pending_jobs=jobs.get('pending',0),failed_jobs=jobs.get('failed',0),
        open_quarantine=db.scalar(select(func.count()).select_from(m.QuarantinedRecord).where(m.QuarantinedRecord.tenant_id==ctx.tenant_id,m.QuarantinedRecord.status!='resolved')))

@router.get('/data-quality/providers',response_model=Page[ProviderQuality])
def provider_quality(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    stmt=select(m.NormalizationAttempt.provider_id,m.NormalizationAttempt.outcome,func.count().label('count')).where(
        m.NormalizationAttempt.tenant_id==ctx.tenant_id).group_by(m.NormalizationAttempt.provider_id,m.NormalizationAttempt.outcome)
    return {'items':db.execute(stmt.order_by(m.NormalizationAttempt.provider_id,m.NormalizationAttempt.outcome).limit(limit).offset(offset)).mappings().all(),
            'total':db.scalar(select(func.count()).select_from(stmt.subquery())),'limit':limit,'offset':offset}

@router.get('/data-quality/errors',response_model=Page[ErrorQuality])
def error_quality(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),provider_id:UUID|None=None,ctx:TenantContext=Context,db:Session=Database):
    stmt=select(m.ValidationFinding.code,m.ValidationFinding.severity,m.ValidationFinding.rule_id,func.count().label('count')).where(
        m.ValidationFinding.tenant_id==ctx.tenant_id,m.ValidationFinding.severity!='info')
    if provider_id:
        stmt=stmt.where(m.ValidationFinding.provider_id==provider_id)
    stmt=stmt.group_by(m.ValidationFinding.code,m.ValidationFinding.severity,m.ValidationFinding.rule_id)
    return {'items':db.execute(stmt.order_by(m.ValidationFinding.rule_id,m.ValidationFinding.code,m.ValidationFinding.severity).limit(limit).offset(offset)).mappings().all(),
            'total':db.scalar(select(func.count()).select_from(stmt.subquery())),'limit':limit,'offset':offset}
