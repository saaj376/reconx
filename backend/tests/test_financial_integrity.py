"""Synthetic financial golden cases and exact arithmetic; integration tests reuse PostgreSQL safeguards."""
import copy,json,os
from decimal import Decimal,localcontext
from pathlib import Path
from uuid import uuid4
import pytest
from app.financial_integrity.engine import evaluate,overall,Check,catalogue
from app.financial_integrity.fees import calculate_fee
from app.financial_integrity.money import exact,minor,currency,rounded,MoneyError
from app.financial_integrity.contracts import FeeDefinition,VerificationPolicy

GOLDEN=Path(__file__).resolve().parents[2]/'datasets/synthetic/financial-integrity/golden.json'
CASES=json.loads(GOLDEN.read_text())['cases']

@pytest.mark.parametrize('case',CASES,ids=lambda case:case['name'])
def test_financial_golden(case):
    original=copy.deepcopy(case['snapshot']); result=evaluate(case['snapshot'])
    assert result['status']==case['expected_status'],[(c['rule_id'],c['status'],c['code'],c['explanation']) for c in result['checks'] if c['status'] not in ['VERIFIED','VERIFIED_WITH_WARNINGS']]
    codes={c['code'] for c in result['checks'] if c['status'] in ['FAILED','NOT_VERIFIABLE']}
    assert set(case['expected_discrepancies'])<=codes
    assert evaluate(case['snapshot'])==result and case['snapshot']==original
    for check in result['checks']:
        assert all(key in check for key in case['expected_evidence']['required_fields'])
        if check['status'] in ['FAILED','NOT_VERIFIABLE']: assert check['evidence'] and check['explanation']

@pytest.mark.parametrize('value',[1.1,True,'NaN','Infinity','-Infinity',{},None])
def test_invalid_monetary_values(value):
    with pytest.raises(MoneyError): exact(value)

@pytest.mark.parametrize('code,exponent',[('JPY',0),('USD',2),('KWD',3)])
def test_currency_exponents(code,exponent): assert currency(code,exponent)['exponent']==exponent

@pytest.mark.parametrize('code,exponent',[('USD',0),('JPY',2),('KWD',2),('ZZZ',2),('USD',True)])
def test_unsupported_currency_precision(code,exponent):
    with pytest.raises(MoneyError): currency(code,exponent)

@pytest.mark.parametrize('method,expected',[('ROUND_HALF_EVEN',2),('ROUND_HALF_UP',3),('ROUND_DOWN',2),('ROUND_UP',3)])
def test_explicit_rounding(method,expected):
    result,evidence=rounded(Decimal('2.5'),method)
    assert result==expected and evidence['unrounded_minor']=='2.5' and evidence['rounding_method']==method
    with pytest.raises(MoneyError): rounded('2.5','EXACT')

@pytest.mark.parametrize('model,updates,expected',[
    ('fixed',{'fixed_minor':30},30),('percentage',{'fixed_minor':None,'rate':'0.025'},25),
    ('fixed_percentage',{'fixed_minor':30,'rate':'0.025'},55),
    ('minimum',{'fixed_minor':None,'rate':'0.001','minimum_minor':10},10),
    ('maximum',{'fixed_minor':None,'rate':'0.2','maximum_minor':100},100),
    ('tiered',{'fixed_minor':None,'tier_mode':'progressive','tiers':[{'up_to_minor':500,'rate':'0.02'},{'up_to_minor':None,'rate':'0.01'}]},15),
    ('tiered',{'fixed_minor':None,'tier_mode':'volume','tiers':[{'up_to_minor':500,'rate':'0.02'},{'up_to_minor':None,'rate':'0.01'}]},10)])
def test_fee_models_and_global_context(model,updates,expected):
    definition=copy.deepcopy(CASES[0]['snapshot']['fee_policies'][0]); definition.update(model=model,**updates)
    with localcontext() as context:
        context.prec=2
        amount,evidence=calculate_fee(1000,definition)
        assert amount==expected and evidence['rounding_method']=='EXACT'


def test_missing_data_cannot_pass_and_ledger_has_no_tolerance_bypass():
    snapshot=copy.deepcopy(CASES[0]['snapshot']); snapshot['settlements'][0]['components']['chargeback']=None
    assert evaluate(snapshot)['status'] not in ['VERIFIED','VERIFIED_WITH_WARNINGS']
    snapshot=copy.deepcopy(CASES[0]['snapshot']); snapshot['policy']['tolerance_minor']=100
    snapshot['journals'][0]['lines'][1]['credit_minor']=999
    assert evaluate(snapshot)['status']=='FAILED'


