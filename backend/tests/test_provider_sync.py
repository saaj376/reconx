"""Real PostgreSQL recovery tests, with explicitly mocked provider HTTP acquisition."""
import os
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import pytest
from sqlalchemy import select, func, text
from sqlalchemy.orm import Session
from app import models as m
from app.connectors.base import Page, ProviderError
from app.connectors.service import create_connection, schedule_sync
from app.connectors.worker import run_one
from app.schemas.connection import ConnectionCreate, SyncRequest
from app.services.persistence import TenantContext, InvalidOperation
from test_ingestion import engine as ingestion_engine

@pytest.fixture
def engine():
    yield from ingestion_engine.__wrapped__()


@pytest.fixture
def connection_world(engine):
    tid,pid=uuid4(),uuid4()
    with Session(engine) as db,db.begin():
        db.add(m.Tenant(id=tid,slug='native-'+tid.hex,display_name='Native Sandbox'));db.flush()
        db.add(m.Provider(id=pid,tenant_id=tid,name='paypal-'+pid.hex,provider_type='paypal',adapter_type='paypal'));db.flush()
        ctx=TenantContext(tid,'provider-test')
        connection=create_connection(db,ctx,ConnectionCreate(provider_id=pid,name='Sandbox'))
        cid=connection.id
    yield ctx,cid,pid
    # The server credential slot is globally unique; fixture cleanup removes only workflow
    # connection after tests where evidence does not exist. Each test gets an isolated engine schema.


class FakeAdapter:
    version='contract-fixture-v1'
    def transactions(self,start,end,page):
        record={'transaction_info':{'transaction_id':'TX-'+str(page),'transaction_event_code':'T0006',
            'transaction_status':'S','transaction_amount':{'value':'12.30','currency_code':'USD'},
            'transaction_initiation_date':'2026-01-01T00:00:00Z'}}
        import json
        payload={'transaction_details':[record],'page':page,'total_pages':2}
        return Page(payload,json.dumps(payload),'/v1/reporting/transactions',[record],page,2)
    def close(self):pass


def enqueue(engine,world):
    ctx,cid,pid=world
    with Session(engine) as db,db.begin():
        job=schedule_sync(db,ctx,cid,SyncRequest(request_key=uuid4(),start=datetime(2026,1,1,tzinfo=timezone.utc),end=datetime(2026,1,2,tzinfo=timezone.utc)))
        return job.id


def test_sync_checkpoint_crash_replay_and_raw_evidence(engine,connection_world):
    world=connection_world;ctx,cid,pid=world;job_id=enqueue(engine,world)
    assert run_one(engine,lambda c:FakeAdapter())
    with Session(engine) as db:
        job=db.get(m.ProviderSync,job_id);assert job.checkpoint==2 and job.accepted==1
    def crash(db,job):raise SystemExit('simulated process death')
    with pytest.raises(SystemExit):run_one(engine,lambda c:FakeAdapter(),crash)
    with Session(engine) as db:
        assert db.get(m.ProviderSync,job_id).checkpoint==2
        assert db.scalar(select(func.count()).select_from(m.ProviderSourcePage))==1
    assert run_one(engine,lambda c:FakeAdapter())
    with Session(engine) as db:
        job=db.get(m.ProviderSync,job_id);assert job.status=='COMPLETED' and job.retrieved==2
        assert db.scalar(select(func.count()).select_from(m.RawEvent))==2
        assert db.scalar(select(func.count()).select_from(m.OutboxEvent))==2
        raw=db.scalar(select(m.RawEvent));assert raw.source_endpoint=='/v1/reporting/transactions'
    enqueue(engine,world)
    run_one(engine,lambda c:FakeAdapter());run_one(engine,lambda c:FakeAdapter())
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(m.RawEvent))==2
        assert sum(db.scalars(select(m.ProviderSync.duplicates)))==2


def test_timeout_retry_keeps_checkpoint_and_pause_does_not_run(engine,connection_world):
    job_id=enqueue(engine,connection_world)
    class Broken(FakeAdapter):
        def transactions(self,*args):raise ProviderError('provider_rate_limited',retryable=True,retry_after=60)
    run_one(engine,lambda c:Broken())
    with Session(engine) as db,db.begin():
        job=db.get(m.ProviderSync,job_id)
        assert job.status=='PENDING' and job.checkpoint==1 and job.last_error=='provider_rate_limited'
        assert job.next_retry_at>datetime.now(timezone.utc)
        assert db.scalar(select(func.count()).select_from(m.RawEvent))==0
        job.status='PAUSED'
    assert not run_one(engine,lambda c:FakeAdapter())


