"""Golden synthetic matching, exact conservation properties and real PostgreSQL safety checks."""
import copy,json,os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from uuid import UUID,uuid4
import pytest,simplejson
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine,select,func,text,update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app import models as m
from app.core.config import get_settings
from app.database.session import get_db
from app.ingestion.service import Ingestion,now
from app.normalization.service import schedule,execute as normalize
from app.reconciliation.contracts import Policy,Record,RunRequest
from app.reconciliation.engine import reconcile,allocate
from app.reconciliation.service import create_run,enqueue,execute,review,consumed,lock_tenant
from app.reconciliation.worker import run_one
from app.services.persistence import TenantContext,InvalidOperation,RecordNotFound
from app.main import create_app

GOLDEN=Path(__file__).resolve().parents[2]/'datasets/synthetic/reconciliation/golden.json'
CASES=json.loads(GOLDEN.read_text())['cases']

@pytest.mark.parametrize('case',CASES,ids=lambda case:case['name'])
def test_golden_and_order_independence(case):
    original=copy.deepcopy(case)
    output=reconcile(case['records'],case['policy'])
    assert {k:v['classification'] for k,v in output['results'].items()}==case['expected_classifications']
    assert reconcile(list(reversed(case['records'])),case['policy'])==output
    assert case==original
    for candidate in output['candidates']:
        if candidate['decision']=='accepted': assert candidate['eligible'] and all(candidate['evidence']['constraints'].values())
    assert all(v['allocated_minor']+v['remaining_minor']==next(r['available_minor'] for r in case['records'] if r['id']==k) for k,v in output['results'].items())


def test_namespace_no_bridge_no_match_and_tolerance_is_explicit():
    case=copy.deepcopy(CASES[0]); case['policy']={'composite_fields':[]}
    result=reconcile(case['records'],case['policy'])
    assert all(r['classification']=='unmatched' for r in result['results'].values())
    case=copy.deepcopy(CASES[0]); case['records'][1].update(amount_minor=99,available_minor=99)
    assert reconcile(case['records'],case['policy'])['results']['L']['classification']=='conflict'
    case['policy']['amount_tolerance_minor']=1
    result=reconcile(case['records'],case['policy'])
    assert result['results']['L']['classification']=='partially_matched' and result['results']['L']['remaining_minor']==1


def test_missing_time_and_weak_time_amount_blocked():
    case=copy.deepcopy(CASES[0]); case['records'][1]['occurred_at']=None
    result=reconcile(case['records'],case['policy'])
    assert result['results']['L']['classification']=='conflict'
    case['records'][0]['references']={}; case['records'][1]['references']={}
    assert not reconcile(case['records'],case['policy'])['candidates']


def test_conflicting_sibling_blocks_automatic_reference_match():
    case=copy.deepcopy(CASES[0]); bad=copy.deepcopy(case['records'][1]); bad.update(id='R2',amount_minor=200,available_minor=200)
    case['records'].append(bad)
    output=reconcile(case['records'],case['policy'])
    assert not any(c['decision']=='accepted' for c in output['candidates'])


def test_waterfall_conservation_exhaustive():
    template=CASES[0]['records'][0]
    for a in range(1,8):
        for b in range(1,8):
            for c in range(1,8):
                records={name:Record.model_validate(template|{'id':name,'side':side,'available_minor':amount,'amount_minor':amount}) for name,side,amount in [('L1','left',a),('L2','left',b),('R','right',c)]}
                rows=allocate(['L1','L2'],['R'],records)
                assert sum(r['amount_minor'] for r in rows)==min(a+b,c)
                for identifier,record in records.items():
                    assert sum(r['amount_minor'] for r in rows if identifier in [r['source_id'],r['target_id']])<=record.available_minor

@pytest.fixture(scope='module')
def engine():
    if os.getenv('RUN_DB_TESTS')!='1': pytest.skip('Requires PostgreSQL: RUN_DB_TESTS=1')
    root=create_engine(get_settings().database_url); schema='reconciliation_test_'+uuid4().hex
    with root.begin() as db: db.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine=create_engine(get_settings().database_url,connect_args={'options':f'-csearch_path={schema}'},
        json_serializer=lambda value:simplejson.dumps(value,use_decimal=True),json_deserializer=lambda value:simplejson.loads(value,use_decimal=True))
    try:
        with engine.begin() as connection:
            cfg=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini')); cfg.attributes['connection']=connection; command.upgrade(cfg,'head')
        yield engine
    finally:
        engine.dispose()
        with root.begin() as db: db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        root.dispose()