def test_out_of_order_arrival_and_ambiguous_parent_are_safe():
    case=next(c for c in CASES if c['name']=='partial_refund'); snapshot=copy.deepcopy(case['snapshot'])
    snapshot['events']=list(reversed(snapshot['events']))
    assert evaluate(snapshot)['status']=='VERIFIED'
    refund=next(e for e in snapshot['events'] if e['event_type']=='refund'); refund['references']['parent_transaction_reference']='missing-capture'
    result=evaluate(snapshot); assert result['status'] not in ['VERIFIED','VERIFIED_WITH_WARNINGS']
    assert any(c['status']=='NOT_VERIFIABLE' and c['rule_id']=='lifecycle.parent' for c in result['checks'])


def test_exact_fee_properties():
    definition=copy.deepcopy(CASES[0]['snapshot']['fee_policies'][0]); definition.update(model='fixed_percentage',fixed_minor=7,rate='0.05',rounding='ROUND_HALF_UP')
    for base in range(0,1000,5):
        fee,evidence=calculate_fee(base,definition)
        expected=int((Decimal(base)*Decimal('0.05')+7).quantize(Decimal(1),rounding='ROUND_HALF_UP'))
        assert fee==expected and Decimal(evidence['rounded_minor'])==expected


def test_rule_catalogue_covers_required_categories():
    required=['AMOUNT_INTEGRITY','FEE_INTEGRITY','TAX_INTEGRITY','REFUND_INTEGRITY','REVERSAL_INTEGRITY','RESERVE_INTEGRITY','SETTLEMENT_INTEGRITY','PAYOUT_INTEGRITY','LEDGER_INTEGRITY','ALLOCATION_INTEGRITY','CURRENCY_INTEGRITY','LIFECYCLE_INTEGRITY']
    assert set(required)<={r['category'] for r in catalogue()}

# Reuse the repository's existing isolated PostgreSQL/schema and tenant fixtures.
from test_reconciliation import engine,world
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import select,func,update
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from pydantic import SecretStr
from fastapi.testclient import TestClient
from app import models as m
from app.main import create_app
from app.core.config import get_settings
from app.database.session import get_db
from app.ingestion.service import Ingestion,now
from app.normalization.service import schedule,execute as normalize
from app.reconciliation.contracts import RunRequest,Policy
from app.reconciliation.service import create_run,enqueue,lock_tenant
from app.reconciliation.worker import run_one as match_one
from app.financial_integrity.contracts import VerifyRequest
from app.financial_integrity.service import create_verification,add_fee_policy
from app.financial_integrity.worker import run_one
from app.services.persistence import TenantContext,RecordNotFound,InvalidOperation
from app.ingestion.payloads import fingerprint
import simplejson

@pytest.fixture
def financial_world(engine,world):
    yield world
    with Session(engine) as db,db.begin():
        db.execute(update(m.FinancialVerificationRun).where(m.FinancialVerificationRun.tenant_id==world[0].tenant_id,m.FinancialVerificationRun.status=='queued').values(status='failed',verification_status='NOT_VERIFIABLE'))


