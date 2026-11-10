"""Stage 4 exact transformation, real PostgreSQL history and API regression tests."""
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, localcontext
from pathlib import Path
from uuid import uuid4
import pytest
import simplejson
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine,select,func,text,update
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app import models as m
from app.core.config import get_settings
from app.database.session import get_db
from app.ingestion.service import Ingestion,now
from app.ingestion.worker import dispatch as ingestion_dispatch,claim,process
from app.normalization.amount_normalizer import normalize_amount
from app.normalization.currency_normalizer import normalize_currency
from app.normalization.timestamp_normalizer import normalize_timestamp
from app.normalization.types import ValidationError
from app.normalization.engine import normalize
from app.normalization.registry import Registry,registry
from app.normalization.service import schedule,execute,dispatch,reprocess,review
from app.normalization.dispatcher import run_one
from app.services.persistence import TenantContext,RecordNotFound
from app.main import create_app

FIXTURES=Path(__file__).resolve().parents[2]/'datasets/fixtures/normalization'
def payload():
    return simplejson.loads((FIXTURES/'generic.json').read_text(),use_decimal=True)
def definition(version='v1'):
    return registry.resolve('generic','generic-v1',version).definition()

@pytest.mark.parametrize('value,code,minor',[('123','JPY',123),('1.23','USD',123),('001.2300','usd',123),('1.234','KWD',1234),('0','EUR',0),(12,'USD',1200),(Decimal('1.20'),'USD',120),('92233720368547758.07','USD',2**63-1)])
def test_exact_amounts(value,code,minor):
    result=normalize_amount(value,normalize_currency(code).exponent)
    assert result['amount_minor']==minor and result['original_amount']==str(value)
    assert Decimal(result['amount_decimal'])==Decimal(str(value))

@pytest.mark.parametrize('value,exponent,code',[(1.1,2,'amount_type'),(True,2,'amount_type'),('NaN',2,'amount_format'),('Infinity',2,'amount_format'),('1,234',2,'amount_format'),('1e2',2,'amount_format'),(' 1.2',2,'amount_format'),('-1',2,'amount_sign'),('-0',2,'amount_sign'),('1.001',2,'amount_precision'),('1.1',0,'amount_precision'),('1.2345',3,'amount_precision'),('92233720368547758.08',2,'amount_overflow'),('9'*256,2,'amount_format')])
def test_unsafe_amounts(value,exponent,code):
    with pytest.raises(ValidationError) as error:
        normalize_amount(value,exponent)
    assert error.value.code==code

def test_signed_boundary_and_context_independence():
    with localcontext() as ctx:
        ctx.prec=2
        assert normalize_amount('-92233720368547758.08',2,signed=True)['amount_minor']==-(2**63)
        assert normalize_amount('123.45',2)['amount_minor']==12345
    with pytest.raises(ValidationError):
        normalize_amount('-92233720368547758.09',2,signed=True)

@pytest.mark.parametrize('value',['ZZZ','US','usd ','BTC',None,12])
def test_unknown_currency(value):
    with pytest.raises(ValidationError): normalize_currency(value)

@pytest.mark.parametrize('value,expected',[('2026-11-10T07:00:00Z','2026-11-10T07:00:00+00:00'),('2026-11-10T12:30:00+05:30','2026-11-10T07:00:00+00:00'),('2026-11-10T03:00:00-04:00','2026-11-10T07:00:00+00:00')])
def test_timestamp_original_and_offset(value,expected):
    result=normalize_timestamp(value,'capture_time')
    assert result['original_timestamp']==value and result['occurred_at']==expected
    assert result['timestamp_semantics']=='capture_time'

@pytest.mark.parametrize('value',[None,'2026-02-30T00:00:00Z','2026-11-10T07:00:00','2026-11-10','2026-11-10T07:00:00+00:60','2026-11-10T07:00:00+24:00','2026-11-10T07:00:00.1234567Z'])
def test_unsafe_timestamps(value):
    with pytest.raises(ValidationError): normalize_timestamp(value,'event_time')