@pytest.fixture
def world(engine):
    tenant,other,A,B=uuid4(),uuid4(),uuid4(),uuid4()
    with Session(engine) as db,db.begin():
        db.add_all([m.Tenant(id=tenant,slug=tenant.hex,display_name='SYNTHETIC reconciliation'),m.Tenant(id=other,slug=other.hex,display_name='Other tenant')]); db.flush()
        db.add_all([m.Provider(id=A,tenant_id=tenant,name='synthetic-provider',provider_type='test',adapter_type='generic'),m.Provider(id=B,tenant_id=tenant,name='synthetic-ledger',provider_type='test',adapter_type='generic')])
    yield TenantContext(tenant,'test-reviewer'),other,A,B
    with Session(engine) as db,db.begin():
        db.execute(update(m.ReconciliationExecution).where(m.ReconciliationExecution.tenant_id==tenant,m.ReconciliationExecution.status.in_(['recorded','queued'])).values(status='failed'))


def build(engine,world,case_name='exact_one_to_one'):
    ctx,_,A,B=world; case=copy.deepcopy(next(c for c in CASES if c['name']==case_name)); ids={}
    aliases={'provider_transaction_id':'transaction_id','provider_event_id':'event_id','merchant_order_id':'order_id','payment_reference':'payment_reference','parent_transaction_reference':'parent_transaction_id','settlement_batch_reference':'settlement_batch_id','payout_reference':'payout_id','internal_ledger_reference':'ledger_reference'}
    with Session(engine) as db,db.begin():
        for row in case['records']:
            provider=A if row['side']=='left' else B
            payload={'event_type':row['event_type'],'amount':format(Decimal(row['amount_minor']).scaleb(-row['exponent']),'f'),
                'currency':row['currency'],'occurred_at':row['occurred_at'],'status':row['lifecycle_status'],'event_id':'synthetic-'+row['id']+'-'+uuid4().hex}
            payload.update({aliases[k]:v for k,v in row['references'].items()})
            registry,_=Ingestion(db,ctx).accept(provider,payload,simplejson.dumps(payload),'webhook',uuid4())
            job=schedule(db,ctx,registry.raw_event_id,uuid4()); result=normalize(db,job)
            assert result.canonical_event_id,result.outcome
            ids[row['id']]=result.canonical_event_id
    policy=case['policy']
    for bridge in policy.get('bridges',[]): bridge.update(source_provider_id=str(A),target_provider_id=str(B))
    if policy.get('provider_pairs'): policy['provider_pairs']=[[str(A),str(B)]]
    policy['name']=case_name
    request=RunRequest(request_key=uuid4(),source_event_ids=[ids[r['id']] for r in case['records'] if r['side']=='left'],
        target_event_ids=[ids[r['id']] for r in case['records'] if r['side']=='right'],source_dataset='synthetic_provider',target_dataset='synthetic_internal_ledger',policy=Policy.model_validate(policy))
    return request,ids


def submit(engine,ctx,request,queue=True):
    with Session(engine) as db,db.begin():
        job=create_run(db,ctx,request)
        if queue: enqueue(db,ctx,job.reconciliation_run_id)
        return job.reconciliation_run_id