def test_provider_api_authorization_webhook_verification_and_duplicate_delivery(engine,connection_world,monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.database.session import get_db
    from app.core.config import get_settings
    from test_provider_adapters import capture
    import app.api.paypal_webhooks as webhooks
    from pydantic import SecretStr
    ctx,cid,pid=connection_world
    settings=get_settings()
    monkeypatch.setattr(settings,'dev_api_enabled',True)
    monkeypatch.setattr(settings,'dev_tenant_id',ctx.tenant_id)
    monkeypatch.setattr(settings,'dev_api_token',SecretStr('x'*40))
    monkeypatch.setattr(settings,'paypal_webhook_id',SecretStr('configured-webhook'))
    monkeypatch.setattr(settings,'paypal_webhook_connection_id',cid)
    class Verifier:
        valid=True
        def verify_webhook(self,*args):return self.valid
        def close(self):pass
    verifier=Verifier();monkeypatch.setattr(webhooks,'adapter_for',lambda c:verifier)
    app=create_app()
    def db_session():
        with Session(engine) as db:yield db
    app.dependency_overrides[get_db]=db_session
    with TestClient(app) as client:
        assert client.get('/api/v1/provider-connections').status_code==401
        headers={'Authorization':'Bearer '+'x'*40}
        data=client.get('/api/v1/provider-connections',headers=headers).json()
        assert data[0]['id']==str(cid) and 'credential_reference' not in data[0]
        assert client.get('/api/v1/provider-connections',headers=headers|{'x-tenant-id':str(uuid4())}).status_code==400
        url='/api/v1/webhooks/paypal';payload=capture();payload.pop('schema_version')
        verifier.valid=False
        assert client.post(url,json=payload).status_code==400
        with Session(engine) as db:assert db.scalar(select(func.count()).select_from(m.RawEvent))==0
        verifier.valid=True
        assert client.post(url,json=payload).status_code==202
        assert client.post(url,json=payload).status_code==200
        payload['resource']['amount']['value']='99.00'
        assert client.post(url,json=payload).status_code==409
        assert client.post(url,content='{').status_code==400
        assert client.get('/api/v1/provider-connections/'+str(cid)+'/records',headers=headers).status_code==200
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(m.RawEvent))==1
        assert db.scalar(select(func.count()).select_from(m.ProviderWebhookAudit))==5


def test_native_records_execute_existing_stages_3_to_7(engine,connection_world):
    from app.ingestion.worker import dispatch,claim,process
    from app.normalization.service import dispatch as normalization_dispatch
    from app.normalization.dispatcher import run_one as normalize_one
    from app.reconciliation.service import create_run,enqueue as enqueue_matching,execute as execute_matching
    from app.reconciliation.contracts import RunRequest
    from app.financial_integrity.service import create_verification,execute as execute_verification
    from app.financial_integrity.contracts import VerifyRequest
    from app.trust_engine.service import create_job,execute as execute_assessment
    from app.trust_engine.contracts import EvaluationRequest,DetectRequest
    ctx,cid,pid=connection_world
    enqueue(engine,connection_world);run_one(engine,lambda c:FakeAdapter());run_one(engine,lambda c:FakeAdapter())
    dispatch(engine)
    while token:=claim(engine):process(engine,token)
    with Session(engine) as db,db.begin():assert normalization_dispatch(db)==2
    while normalize_one(engine):pass
    with Session(engine) as db,db.begin():
        rows=db.scalars(select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==ctx.tenant_id)).all()
        assert len(rows)==2 and all(r.amount_minor==1230 for r in rows)
        # No invented counterparty: the existing engine must honestly report unmatched data.
        execution=create_run(db,ctx,RunRequest(request_key=uuid4(),source_event_ids=[r.id for r in rows],source_dataset='paypal-sandbox-contract-test',target_dataset='independent-ledger-unavailable'))
        enqueue_matching(db,ctx,execution.reconciliation_run_id);execute_matching(db,execution)
        verification=create_verification(db,ctx,VerifyRequest(request_key=uuid4(),reconciliation_run_id=execution.reconciliation_run_id))
        execute_verification(db,verification)
        trust=create_job(db,ctx,EvaluationRequest(request_key=uuid4(),reconciliation_run_id=execution.reconciliation_run_id,verification_run_id=verification.id),'trust')
        execute_assessment(db,trust)
        detection=create_job(db,ctx,DetectRequest(request_key=uuid4(),provider_ids=[pid],window_start=datetime(2026,1,1,tzinfo=timezone.utc),window_end=datetime(2026,1,2,tzinfo=timezone.utc)),'detect')
        execute_assessment(db,detection)
        assert trust.status=='completed' and detection.status=='completed'
        assert db.scalar(select(func.count()).select_from(m.TrustEvaluation))==2
        assert verification.verification_status!='VERIFIED'
        from app.api.connections import records
        explorer=records(cid,25,0,ctx,db)
        assert len(explorer)==2 and all(row['trust'] and row['financial_integrity'] for row in explorer)