@pytest.mark.parametrize('adapter,schema,filename',[('generic','generic-v1','generic.json'),('paypal','paypal-synthetic-v1','paypal-synthetic.json'),('visa','visa-synthetic-v1','visa-synthetic.json'),('internal_ledger','ledger-v1','internal-ledger.json')])
def test_provider_fixtures(adapter,schema,filename):
    data=simplejson.loads((FIXTURES/filename).read_text(),use_decimal=True)
    mapping=registry.resolve(adapter,schema).definition()
    result=normalize(data,mapping)
    assert result.outcome=='accepted',result.findings
    assert normalize(data,mapping)==result
    if adapter in ['paypal','visa']: assert mapping['illustrative'] and 'synthetic' in schema
    if adapter=='internal_ledger': assert result.output['amount_minor']==-1234

def test_csv_matches_json_and_registry_conflicts():
    from app.ingestion.payloads import csv_rows
    row=list(csv_rows((FIXTURES/'generic.csv').read_bytes(),{},10))[0][1]
    assert normalize(row,definition())==normalize(payload(),definition())
    instance=Registry(); adapter=registry.resolve('generic','generic-v1'); instance.register(adapter)
    with pytest.raises(ValueError): instance.register(adapter)
    with pytest.raises(ValidationError): instance.resolve('visa','live-v1')

@pytest.mark.parametrize('event',list(m.financial_event.EventType))
def test_all_event_types(event):
    result=normalize(payload()|{'event_type':event.name,'status':'COMPLETED','parent_transaction_id':'original'},definition())
    assert result.outcome=='accepted' and result.output['event_type']==event.value

def test_fee_tax_alias():
    assert normalize(payload()|{'event_type':'FEE_TAX','status':'COMPLETED'},definition()).output['event_type']=='tax_on_fee'

@pytest.mark.parametrize('changes,code,outcome',[({'amount':None},'missing_field','rejected'),({'amount':'1.001'},'amount_precision','quarantined'),({'currency':'ZZZ'},'unsupported_currency','quarantined'),({'event_type':'MAGIC'},'unsupported_event_type','quarantined'),({'schema_version':'mystery'},'unsupported_schema','quarantined'),({'occurred_at':'2026-11-10T07:00:00'},'timezone_missing','quarantined'),({'status':'AUTHORIZED'},'status_event_conflict','quarantined'),({'transaction_id':123},'invalid_identifier','quarantined'),({'status':{}},'status_type','quarantined')])
def test_validation_decisions(changes,code,outcome):
    result=normalize(payload()|changes,definition())
    assert result.outcome==outcome and result.output is None
    assert code in [f.code for f in result.findings]

def test_warnings_and_missing_identifiers():
    result=normalize(payload()|{'status':'maybe','order_id':None},definition())
    assert result.outcome=='accepted_with_warnings' and result.output['lifecycle_status']=='unknown'
    assert result.output['original_status']=='maybe'
    assert set(f.code for f in result.findings)=={'unknown_status','missing_order_reference'}
    result=normalize({'event_type':'CAPTURE','amount':'1','currency':'USD','occurred_at':'2026-11-10T07:00:00Z'},definition())
    assert result.outcome=='quarantined' and 'missing_source_reference' in [f.code for f in result.findings]
    assert normalize([],definition()).outcome=='rejected'

@pytest.fixture(scope='module')
def engine():
    if os.getenv('RUN_DB_TESTS')!='1': pytest.skip('Requires real PostgreSQL: RUN_DB_TESTS=1')
    root=create_engine(get_settings().database_url); schema='normalization_test_'+uuid4().hex
    with root.begin() as db: db.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine=create_engine(get_settings().database_url,connect_args={'options':f'-csearch_path={schema}'},json_serializer=lambda v:simplejson.dumps(v,use_decimal=True),json_deserializer=lambda v:simplejson.loads(v,use_decimal=True))
    try:
        with engine.begin() as db:
            cfg=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini')); cfg.attributes['connection']=db; command.upgrade(cfg,'head')
        yield engine
    finally:
        engine.dispose()
        with root.begin() as db: db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        root.dispose()