@pytest.mark.parametrize('case_name',['exact_one_to_one','composite','temporal','ambiguous','partial_refund','split_capture','transactions_to_settlement','payout_to_settlements','settlement_split_payout','many_to_many','currency_mismatch','amount_mismatch','missing_internal_ledger','missing_provider','lifecycle_conflict','duplicate_source'])
def test_golden_database_storage(engine,world,case_name):
    ctx,_,_,_=world; request,ids=build(engine,world,case_name); run_id=submit(engine,ctx,request)
    assert run_one(engine)
    expected=next(c for c in CASES if c['name']==case_name)['expected_classifications']
    with Session(engine) as db:
        job=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.reconciliation_run_id==run_id))
        assert job.status=='completed',job.last_error
        results={row.financial_event_id:row for row in db.scalars(select(m.ReconciliationResult).where(m.ReconciliationResult.reconciliation_run_id==run_id))}
        assert {label:results[identifier].classification for label,identifier in ids.items()}==expected
        allocations=db.scalars(select(m.MatchAllocation).where(m.MatchAllocation.reconciliation_run_id==run_id)).all()
        for identifier in ids.values():
            event=db.get(m.FinancialEvent,identifier)
            used=sum(a.allocated_amount_minor for a in allocations if identifier in [a.source_event_id,a.target_event_id])
            assert used<=abs(event.amount_minor)
        if case_name=='many_to_many': assert len(allocations)==3
        # Same run execution and repeated creation never append another group/allocation.
        assert submit(engine,ctx,request.model_copy(update={'request_key':uuid4()}))==run_id
        count=len(allocations)
    assert not run_one(engine)
    with Session(engine) as db: assert db.scalar(select(func.count()).select_from(m.MatchAllocation).where(m.MatchAllocation.reconciliation_run_id==run_id))==count


def test_review_is_auditable_cannot_override_hard_constraints(engine,world):
    ctx,_,_,_=world; request,ids=build(engine,world,'ambiguous'); run=submit(engine,ctx,request); run_one(engine)
    with Session(engine) as db,db.begin():
        candidates=db.scalars(select(m.MatchCandidate).where(m.MatchCandidate.reconciliation_run_id==run).order_by(m.MatchCandidate.id)).all()
        key=uuid4(); first=review(db,ctx,candidates[0].id,'accept',key,'Compared explicit provider and ledger evidence')
        assert review(db,ctx,candidates[0].id,'accept',key,'Retry same review').id==first.id
        assert first.actor_id==ctx.actor_id and first.match_group_id
        other_id=candidates[1].id
    with Session(engine) as db,pytest.raises(InvalidOperation): review(db,ctx,other_id,'accept',uuid4(),'Must not reuse a consumed source')
    with Session(engine) as db,db.begin(): review(db,ctx,other_id,'reject',uuid4(),'Competing candidate rejected after review')
    request,_=build(engine,world,'currency_mismatch'); run=submit(engine,ctx,request); run_one(engine)
    with Session(engine) as db:
        candidate=db.scalar(select(m.MatchCandidate).where(m.MatchCandidate.reconciliation_run_id==run))
        with pytest.raises(InvalidOperation): review(db,ctx,candidate.id,'accept',uuid4(),'Cannot override currency')


def test_concurrent_runs_and_stale_balance_do_not_overallocate(engine,world):
    ctx,_,_,_=world; request,ids=build(engine,world)
    first=submit(engine,ctx,request)
    second_request=request.model_copy(update={'request_key':uuid4(),'source_dataset':'synthetic-second-comparison'})
    second=submit(engine,ctx,second_request)
    assert first!=second
    with ThreadPoolExecutor(max_workers=2) as pool: list(pool.map(lambda _:run_one(engine),range(2)))
    while run_one(engine): pass
    with Session(engine) as db:
        assert db.scalar(select(func.sum(m.MatchAllocation.allocated_amount_minor)).where(m.MatchAllocation.tenant_id==ctx.tenant_id))==100
        rows=db.scalars(select(m.ReconciliationResult).where(m.ReconciliationResult.reconciliation_run_id==second)).all()
        assert all(row.classification=='conflict' for row in rows)
        candidate=db.scalar(select(m.MatchCandidate).where(m.MatchCandidate.reconciliation_run_id==second))
        assert 'live_capacity' in candidate.evidence['unmatched_attributes']
        assert all(values['current_available_minor']==0 for values in candidate.evidence['live_capacity_values'].values())
        used=consumed(db,ctx.tenant_id,request.policy.allocation_scope,ids.values())
        assert all(used[str(identifier)]==100 for identifier in ids.values())