def build_financial_sources(engine,world,net_delta=0,observed_fee=30,posting_status='completed'):
    ctx,_,A,B=world; when=datetime(2026,11,10,7,tzinfo=timezone.utc); events={}; raw_ids={}
    with Session(engine) as db,db.begin():
        for name,kind,amount,provider,parent in [('capture','capture',1000,A,None),('mirror','capture',1000,B,None),('fee','processing_fee',observed_fee,A,'capture'),('tax','tax_on_fee',3,A,'fee')]:
            data={'event_type':kind,'amount':str(Decimal(amount).scaleb(-2)),'currency':'USD','occurred_at':when.isoformat(),'status':'CAPTURED' if kind=='capture' else 'COMPLETED',
                'event_id':'synthetic-'+name+'-'+uuid4().hex,'transaction_id':'capture' if name=='mirror' else name,'order_id':'synthetic-order'}
            if parent: data['parent_transaction_id']=parent
            raw,_=Ingestion(db,ctx).accept(provider,data,simplejson.dumps(data),'webhook',uuid4())
            norm=normalize(db,schedule(db,ctx,raw.raw_event_id,uuid4()))
            assert norm.canonical_event_id,norm.outcome
            events[name]=norm.canonical_event_id; raw_ids[name]=raw.raw_event_id
        def source_document(name):
            body={'label':'SYNTHETIC financial statement','statement':name}
            row,_=Ingestion(db,ctx).accept(A,body,simplejson.dumps(body),'webhook',uuid4()); return row.raw_event_id
        components={key:0 for key in CASES[0]['snapshot']['settlements'][0]['components']}; components.update(gross=1000,fee=observed_fee,tax=3,net=1000-observed_fee-3+net_delta)
        statement=m.SettlementBatch(id=uuid4(),tenant_id=ctx.tenant_id,provider_id=A,raw_event_id=source_document('settlement'),external_batch_reference='SYNTHETIC-'+uuid4().hex,
            settlement_period_start=when.replace(hour=0),settlement_period_end=when.replace(hour=23,minute=59),currency='USD',currency_exponent=2,status='completed',
            **{key+'_amount_minor':value for key,value in components.items()})
        db.add(statement); db.flush()
        for name,component,amount in [('capture','gross',1000),('fee','fee',observed_fee),('tax','tax',3)]:
            db.add(m.SettlementEventAllocation(tenant_id=ctx.tenant_id,settlement_batch_id=statement.id,financial_event_id=events[name],component=component,allocated_amount_minor=amount,currency='USD',currency_exponent=2))
        payout=m.Payout(id=uuid4(),tenant_id=ctx.tenant_id,provider_id=A,raw_event_id=source_document('payout'),external_payout_reference='SYNTHETIC-'+uuid4().hex,
            destination_reference='SYNTHETIC destination',amount_minor=components['net'],currency='USD',currency_exponent=2,status='completed',initiated_at=when.replace(hour=8),completed_at=when.replace(hour=9),
            adjustment_amount_minor=0,adjustment_reason='Explicit synthetic zero adjustment')
        db.add(payout); db.flush()
        db.add(m.PayoutAllocation(tenant_id=ctx.tenant_id,payout_id=payout.id,settlement_batch_id=statement.id,allocated_amount_minor=components['net'],currency='USD',currency_exponent=2))
        journal=m.LedgerJournal(id=uuid4(),tenant_id=ctx.tenant_id,transaction_reference='SYNTHETIC-'+uuid4().hex,currency='USD',currency_exponent=2,posting_status=posting_status)
        db.add(journal); db.flush()
        for account,debit,credit in [('cash',1000,0),('clearing',0,1000)]:
            db.add(m.LedgerEntry(tenant_id=ctx.tenant_id,journal_id=journal.id,raw_event_id=raw_ids['capture'],financial_event_id=events['capture'],account_reference=account,
                transaction_reference=journal.transaction_reference,debit_minor=debit,credit_minor=credit,currency='USD',currency_exponent=2,description='SYNTHETIC source-backed posting',occurred_at=when))
        fee_ids=[]
        for definition in CASES[0]['snapshot']['fee_policies']:
            definition=definition|{'provider_id':str(A)}
            fee_ids.append(add_fee_policy(db,ctx,FeeDefinition.model_validate(definition)).id)
        statement_id,payout_id,journal_id=statement.id,payout.id,journal.id
        request=RunRequest(request_key=uuid4(),source_event_ids=[events['capture']],target_event_ids=[events['mirror']],source_dataset='synthetic-payments',target_dataset='synthetic-ledger',
            policy=Policy(bridges=[{'source_provider_id':A,'target_provider_id':B,'source_field':'provider_transaction_id','target_field':'provider_transaction_id','namespace':'synthetic-explicit-capture','guaranteed':True}]))
        recon=create_run(db,ctx,request); enqueue(db,ctx,recon.reconciliation_run_id); recon_id=recon.reconciliation_run_id
    assert match_one(engine)
    policy=VerificationPolicy(fee_provider_ids=[A],fee_scope_reason='Synthetic provider charged; mirrored ledger is not another fee source',valid_account_references=['cash','clearing'],account_registry_source='Synthetic account registry')
    return VerifyRequest(request_key=uuid4(),reconciliation_run_id=recon_id,settlement_ids=[statement_id],payout_ids=[payout_id],journal_ids=[journal_id],fee_policy_ids=fee_ids,policy=policy),events


def submit_verification(engine,ctx,request,scope='reconciliation'):
    with Session(engine) as db,db.begin(): return create_verification(db,ctx,request,scope).id