@pytest.fixture
def world(engine):
    tenant,other,provider=uuid4(),uuid4(),uuid4()
    with Session(engine) as db,db.begin():
        db.add_all([m.Tenant(id=tenant,slug=tenant.hex,display_name='Normalization test'),m.Tenant(id=other,slug=other.hex,display_name='Other tenant')]); db.flush()
        db.add(m.Provider(id=provider,tenant_id=tenant,name='generic',provider_type='test',adapter_type='generic'))
    yield TenantContext(tenant,'test-operator'),other,provider
    with Session(engine) as db,db.begin():
        db.execute(update(m.NormalizationJob).where(m.NormalizationJob.tenant_id==tenant,m.NormalizationJob.status=='pending').values(status='failed'))
        db.execute(update(m.IngestionJob).where(m.IngestionJob.tenant_id==tenant).values(status='completed'))
        db.execute(update(m.OutboxEvent).where(m.OutboxEvent.tenant_id==tenant).values(status='consumed'))

def raw_event(engine,ctx,provider,data=None):
    data=payload() if data is None else data
    with Session(engine) as db,db.begin():
        event,_=Ingestion(db,ctx).accept(provider,data,simplejson.dumps(data,use_decimal=True),'webhook',uuid4())
        return event.raw_event_id

def enqueue(engine,ctx,raw,**kwargs):
    with Session(engine) as db,db.begin(): return schedule(db,ctx,raw,kwargs.pop('request_key',uuid4()),**kwargs).id

def attempt_for(engine,job):
    with Session(engine) as db:
        result=db.scalar(select(m.NormalizationAttempt).where(m.NormalizationAttempt.job_id==job)); db.expunge(result); return result

def test_atomic_canonical_storage_and_reproducibility(engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider)
    first=enqueue(engine,ctx,raw); assert run_one(engine); one=attempt_for(engine,first)
    second=enqueue(engine,ctx,raw); assert run_one(engine); two=attempt_for(engine,second)
    assert one.outcome=='accepted' and one.attempt_number==1
    assert two.attempt_number==2 and two.previous_attempt_id==one.id and two.output_changed is False
    assert one.output_hash==two.output_hash and one.output==two.output and one.canonical_event_id==two.canonical_event_id
    with Session(engine) as db:
        financial=db.get(m.FinancialEvent,one.canonical_event_id); source=db.get(m.RawEvent,raw)
        assert source.payload==payload() and financial.original_amount=='001.2300'
        assert financial.amount_decimal==Decimal('1.2300') and financial.amount_minor==123
        assert financial.ingested_at==source.received_at and financial.occurred_at.hour==7
        assert financial.lifecycle_status=='captured' and financial.canonical_payment_id is None
        assert db.scalar(select(func.count()).select_from(m.FinancialEvent).where(m.FinancialEvent.raw_event_id==raw))==1
        assert db.scalar(select(func.count()).select_from(m.AuditEvent).where(m.AuditEvent.target_id==two.id))==1

def test_new_mapping_revision_preserves_canonical_history(engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider)
    first=enqueue(engine,ctx,raw); run_one(engine); second=enqueue(engine,ctx,raw,mapping_version='v2'); run_one(engine)
    a,b=attempt_for(engine,first),attempt_for(engine,second)
    assert a.canonical_event_id!=b.canonical_event_id and b.output_changed and b.provenance['mapping_version']=='v2'
    with Session(engine) as db: assert db.get(m.FinancialEvent,a.canonical_event_id).original_amount=='001.2300'