def test_cross_transport_lifecycle_identity_prevents_duplicate_financial_events(engine,connection_world):
    from app.ingestion.service import Ingestion
    from app.ingestion.payloads import canonical
    from app.normalization.service import schedule,execute
    from test_provider_adapters import capture
    ctx,cid,pid=connection_world
    first=capture()
    second={'schema_version':'paypal-capture-v2','resource_kind':'capture','resource':first['resource']|{'create_time':'2026-01-01T00:00:00Z'}}
    with Session(engine) as db,db.begin():
        for i,payload in enumerate([first,second]):
            event,_=Ingestion(db,ctx).accept(pid,payload,canonical(payload),'json',uuid4(),external_id='observation-'+str(i))
            job=schedule(db,ctx,event.raw_event_id,uuid4());attempt=execute(db,job)
        assert attempt.outcome=='quarantined'
        assert db.scalar(select(func.count()).select_from(m.RawEvent))==2
        assert db.scalar(select(func.count()).select_from(m.FinancialEvent))==1
        finding=db.scalar(select(m.ValidationFinding).where(m.ValidationFinding.code=='duplicate_resource_observation'))
        assert finding is not None


def test_late_pending_and_independent_refund_preserve_lifecycle(engine,connection_world):
    from app.ingestion.service import Ingestion
    from app.ingestion.payloads import canonical
    from app.normalization.service import schedule,execute
    from test_provider_adapters import capture
    ctx,cid,pid=connection_world
    completed=capture()
    pending=capture();pending['id']='WH-LATE';pending['event_type']='PAYMENT.CAPTURE.PENDING'
    pending['create_time']='2025-12-31T23:00:00Z';pending['resource']['status']='PENDING'
    refund=capture();refund['id']='WH-REFUND';refund['event_type']='PAYMENT.CAPTURE.REFUNDED'
    refund['resource']['id']='REFUND-ID';refund['resource']['amount']['value']='2.00'
    refund['resource']['supplementary_data']['related_ids']['capture_id']='CAP-ID'
    with Session(engine) as db,db.begin():
        for payload in (completed,pending,refund):
            event,_=Ingestion(db,ctx).accept(pid,payload,canonical(payload),'webhook',uuid4(),external_id=payload['id'])
            execute(db,schedule(db,ctx,event.raw_event_id,uuid4()))
        rows=db.scalars(select(m.FinancialEvent).order_by(m.FinancialEvent.occurred_at,m.FinancialEvent.event_type)).all()
        assert [(r.event_type,r.lifecycle_status) for r in rows]==[('capture','pending'),('capture','completed'),('refund','completed')]
        assert sum(r.amount_minor for r in rows if r.event_type=='refund')==200


def test_connection_foreign_tenant_scope_and_immutable_pages(engine,connection_world):
    from app.normalization.service import scoped
    from app.services.persistence import RecordNotFound
    from sqlalchemy.exc import IntegrityError
    ctx,cid,pid=connection_world
    other_id=uuid4()
    with Session(engine) as db,db.begin():
        db.add(m.Tenant(id=other_id,slug='other-'+other_id.hex,display_name='Other tenant'));db.flush()
        with pytest.raises(RecordNotFound):scoped(db,TenantContext(other_id,'other'),m.ProviderConnection,cid)
    job_id=enqueue(engine,connection_world);run_one(engine,lambda c:FakeAdapter())
    with Session(engine) as db,db.begin():
        page=db.scalar(select(m.ProviderSourcePage))
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                page.original_body='mutated';db.flush()
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.add(m.ProviderSync(tenant_id=other_id,connection_id=cid,provider_id=pid,request_key=uuid4(),
                    request_hash='a'*64,requested_start=datetime(2026,1,1,tzinfo=timezone.utc),requested_end=datetime(2026,1,2,tzinfo=timezone.utc)))
                db.flush()


def test_live_smoke_orchestration_with_explicit_contract_acquisition(engine,connection_world,monkeypatch):
    """Validates the smoke runner, not live PayPal access; acquisition is explicitly replaced."""
    import app.connectors.live_smoke as smoke
    from app.core.config import get_settings
    ctx,cid,pid=connection_world
    monkeypatch.setattr(get_settings(),'dev_api_enabled',True)
    monkeypatch.setattr(get_settings(),'dev_tenant_id',ctx.tenant_id)
    monkeypatch.setattr(smoke,'get_engine',lambda:engine)
    monkeypatch.setattr(smoke,'run_one',lambda target:run_one(target,lambda connection:FakeAdapter()))
    result=smoke.run(cid,datetime(2026,1,1,tzinfo=timezone.utc),datetime(2026,1,2,tzinfo=timezone.utc))
    assert result['retrieved']==2 and result['canonical_records']==2
    assert result['trust_status']=='completed' and result['detection_status']=='completed'
    assert result['financial_status']!='VERIFIED'