def test_persisted_full_verification_and_source_immutability(engine,financial_world):
    ctx,_,_,_=financial_world; request,events=build_financial_sources(engine,financial_world)
    job_id=submit_verification(engine,ctx,request); assert run_one(engine)
    with Session(engine) as db:
        job=db.get(m.FinancialVerificationRun,job_id)
        assert job.status=='completed' and job.verification_status=='VERIFIED',job.last_error
        rows=db.scalars(select(m.FinancialVerificationResult).where(m.FinancialVerificationResult.verification_run_id==job_id)).all()
        assert len(rows)>20 and all(row.status=='VERIFIED' for row in rows)
        assert job.statistics['checks_failed']==0 and job.statistics['discrepancies_generated']==0
        assert fingerprint(evaluate(job.snapshot,job.snapshot['policy'],job.scope))==job.result_hash
        assert db.get(m.FinancialEvent,events['capture']).amount_minor==1000
        group=db.scalar(select(m.MatchGroup).where(m.MatchGroup.reconciliation_run_id==request.reconciliation_run_id))
        assert group.match_status=='verified' and group.financial_verification_status=='VERIFIED'
        for model,identifier,values in [(m.FinancialVerificationRun,job_id,{'snapshot':{}}),(m.FinancialVerificationResult,rows[0].id,{'status':'FAILED'}),
            (m.FeePolicy,request.fee_policy_ids[0],{'definition':{}})]:
            with pytest.raises(IntegrityError):
                with db.begin_nested(): db.execute(update(model).where(model.id==identifier).values(**values))
    assert submit_verification(engine,ctx,request)==job_id
    assert not run_one(engine)


def test_financial_failure_does_not_mislabel_a_match(engine,financial_world):
    ctx,_,_,_=financial_world; request,_=build_financial_sources(engine,financial_world,net_delta=1)
    job_id=submit_verification(engine,ctx,request); run_one(engine)
    with Session(engine) as db:
        job=db.get(m.FinancialVerificationRun,job_id)
        assert job.verification_status=='FAILED',job.last_error
        group=db.scalar(select(m.MatchGroup).where(m.MatchGroup.reconciliation_run_id==request.reconciliation_run_id))
        assert group.match_status=='verified' and group.financial_verification_status=='FAILED'
        issues=db.scalars(select(m.FinancialDiscrepancyEvidence).where(m.FinancialDiscrepancyEvidence.verification_run_id==job_id)).all()
        assert issues and any(db.get(m.Discrepancy,i.discrepancy_id).discrepancy_type=='NET_SETTLEMENT_MISMATCH' for i in issues)


def test_history_deduplicated_discrepancies_and_scoped_reports(engine,financial_world):
    ctx,_,_,_=financial_world; request,_=build_financial_sources(engine,financial_world,observed_fee=31)
    first=submit_verification(engine,ctx,request); run_one(engine)
    second=submit_verification(engine,ctx,request.model_copy(update={'request_key':uuid4(),'snapshot_revision':uuid4()})); run_one(engine)
    with Session(engine) as db:
        assert first!=second and db.get(m.FinancialVerificationRun,first).verification_status=='FAILED'
        links=db.scalars(select(m.FinancialDiscrepancyEvidence).where(m.FinancialDiscrepancyEvidence.verification_run_id.in_([first,second]))).all()
        assert len(links)==2 and len({l.discrepancy_id for l in links})==1
    # A successful ledger-only report cannot promote the failed full financial scope.
    third=submit_verification(engine,ctx,request.model_copy(update={'request_key':uuid4()}),'ledger'); run_one(engine)
    with Session(engine) as db:
        assert db.get(m.FinancialVerificationRun,third).verification_status=='VERIFIED'
        group=db.scalar(select(m.MatchGroup).where(m.MatchGroup.reconciliation_run_id==request.reconciliation_run_id))
        assert group.financial_verification_status=='FAILED'


def test_missing_posting_status_and_cross_tenant_verification(engine,financial_world):
    ctx,other,_,_=financial_world; request,_=build_financial_sources(engine,financial_world,posting_status='recorded')
    with Session(engine) as db,pytest.raises(RecordNotFound): create_verification(db,TenantContext(other,'other-operator'),request)
    identifier=submit_verification(engine,ctx,request); run_one(engine)
    with Session(engine) as db:
        assert db.get(m.FinancialVerificationRun,identifier).verification_status=='PARTIALLY_VERIFIED'