def test_quarantine_review_and_corrected_mapping_reprocess(engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider,payload()|{'event_type':'SALE'})
    first=enqueue(engine,ctx,raw); run_one(engine); old=attempt_for(engine,first)
    assert old.outcome=='quarantined' and old.canonical_event_id is None
    with Session(engine) as db,db.begin():
        record=db.scalar(select(m.QuarantinedRecord).where(m.QuarantinedRecord.attempt_id==old.id)); identifier=record.id
        review(db,ctx,identifier,'needs_mapping','Verified synthetic SALE contract'); key=uuid4()
        second=reprocess(db,ctx,identifier,key,'v2','Deploy explicit SALE mapping'); second_id=second.id
        assert reprocess(db,ctx,identifier,key,'v2','Deploy explicit SALE mapping').id==second.id
    run_one(engine); new=attempt_for(engine,second_id)
    assert new.outcome=='accepted' and new.previous_attempt_id==old.id
    with Session(engine) as db:
        assert db.get(m.QuarantinedRecord,identifier).status=='resolved' and db.get(m.NormalizationAttempt,old.id).outcome=='quarantined'
        assert db.scalar(select(m.ValidationFinding.code).where(m.ValidationFinding.attempt_id==old.id,m.ValidationFinding.severity=='error'))=='unsupported_event_type'
        assert db.scalar(select(func.count()).select_from(m.QuarantineReview).where(m.QuarantineReview.quarantine_id==identifier))==3
        assert db.get(m.RawEvent,raw).payload['event_type']=='SALE'

def test_original_and_history_database_guards(engine,world):
    ctx,other,provider=world; raw=raw_event(engine,ctx,provider,payload()|{'amount':'1.001'})
    job=enqueue(engine,ctx,raw); run_one(engine); result=attempt_for(engine,job)
    with Session(engine) as db:
        record=db.scalar(select(m.QuarantinedRecord).where(m.QuarantinedRecord.attempt_id==result.id)); mapping=db.get(m.NormalizationJob,job).mapping_id
        for model,identifier,values in [(m.RawEvent,raw,{'payload':{}}),(m.NormalizationAttempt,result.id,{'outcome':'accepted'}),(m.ProviderMappingVersion,mapping,{'definition':{}}),(m.NormalizationJob,job,{'policy_version':'bypass'}),(m.QuarantinedRecord,record.id,{'status':'resolved'})]:
            with pytest.raises(IntegrityError):
                with db.begin_nested(): db.execute(update(model).where(model.id==identifier).values(**values))
        with pytest.raises(RecordNotFound): schedule(db,TenantContext(other,'other'),raw,uuid4())

def test_concurrent_requests_and_workers_are_idempotent(engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider); key=uuid4()
    with ThreadPoolExecutor(max_workers=6) as pool: ids=list(pool.map(lambda _:enqueue(engine,ctx,raw,request_key=key),range(6)))
    assert len(set(ids))==1
    with ThreadPoolExecutor(max_workers=4) as pool: list(pool.map(lambda _:run_one(engine),range(4)))
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(m.NormalizationAttempt).where(m.NormalizationAttempt.raw_event_id==raw))==1
        assert db.scalar(select(func.count()).select_from(m.FinancialEvent).where(m.FinancialEvent.raw_event_id==raw))==1

def test_ingestion_handoff_and_source_job_independence(engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider)
    with Session(engine) as db,db.begin(): assert dispatch(db)==0
    ingestion_dispatch(engine); process(engine,claim(engine))
    with Session(engine) as db,db.begin(): assert dispatch(db)==1; assert dispatch(db)==0
    assert run_one(engine)
    with Session(engine) as db: assert db.scalar(select(m.NormalizationAttempt.outcome).where(m.NormalizationAttempt.raw_event_id==raw))=='accepted'

def test_crash_rolls_back_canonical_effects_then_retries(engine,world):
    from sqlalchemy import event
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider); job=enqueue(engine,ctx,raw)
    def fail_after_transform(session):
        if session.scalar(select(m.NormalizationAttempt.id).where(m.NormalizationAttempt.job_id==job)): raise ConnectionError('sensitive injected dependency text')
    event.listen(Session,'before_commit',fail_after_transform)
    try: assert run_one(engine)
    finally: event.remove(Session,'before_commit',fail_after_transform)
    with Session(engine) as db,db.begin():
        assert db.scalar(select(func.count()).select_from(m.FinancialEvent).where(m.FinancialEvent.raw_event_id==raw))==0
        row=db.get(m.NormalizationJob,job); assert row.status=='pending' and row.retry_count==1 and row.last_error=='transient_dependency'; row.next_retry_at=now()
    run_one(engine); assert attempt_for(engine,job).outcome=='accepted'

