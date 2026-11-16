"""Protected provider management; secrets are configured server-side only."""
from uuid import UUID
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import array
from app import models as m
from app.api.access import development_context
from app.core.config import get_settings
from app.database.session import get_db
from app.normalization.service import scoped
from app.services.persistence import TenantContext, InvalidOperation
from app.connectors.base import ProviderError
from app.connectors.service import create_connection, schedule_sync, adapter_for
from app.reconciliation.service import audit
from app.schemas.connection import ConnectionCreate, ConnectionUpdate, ConnectionView, SyncRequest, SyncView

router=APIRouter(prefix='/provider-connections',tags=['provider connections'])


@router.post('',response_model=ConnectionView,status_code=201)
def create(data:ConnectionCreate,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=create_connection(db,ctx,data);db.commit();return row


@router.get('',response_model=list[ConnectionView])
def connections(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    return db.scalars(select(m.ProviderConnection).where(m.ProviderConnection.tenant_id==ctx.tenant_id)
        .order_by(m.ProviderConnection.created_at,m.ProviderConnection.id).limit(limit).offset(offset)).all()


@router.get('/{connection_id}',response_model=ConnectionView)
def detail(connection_id:UUID,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    return scoped(db,ctx,m.ProviderConnection,connection_id)


@router.patch('/{connection_id}',response_model=ConnectionView)
def update(connection_id:UUID,data:ConnectionUpdate,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=scoped(db,ctx,m.ProviderConnection,connection_id,lock=True)
    row.name=data.name;db.commit();return row


@router.post('/{connection_id}/test')
def test_connection(connection_id:UUID,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=scoped(db,ctx,m.ProviderConnection,connection_id,lock=True)
    if row.status=='DISCONNECTED':raise InvalidOperation('Reconnect before testing')
    adapter=None
    try:
        adapter=adapter_for(row)
        result=adapter.validate_connection();row.status='CONNECTED'
    except ProviderError as exc:
        row.status='ERROR';result={'authenticated':False,'error':exc.code}
    finally:
        if adapter:adapter.close()
    settings=get_settings()
    result['webhook_configured']=bool(settings.paypal_webhook_id and settings.paypal_webhook_connection_id==row.id)
    audit(db,ctx,'provider.connection_tested','provider_connections',row.id,{'status':row.status})
    db.commit();return result


@router.post('/{connection_id}/disconnect',response_model=ConnectionView)
def disconnect(connection_id:UUID,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=scoped(db,ctx,m.ProviderConnection,connection_id,lock=True);row.status='DISCONNECTED'
    for job in db.scalars(select(m.ProviderSync).where(m.ProviderSync.tenant_id==ctx.tenant_id,
        m.ProviderSync.connection_id==row.id,m.ProviderSync.status.in_(['PENDING','RUNNING']))).all():job.status='PAUSED'
    audit(db,ctx,'provider.disconnected','provider_connections',row.id,{})
    db.commit();return row


@router.post('/{connection_id}/reconnect',response_model=ConnectionView)
def reconnect(connection_id:UUID,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=scoped(db,ctx,m.ProviderConnection,connection_id,lock=True);row.status='CONFIGURED'
    audit(db,ctx,'provider.reconnected','provider_connections',row.id,{})
    db.commit();return row


@router.post('/{connection_id}/sync',response_model=SyncView,status_code=202)
def sync(connection_id:UUID,data:SyncRequest,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=schedule_sync(db,ctx,connection_id,data);db.commit();return row


@router.get('/{connection_id}/syncs',response_model=list[SyncView])
def syncs(connection_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    scoped(db,ctx,m.ProviderConnection,connection_id)
    return db.scalars(select(m.ProviderSync).where(m.ProviderSync.tenant_id==ctx.tenant_id,m.ProviderSync.connection_id==connection_id)
        .order_by(m.ProviderSync.created_at.desc(),m.ProviderSync.id).limit(limit).offset(offset)).all()


@router.post('/{connection_id}/syncs/{sync_id}/{action}',response_model=SyncView)
def transition(connection_id:UUID,sync_id:UUID,action:str,ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    scoped(db,ctx,m.ProviderConnection,connection_id,lock=True)
    row=scoped(db,ctx,m.ProviderSync,sync_id,lock=True)
    if row.connection_id!=connection_id:raise HTTPException(404,'Sync not found')
    if action=='pause' and row.status in ('PENDING','RUNNING'):row.status='PAUSED'
    elif action=='resume' and row.status in ('PAUSED','FAILED'):
        connection=scoped(db,ctx,m.ProviderConnection,connection_id)
        if connection.status=='DISCONNECTED':raise InvalidOperation('Reconnect before resuming')
        row.status='PENDING';row.retry_count=0;row.next_retry_at=None;row.completed_at=None
    else:raise InvalidOperation('Unsupported sync transition')
    audit(db,ctx,'provider.sync_'+action,'provider_syncs',row.id,{'checkpoint':row.checkpoint})
    db.commit();return row


@router.get('/{connection_id}/records')
def records(connection_id:UUID,limit:int=Query(25,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    row=scoped(db,ctx,m.ProviderConnection,connection_id)
    raws=db.scalars(select(m.RawEvent).where(m.RawEvent.tenant_id==ctx.tenant_id,m.RawEvent.provider_id==row.provider_id)
        .order_by(m.RawEvent.received_at.desc(),m.RawEvent.id).limit(limit).offset(offset)).all()
    output=[]
    for raw in raws:
        events=db.scalars(select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==ctx.tenant_id,m.FinancialEvent.raw_event_id==raw.id)).all()
        event_ids=[e.id for e in events]
        attempts=db.scalars(select(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==ctx.tenant_id,m.NormalizationAttempt.raw_event_id==raw.id)).all()
        matching=db.scalars(select(m.ReconciliationResult).where(m.ReconciliationResult.tenant_id==ctx.tenant_id,m.ReconciliationResult.financial_event_id.in_(event_ids))).all()
        trust=db.scalars(select(m.TrustEvaluation).where(m.TrustEvaluation.tenant_id==ctx.tenant_id,m.TrustEvaluation.financial_event_id.in_(event_ids))).all()
        verifications=db.scalars(select(m.FinancialVerificationRun).where(m.FinancialVerificationRun.tenant_id==ctx.tenant_id,
            m.FinancialVerificationRun.reconciliation_run_id.in_([r.reconciliation_run_id for r in matching]))).all()
        anomalies=db.scalars(select(m.Anomaly).where(m.Anomaly.tenant_id==ctx.tenant_id,
            m.Anomaly.related_ids.has_any(array([str(e) for e in event_ids])))).all() if event_ids else []
        output.append({'raw_id':str(raw.id),'environment':'SANDBOX','payload':raw.payload,'source_endpoint':raw.source_endpoint,
            'received_at':raw.received_at,'normalization':[{'outcome':a.outcome,'output':a.output} for a in attempts],
            'canonical':[{'id':str(e.id),'event_type':e.event_type,'status':e.lifecycle_status,'amount_minor':e.amount_minor,'currency':e.currency,'reference':e.source_reference} for e in events],
            'reconciliation':[{'run_id':str(r.reconciliation_run_id),'classification':r.classification} for r in matching],
            'financial_integrity':[{'run_id':str(v.id),'status':v.verification_status} for v in verifications],
            'trust':[{'id':str(t.id),'classification':t.classification} for t in trust],
            'anomalies':[{'id':str(a.id),'severity':a.severity,'rule':a.rule_id} for a in anomalies]})
    return output


@router.get('/{connection_id}/syncs/{sync_id}/pages')
def pages(connection_id:UUID,sync_id:UUID,limit:int=Query(10,ge=1,le=25),offset:int=Query(0,ge=0),ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    scoped(db,ctx,m.ProviderConnection,connection_id)
    job=scoped(db,ctx,m.ProviderSync,sync_id)
    if job.connection_id!=connection_id:raise HTTPException(404,'Sync not found')
    rows=db.scalars(select(m.ProviderSourcePage).where(m.ProviderSourcePage.tenant_id==ctx.tenant_id,m.ProviderSourcePage.sync_id==sync_id)
        .order_by(m.ProviderSourcePage.page).limit(limit).offset(offset)).all()
    return [{'id':r.id,'page':r.page,'endpoint':r.endpoint,'payload':r.payload,'metadata':r.metadata_details,'hash':r.payload_hash} for r in rows]