def test_atomic_retry_shutdown_concurrency_and_busy_tenant(engine,financial_world):
    ctx,_,_,_=financial_world; request,_=build_financial_sources(engine,financial_world)
    with ThreadPoolExecutor(max_workers=4) as pool: jobs=list(pool.map(lambda _:submit_verification(engine,ctx,request),range(4)))
    assert len(set(jobs))==1
    def crash(job): raise ConnectionError('private infrastructure detail')
    assert run_one(engine,hook=crash)
    with Session(engine) as db,db.begin():
        job=db.get(m.FinancialVerificationRun,jobs[0]); assert job.status=='queued' and job.retry_count==1
        assert db.scalar(select(func.count()).select_from(m.FinancialVerificationResult).where(m.FinancialVerificationResult.verification_run_id==job.id))==0
        job.next_retry_at=now()
    def shutdown(job): raise SystemExit('simulated process exit')
    with pytest.raises(SystemExit): run_one(engine,hook=shutdown)
    with Session(engine) as db,db.begin():
        lock_tenant(db,ctx.tenant_id)
        with ThreadPoolExecutor(max_workers=1) as pool: assert pool.submit(run_one,engine).result(timeout=3) is False
    with ThreadPoolExecutor(max_workers=3) as pool: list(pool.map(lambda _:run_one(engine),range(3)))
    with Session(engine) as db:
        job=db.get(m.FinancialVerificationRun,jobs[0]); assert job.verification_status=='VERIFIED'
        assert db.scalar(select(func.count()).select_from(m.FinancialVerificationResult).where(m.FinancialVerificationResult.verification_run_id==job.id))==job.statistics['rules_evaluated']

@pytest.fixture
def financial_client(engine,financial_world,monkeypatch):
    ctx,_,_,_=financial_world; settings=get_settings()
    monkeypatch.setattr(settings,'dev_api_enabled',True); monkeypatch.setattr(settings,'dev_api_token',SecretStr('f'*32)); monkeypatch.setattr(settings,'dev_tenant_id',ctx.tenant_id)
    app=create_app()
    def session():
        with Session(engine) as db: yield db
    app.dependency_overrides[get_db]=session
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+'f'*32; yield client


def test_financial_endpoints_auth_scope_and_filters(engine,financial_world,financial_client):
    ctx,other,A,_=financial_world; request,_=build_financial_sources(engine,financial_world,net_delta=1)
    client=financial_client; body=request.model_dump(mode='json')
    response=client.post('/api/v1/financial-integrity/verify',json=body)
    assert response.status_code==202,response.text
    identifier=response.json()['id']; assert run_one(engine)
    for path in ['financial-integrity/runs',f'financial-integrity/runs/{identifier}',f'financial-integrity/runs/{identifier}/results',f'financial-integrity/runs/{identifier}/summary',
        f'settlements/{request.settlement_ids[0]}/verification',f'payouts/{request.payout_ids[0]}/verification','financial-integrity/fee-policies','financial-integrity/rules',
        'financial-integrity/rules/settlement.equation','financial-integrity/discrepancies']:
        result=client.get('/api/v1/'+path); assert result.status_code==200,(path,result.text)
    issues=client.get('/api/v1/financial-integrity/discrepancies').json()['items']; assert issues
    assert client.get('/api/v1/financial-integrity/discrepancies/'+issues[0]['id']).status_code==200
    assert client.get('/api/v1/financial-integrity/runs?limit=101').status_code==422
    assert client.get('/api/v1/financial-integrity/runs',headers={'Authorization':'Bearer invalid'}).status_code==401
    assert client.post('/api/v1/financial-integrity/verify',json=body,headers={'X-Tenant-ID':str(other)}).status_code==400
    assert client.get('/api/v1/financial-integrity/runs/'+str(uuid4())).status_code==404
    for path in [f'settlements/{request.settlement_ids[0]}/verify',f'payouts/{request.payout_ids[0]}/verify','ledger/verify']:
        body['request_key']=str(uuid4()); result=client.post('/api/v1/'+path,json=body); assert result.status_code==202,(path,result.text)
        while run_one(engine): pass
        if path=='ledger/verify': assert client.get('/api/v1/ledger/verification/'+result.json()['id']).status_code==200
    definition=copy.deepcopy(CASES[0]['snapshot']['fee_policies'][0]); definition.update(provider_id=str(A),version='v2')
    response=client.post('/api/v1/financial-integrity/fee-policies',json=definition); assert response.status_code==201,response.text
    assert client.post('/api/v1/financial-integrity/fee-policies',json=definition).json()['id']==response.json()['id']
    definition['fixed_minor']=31
    assert client.post('/api/v1/financial-integrity/fee-policies',json=definition).status_code==422