def test_explicit_existing_payment_reference_link(engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider)
    with Session(engine) as db,db.begin():
        payment=m.CanonicalPayment(id=uuid4(),tenant_id=ctx.tenant_id); db.add(payment); db.flush()
        ref=m.PaymentReference(id=uuid4(),tenant_id=ctx.tenant_id,provider_id=provider,canonical_payment_id=payment.id,provider_reference='synthetic-txn-1',reference_type='transaction',merchant_order_id='synthetic-order-1'); db.add(ref); db.flush(); ref_id,payment_id=ref.id,payment.id
    job=enqueue(engine,ctx,raw,payment_reference_id=ref_id); run_one(engine)
    with Session(engine) as db:
        financial=db.get(m.FinancialEvent,attempt_for(engine,job).canonical_event_id)
        assert financial.canonical_payment_id==payment_id
        assert db.scalar(select(m.EventPaymentReference.payment_reference_id).where(m.EventPaymentReference.financial_event_id==financial.id))==ref_id

@pytest.fixture
def client(engine,world,monkeypatch):
    ctx,_,_=world; settings=get_settings(); monkeypatch.setattr(settings,'dev_api_enabled',True); monkeypatch.setattr(settings,'dev_api_token',SecretStr('n'*32)); monkeypatch.setattr(settings,'dev_tenant_id',ctx.tenant_id)
    app=create_app()
    def session():
        with Session(engine) as db: yield db
    app.dependency_overrides[get_db]=session
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+'n'*32; yield client

def test_api_operations_pagination_quality_and_authorization(client,engine,world):
    ctx,other,provider=world; raw=raw_event(engine,ctx,provider); data={'request_key':str(uuid4())}
    first=client.post(f'/api/v1/normalization/events/{raw}',json=data); assert first.status_code==202,first.text
    assert client.post(f'/api/v1/normalization/events/{raw}',json=data).json()['id']==first.json()['id']
    assert client.get('/api/v1/normalization/jobs?limit=101').status_code==422
    run_one(engine); result=client.get(f'/api/v1/normalization/history/{raw}').json()['items'][0]; event=result['canonical_event_id']
    assert client.get(f'/api/v1/normalization/events/{event}').json()['attempt']['outcome']=='accepted'
    findings=client.get(f'/api/v1/normalization/validation-results/{event}').json()['items']; assert findings[0]['validation_status']=='accepted' and findings[0]['raw_event_id']==str(raw)
    for path in ['normalization/providers',f'normalization/providers/{provider}/mappings',f'normalization/providers/{provider}/schemas','normalization/validation-rules','data-quality/summary','data-quality/providers','data-quality/errors',f'normalization/jobs/{first.json()["id"]}']:
        response=client.get('/api/v1/'+path); assert response.status_code==200,(path,response.text)
    assert client.get('/api/v1/data-quality/summary').json()['accepted']==1
    assert client.get('/api/v1/data-quality/summary',headers={'Authorization':'Bearer bad'}).status_code==401
    assert client.post(f'/api/v1/normalization/events/{raw}',json=data,headers={'X-Tenant-ID':str(other)}).status_code==400
    assert client.get(f'/api/v1/normalization/history/{uuid4()}').status_code==404
    batch=client.post('/api/v1/normalization/batches',json={'request_key':str(uuid4()),'raw_event_ids':[str(raw)]}); assert batch.status_code==202 and len(batch.json()['jobs'])==1