def test_failed_commit_and_interruption_are_atomic(engine,world):
    ctx,_,_,_=world; request,_=build(engine,world); run=submit(engine,ctx,request)
    def crash(job): raise ConnectionError('private injected dependency text')
    assert run_one(engine,hook=crash)
    with Session(engine) as db,db.begin():
        assert db.scalar(select(func.count()).select_from(m.MatchAllocation).where(m.MatchAllocation.tenant_id==ctx.tenant_id))==0
        assert db.scalar(select(func.count()).select_from(m.MatchCandidate).where(m.MatchCandidate.tenant_id==ctx.tenant_id))==0
        job=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.reconciliation_run_id==run))
        assert job.status=='queued' and job.retry_count==1 and job.last_error=='transient_dependency'; job.next_retry_at=now()
    def shutdown(job): raise SystemExit('simulated worker shutdown')
    with pytest.raises(SystemExit): run_one(engine,hook=shutdown)
    assert run_one(engine)
    with Session(engine) as db: assert db.scalar(select(func.count()).select_from(m.MatchAllocation).where(m.MatchAllocation.tenant_id==ctx.tenant_id))==1


def test_snapshot_history_immutable_and_overallocation_database_guard(engine,world):
    ctx,_,_,_=world; request,_=build(engine,world); run=submit(engine,ctx,request); run_one(engine)
    with Session(engine) as db:
        candidate=db.scalar(select(m.MatchCandidate).where(m.MatchCandidate.reconciliation_run_id==run))
        allocation=db.scalar(select(m.MatchAllocation).where(m.MatchAllocation.reconciliation_run_id==run))
        for model,identifier,values in [(m.ReconciliationRun,run,{'input_snapshot':{}}),(m.MatchCandidate,candidate.id,{'eligible':True}),
            (m.MatchAllocation,allocation.id,{'allocated_amount_minor':101})]:
            with pytest.raises(IntegrityError):
                with db.begin_nested(): db.execute(update(model).where(model.id==identifier).values(**values))
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.add(m.MatchAllocation(tenant_id=ctx.tenant_id,reconciliation_run_id=run,match_group_id=allocation.match_group_id,candidate_id=candidate.id,
                    source_event_id=allocation.source_event_id,target_event_id=allocation.target_event_id,allocation_scope=allocation.allocation_scope,
                    allocated_amount_minor=100,currency='USD',currency_exponent=2,allocation_type='exact',evidence={}))
                db.flush()
        snapshot=db.get(m.ReconciliationRun,run).input_snapshot
        plan=reconcile(snapshot['records'],snapshot['policy'])
        job=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.reconciliation_run_id==run))
        from app.ingestion.payloads import fingerprint
        assert fingerprint(plan)==job.statistics['proposal_hash']

@pytest.fixture
def client(engine,world,monkeypatch):
    ctx,_,_,_=world; settings=get_settings(); monkeypatch.setattr(settings,'dev_api_enabled',True)
    monkeypatch.setattr(settings,'dev_tenant_id',ctx.tenant_id); monkeypatch.setattr(settings,'dev_api_token',SecretStr('r'*32))
    app=create_app()
    def session():
        with Session(engine) as db: yield db
    app.dependency_overrides[get_db]=session
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+'r'*32; yield client


def test_apis_scope_results_reviews_and_discrepancies(client,engine,world):
    ctx,other,_,_=world; request,_=build(engine,world,'ambiguous')
    response=client.post('/api/v1/reconciliation/runs',json=request.model_dump(mode='json'))
    assert response.status_code==202,response.text
    run=response.json()['reconciliation_run_id']
    assert client.post(f'/api/v1/reconciliation/runs/{run}/execute').status_code==202
    assert run_one(engine)
    for path in ['reconciliation/runs',f'reconciliation/runs/{run}',f'reconciliation/runs/{run}/summary',f'reconciliation/runs/{run}/results',
        f'reconciliation/runs/{run}/candidates','reconciliation/unmatched','reconciliation/ambiguous','reconciliation/conflicts','reviews/pending',f'discrepancies?reconciliation_run_id={run}']:
        result=client.get('/api/v1/'+path); assert result.status_code==200,(path,result.text)
    candidates=client.get('/api/v1/reviews/pending').json()['items']; candidate=candidates[0]['id']
    assert client.get(f'/api/v1/reviews/{candidate}').json()['source_records']
    data={'request_key':str(uuid4()),'comments':'Auditable review'}
    assert client.post(f'/api/v1/reviews/{candidate}/defer',json=data).status_code==200
    data['request_key']=str(uuid4())
    accepted=client.post(f'/api/v1/reviews/{candidate}/accept',json=data); assert accepted.status_code==200,accepted.text
    group=accepted.json()['match_group_id']
    for path in ['match-groups',f'match-groups/{group}',f'match-groups/{group}/evidence',f'reviews/{candidate}/history']:
        assert client.get('/api/v1/'+path).status_code==200
    results=client.get(f'/api/v1/reconciliation/runs/{run}/results').json()['items']
    assert any(r['classification']=='ambiguous' and r['effective_classification']=='matched' for r in results)
    issue=client.get('/api/v1/discrepancies').json()['items'][0]
    assert client.get('/api/v1/discrepancies/'+issue['id']).status_code==200
    assert client.post('/api/v1/discrepancies/'+issue['id']+'/resolve',json={'comments':'Reviewed with evidence'}).status_code==200
    assert client.get('/api/v1/reconciliation/runs?limit=101').status_code==422
    assert client.get('/api/v1/reconciliation/runs?sort=tenant_id').status_code==422
    assert client.get('/api/v1/reviews/pending',headers={'Authorization':'Bearer invalid'}).status_code==401
    assert client.get('/api/v1/reconciliation/runs',headers={'X-Tenant-ID':str(other)}).status_code==400
    assert client.get(f'/api/v1/reconciliation/runs/{uuid4()}').status_code==404