@pytest.mark.parametrize('field,value',[('original_amount',None),('validation_status','invalid'),('validation_status','pending'),('lifecycle_status','recorded'),('lifecycle_status','failed'),('lifecycle_status','pending')])
def test_incomplete_canonical_evidence_cannot_verify(field,value):
    snapshot=copy.deepcopy(CASES[0]['snapshot']); snapshot['events'][0][field]=value
    result=evaluate(snapshot)
    assert result['status'] not in ['VERIFIED','VERIFIED_WITH_WARNINGS']
    assert any(c['status'] in ['FAILED','NOT_VERIFIABLE'] and c['evidence'] for c in result['checks'])

@pytest.mark.parametrize('mode',['expired','ambiguous','reported'])
def test_no_invented_fee_policy(mode):
    snapshot=copy.deepcopy(CASES[0]['snapshot']); definition=snapshot['fee_policies'][0]
    if mode=='expired': definition['effective_to']='2026-01-02T00:00:00+00:00'
    elif mode=='ambiguous': snapshot['fee_policies'].append(definition|{'version':'duplicate-version'})
    else: definition.update(model='provider_reported',fixed_minor=None)
    result=evaluate(snapshot)
    assert result['status'] not in ['VERIFIED','VERIFIED_WITH_WARNINGS']
    assert any(c['rule_id']=='fee.schedule' and c['status']=='NOT_VERIFIABLE' for c in result['checks'])


def test_retry_exhaustion_preserves_snapshot_without_partial_results(engine,financial_world,monkeypatch):
    ctx,_,_,_=financial_world; request,_=build_financial_sources(engine,financial_world)
    identifier=submit_verification(engine,ctx,request)
    monkeypatch.setattr(get_settings(),'financial_verification_max_attempts',2)
    def timeout(job): raise TimeoutError('private dependency endpoint')
    assert run_one(engine,hook=timeout)
    with Session(engine) as db,db.begin(): db.get(m.FinancialVerificationRun,identifier).next_retry_at=now()
    assert run_one(engine,hook=timeout)
    with Session(engine) as db:
        job=db.get(m.FinancialVerificationRun,identifier)
        assert job.status=='failed' and job.verification_status=='NOT_VERIFIABLE' and job.retry_count==2
        assert job.snapshot and job.last_error=='transient_dependency'
        assert db.scalar(select(func.count()).select_from(m.FinancialVerificationResult).where(m.FinancialVerificationResult.verification_run_id==identifier))==0
    assert not run_one(engine)

@pytest.mark.parametrize('value',[2**63,-(2**63)-1])
def test_minor_storage_overflow(value):
    with pytest.raises(MoneyError): minor(value)
    assert minor(2**63-1)==2**63-1 and minor(-(2**63))==-(2**63)

@pytest.mark.parametrize('field,value',[('tenant_id','another-tenant'),('amount_minor',-1000)])
def test_source_dimensions_and_sign_are_hard_constraints(field,value):
    snapshot=copy.deepcopy(CASES[0]['snapshot']); snapshot['events'][0][field]=value
    if field=='amount_minor': snapshot['events'][0]['original_amount']='-10.00'
    assert evaluate(snapshot)['status']=='FAILED'


def test_configured_reserve_cannot_disappear_as_a_statement_zero():
    snapshot=copy.deepcopy(CASES[0]['snapshot']); definition=copy.deepcopy(snapshot['fee_policies'][0])
    definition.update(rule_id='synthetic-required-reserve',kind='reserve',fixed_minor=100)
    snapshot['fee_policies'].append(definition)
    result=evaluate(snapshot)
    assert result['status']=='FAILED'
    assert any(c['rule_id']=='reserve.schedule' and c['code']=='RESERVE_MISMATCH' for c in result['checks'])


def test_documented_fee_scope_excludes_mirror_even_with_configured_schedule():
    snapshot=copy.deepcopy(CASES[0]['snapshot']); scoped=snapshot['policy']['fee_provider_ids']
    mirror=next(e for e in snapshot['events'] if e['provider_id'] not in scoped)
    definition=copy.deepcopy(snapshot['fee_policies'][0]); definition.update(provider_id=mirror['provider_id'])
    snapshot['fee_policies'].append(definition)
    assert evaluate(snapshot)['status']=='VERIFIED'