def test_quarantine_api_no_manual_validation_bypass(client,engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider,payload()|{'event_type':'SALE'}); enqueue(engine,ctx,raw); run_one(engine)
    records=client.get('/api/v1/quarantine?category=semantic').json(); assert records['total']==1; record=records['items'][0]['id']
    assert client.get(f'/api/v1/quarantine/{record}').json()['validation']['attempt']['outcome']=='quarantined'
    assert client.post(f'/api/v1/quarantine/{record}/review',json={'action':'mark_valid','reason':'Bypass'}).status_code==422
    assert client.post(f'/api/v1/quarantine/{record}/review',json={'action':'needs_mapping','reason':'Synthetic SALE contract'}).status_code==200
    request={'request_key':str(uuid4()),'mapping_version':'v2','reason':'Corrected version deployed'}
    response=client.post(f'/api/v1/quarantine/{record}/reprocess',json=request); assert response.status_code==202,response.text
    assert client.post(f'/api/v1/quarantine/{record}/reprocess',json=request).json()['id']==response.json()['id']
    run_one(engine)
    assert client.get(f'/api/v1/quarantine/{record}').json()['record']['status']=='resolved'
    assert client.get(f'/api/v1/quarantine/{record}/reviews').json()['total']==3

def test_currency_fixture_is_the_pinned_source_snapshot():
    from app.normalization.currency_normalizer import EXPONENTS
    snapshot=simplejson.loads((FIXTURES/'currency-metadata.json').read_text())
    assert snapshot['exponents']==EXPONENTS and snapshot['source_publication']['Pblshd']=='2026-09-17'

@pytest.mark.parametrize('adapter,filename',[('generic','generic.json'),('paypal','paypal-synthetic.json'),('visa','visa-synthetic.json'),('internal_ledger','internal-ledger.json')])
def test_provider_contracts_persist_canonical_events(engine,world,adapter,filename):
    ctx,_,provider=world
    with Session(engine) as db,db.begin():
        provider=uuid4()
        db.add(m.Provider(id=provider,tenant_id=ctx.tenant_id,name='fixture-'+adapter,provider_type='test',adapter_type=adapter))
    data=simplejson.loads((FIXTURES/filename).read_text(),use_decimal=True)
    raw=raw_event(engine,ctx,provider,data); job=enqueue(engine,ctx,raw); run_one(engine)
    result=attempt_for(engine,job)
    assert result.outcome=='accepted' and result.provenance['adapter']==adapter
    with Session(engine) as db:
        assert db.get(m.FinancialEvent,result.canonical_event_id).raw_event_id==raw


def test_dispatcher_respects_small_capacity_without_rolling_back_admission(engine,world,monkeypatch):
    ctx,_,provider=world
    monkeypatch.setattr(get_settings(),'normalization_max_pending',1)
    for _ in range(3): raw_event(engine,ctx,provider)
    for _ in range(3): ingestion_dispatch(engine); process(engine,claim(engine))
    for _ in range(3):
        with Session(engine) as db,db.begin(): assert dispatch(db)==1
        assert run_one(engine)
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==ctx.tenant_id))==3


def test_mapping_cannot_change_without_new_version(engine,world):
    from dataclasses import replace
    from app.services.persistence import InvalidOperation
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider); enqueue(engine,ctx,raw)
    changed=Registry(); adapter=registry.resolve('generic','generic-v1')
    changed.register(replace(adapter,fields=tuple((key,'other_amount' if key=='amount' else path) for key,path in adapter.fields)))
    second_raw=raw_event(engine,ctx,provider)
    with Session(engine) as db,pytest.raises(InvalidOperation):
        schedule(db,ctx,second_raw,uuid4(),mappings=changed)
    # Previously pinned work still executes from its immutable manifest.
    assert run_one(engine)