def test_discrepancy_dedup_preserves_run_occurrences(engine,world):
    ctx,_,_,_=world; request,_=build(engine,world,'amount_mismatch')
    first=submit(engine,ctx,request); run_one(engine)
    second=submit(engine,ctx,request.model_copy(update={'request_key':uuid4(),'snapshot_revision':uuid4()})); run_one(engine)
    assert first!=second
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(m.Discrepancy).where(m.Discrepancy.tenant_id==ctx.tenant_id))==1
        assert db.scalar(select(func.count()).select_from(m.ReconciliationIssueOccurrence).where(m.ReconciliationIssueOccurrence.tenant_id==ctx.tenant_id))==2


def test_cross_tenant_inputs_and_new_scope_cannot_reset_capacity(engine,world):
    ctx,other,_,_=world; request,ids=build(engine,world)
    with Session(engine) as db,pytest.raises(RecordNotFound):
        create_run(db,TenantContext(other,'other-reviewer'),request)
    first=submit(engine,ctx,request); run_one(engine)
    policy=request.policy.model_copy(update={'name':'different-purpose','allocation_scope':'different-purpose'})
    second=submit(engine,ctx,request.model_copy(update={'request_key':uuid4(),'policy':policy})); run_one(engine)
    with Session(engine) as db:
        results=db.scalars(select(m.ReconciliationResult).where(m.ReconciliationResult.reconciliation_run_id==second)).all()
        assert all(row.classification=='excluded' for row in results)
        assert db.scalar(select(func.count()).select_from(m.MatchAllocation).where(m.MatchAllocation.tenant_id==ctx.tenant_id))==1


def test_database_global_capacity_independent_of_service_checks(engine,world):
    ctx,_,_,_=world; request,_=build(engine,world)
    first=submit(engine,ctx,request)
    second=submit(engine,ctx,request.model_copy(update={'request_key':uuid4(),'snapshot_revision':uuid4()}),queue=False)
    assert run_one(engine)
    with Session(engine) as db,pytest.raises(IntegrityError,match='Source allocation exceeds remaining capacity'):
        with db.begin():
            run=db.get(m.ReconciliationRun,second); plan=reconcile(run.input_snapshot['records'],run.input_snapshot['policy'])['candidates'][0]
            candidate=m.MatchCandidate(id=uuid4(),tenant_id=ctx.tenant_id,reconciliation_run_id=second,source_event_ids=plan['left'],target_event_ids=plan['right'],
                strategy='exact_reference',rule_id='match.exact_reference',rule_version='1',decision='accepted',eligible=True,evidence=plan['evidence'],allocation_plan=plan['allocations'],fingerprint='f'*64)
            db.add(candidate); db.flush()
            group=m.MatchGroup(id=uuid4(),tenant_id=ctx.tenant_id,reconciliation_run_id=second,match_status='verified',matching_policy_version=run.policy_version,evidence={})
            db.add(group); db.flush()
            for row in run.input_snapshot['records']:
                db.add(m.MatchGroupEvent(tenant_id=ctx.tenant_id,match_group_id=group.id,reconciliation_run_id=second,financial_event_id=UUID(row['id']),
                    side=row['side'],allocated_amount_minor=100,currency='USD',currency_exponent=2))
            db.flush()
            db.add(m.MatchAllocation(tenant_id=ctx.tenant_id,reconciliation_run_id=second,match_group_id=group.id,candidate_id=candidate.id,
                source_event_id=UUID(plan['left'][0]),target_event_id=UUID(plan['right'][0]),allocation_scope=request.policy.allocation_scope,
                allocated_amount_minor=100,currency='USD',currency_exponent=2,allocation_type='exact',evidence={}))
            db.flush()


def test_configured_time_window_is_hard_constraint():
    case=copy.deepcopy(CASES[0]); case['records'][1]['occurred_at']='2026-11-11T07:00:01+00:00'
    output=reconcile(case['records'],case['policy'])
    assert output['results']['L']['classification']=='conflict'
    assert output['candidates'][0]['evidence']['constraints']['timestamp'] is False


def test_same_job_concurrent_workers_and_policy_version_guard(engine,world):
    ctx,_,_,_=world; request,_=build(engine,world)
    with ThreadPoolExecutor(max_workers=4) as pool:
        runs=list(pool.map(lambda _:submit(engine,ctx,request),range(4)))
    assert len(set(runs))==1
    with ThreadPoolExecutor(max_workers=4) as pool: list(pool.map(lambda _:run_one(engine),range(4)))
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(m.MatchAllocation).where(m.MatchAllocation.tenant_id==ctx.tenant_id))==1
        changed=request.model_copy(update={'request_key':uuid4(),'snapshot_revision':uuid4(),'policy':request.policy.model_copy(update={'time_window_seconds':120})})
        with pytest.raises(InvalidOperation,match='policy changed'): create_run(db,ctx,changed)


def test_retry_exhaustion_and_authorized_reenqueue(engine,world,monkeypatch):
    ctx,_,_,_=world; request,_=build(engine,world); run=submit(engine,ctx,request)
    monkeypatch.setattr(get_settings(),'reconciliation_max_attempts',1)
    def crash(job): raise ConnectionError('private dependency text')
    run_one(engine,hook=crash)
    with Session(engine) as db,db.begin():
        job=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.reconciliation_run_id==run))
        assert job.status=='failed' and job.started_at and job.completed_at
        assert job.last_error=='transient_dependency'
        enqueue(db,ctx,run)
    assert run_one(engine)
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(m.MatchAllocation).where(m.MatchAllocation.tenant_id==ctx.tenant_id))==1


def test_worker_skips_busy_tenant_instead_of_blocking_all_replicas(engine,world):
    ctx,_,_,_=world; request,_=build(engine,world); submit(engine,ctx,request)
    with Session(engine) as db,db.begin():
        lock_tenant(db,ctx.tenant_id)
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(run_one,engine).result(timeout=3) is False
    assert run_one(engine)


def test_minimum_signed_bigint_is_excluded_without_result_overflow(engine,world):
    ctx,_,provider,_=world
    payload={'event_type':'ADJUSTMENT','amount':'-92233720368547758.08','currency':'USD','occurred_at':'2026-11-10T07:00:00Z',
        'status':'COMPLETED','event_id':'synthetic-bigint-minimum'}
    with Session(engine) as db,db.begin():
        registry,_=Ingestion(db,ctx).accept(provider,payload,simplejson.dumps(payload),'webhook',uuid4())
        job=schedule(db,ctx,registry.raw_event_id,uuid4()); result=normalize(db,job); identifier=result.canonical_event_id
        assert db.get(m.FinancialEvent,identifier).amount_minor==-(2**63)
    request=RunRequest(request_key=uuid4(),source_event_ids=[identifier],source_dataset='synthetic-extreme',target_dataset='synthetic-empty')
    run=submit(engine,ctx,request); assert run_one(engine)
    with Session(engine) as db:
        result=db.scalar(select(m.ReconciliationResult).where(m.ReconciliationResult.reconciliation_run_id==run))
        assert result.classification=='excluded' and result.reason=='unsupported_magnitude'
        assert result.eligible_minor==result.allocated_minor==result.remaining_minor==0