def test_retry_exhaustion_and_safe_new_request(engine,world,monkeypatch):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider); job=enqueue(engine,ctx,raw)
    monkeypatch.setattr(get_settings(),'normalization_max_attempts',1)
    def dependency_failure(job): raise ConnectionError('private dependency text')
    run_one(engine,hook=dependency_failure)
    with Session(engine) as db:
        row=db.get(m.NormalizationJob,job)
        assert row.status=='failed' and row.last_error=='transient_dependency'
        assert db.scalar(select(func.count()).select_from(m.NormalizationAttempt).where(m.NormalizationAttempt.job_id==job))==0
    fresh=enqueue(engine,ctx,raw); run_one(engine)
    assert attempt_for(engine,fresh).outcome=='accepted'


def test_api_hides_other_tenant_sources_and_results(client,engine,world):
    _,other,_=world; provider=uuid4(); other_ctx=TenantContext(other,'other-operator')
    with Session(engine) as db,db.begin():
        db.add(m.Provider(id=provider,tenant_id=other,name='other-generic',provider_type='test',adapter_type='generic'))
    raw=raw_event(engine,other_ctx,provider); job=enqueue(engine,other_ctx,raw); run_one(engine)
    result=attempt_for(engine,job)
    for path in [f'normalization/jobs/{job}',f'normalization/history/{raw}',f'normalization/events/{result.canonical_event_id}',f'normalization/providers/{provider}/mappings']:
        assert client.get('/api/v1/'+path).status_code==404
    assert client.post(f'/api/v1/normalization/events/{raw}',json={'request_key':str(uuid4())}).status_code==404
    assert client.get('/api/v1/data-quality/summary').json()['total_attempts']==0

def test_failed_reprocess_retains_both_failures_and_closes_pending_review(engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider,payload()|{'amount':'1.001'})
    first=enqueue(engine,ctx,raw); run_one(engine); old=attempt_for(engine,first)
    with Session(engine) as db,db.begin():
        record=db.scalar(select(m.QuarantinedRecord).where(m.QuarantinedRecord.attempt_id==old.id)); record_id=record.id
        second=reprocess(db,ctx,record.id,uuid4(),'v1','Verify unchanged invalid amount'); second_id=second.id
    run_one(engine)
    assert attempt_for(engine,second_id).outcome=='quarantined'
    with Session(engine) as db:
        assert db.get(m.QuarantinedRecord,record_id).status=='reviewed'
        assert db.scalar(select(func.count()).select_from(m.QuarantinedRecord).where(m.QuarantinedRecord.raw_event_id==raw))==2
        assert db.scalar(select(m.QuarantineReview.action).where(m.QuarantineReview.quarantine_id==record_id,m.QuarantineReview.action=='validation_failed'))=='validation_failed'


def test_interrupted_transaction_leaves_job_pending_for_another_worker(engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider); job=enqueue(engine,ctx,raw)
    def shutdown(job): raise SystemExit('Simulated process shutdown')
    with pytest.raises(SystemExit): run_one(engine,hook=shutdown)
    with Session(engine) as db: assert db.get(m.NormalizationJob,job).status=='pending'
    assert run_one(engine) and attempt_for(engine,job).outcome=='accepted'


def test_distinct_concurrent_attempts_reuse_one_canonical_revision(engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider)
    for _ in range(4): enqueue(engine,ctx,raw)
    with ThreadPoolExecutor(max_workers=4) as pool: list(pool.map(lambda _:run_one(engine),range(4)))
    with Session(engine) as db:
        rows=db.scalars(select(m.NormalizationAttempt).where(m.NormalizationAttempt.raw_event_id==raw).order_by(m.NormalizationAttempt.attempt_number)).all()
        assert [r.attempt_number for r in rows]==[1,2,3,4]
        assert len({r.canonical_event_id for r in rows})==1 and len({r.output_hash for r in rows})==1


def test_batch_validation_failure_is_atomic(client,engine,world):
    ctx,_,provider=world; raw=raw_event(engine,ctx,provider)
    response=client.post('/api/v1/normalization/batches',json={'request_key':str(uuid4()),'raw_event_ids':[str(raw),str(uuid4())]})
    assert response.status_code==404
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(m.NormalizationJob).where(m.NormalizationJob.tenant_id==ctx.tenant_id))==0
