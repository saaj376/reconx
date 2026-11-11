"""Synthetic trust/anomaly golden cases and real PostgreSQL safety tests."""
import copy,json
from pathlib import Path
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from uuid import uuid4,UUID
import pytest
from app.trust_engine.engine import evaluate
from app.trust_engine.quality import assess
from app.trust_engine.contracts import TrustPolicy,AnomalyPolicy,ModelConfig,CompletenessProfile
from app.anomaly_detection.engine import detect
from app.anomaly_detection.statistics import evaluate as statistical,describe,quantile,population
from app.anomaly_detection.models import train,predict,metrics
GOLDEN=Path(__file__).resolve().parents[2]/'datasets/synthetic/trust-engine/golden.json'
CASES=json.loads(GOLDEN.read_text())['cases']

@pytest.mark.parametrize('case',CASES,ids=lambda c:c['name'])
def test_anomaly_golden(case):
    original=copy.deepcopy(case['snapshot']);result=detect(case['snapshot'],case['policy']);findings=result['findings']
    assert bool(findings)==case['expected_anomalous'],[(f['rule_id'],f['observed'],f['expected']) for f in findings]
    if case['expected_anomalous']:
        assert any(f['rule_id']==case['expected_rule'] and f['method']==case['expected_method'] and f['severity']==case['expected_severity'] for f in findings)
        for f in findings:
            assert f['review_status']==case['expected_review_status'] and all(k in f for k in case['expected_evidence'])
    assert detect(case['snapshot'],case['policy'])==result and case['snapshot']==original


def trust_record():
    when='2026-11-10T12:00:00+00:00';record=copy.deepcopy(CASES[0]['snapshot']['events'][0]);record.update(validation_status='valid',raw_event_id='synthetic-raw',normalization_attempt_id='normalization-id',references={'provider_transaction_id':'SYNTHETIC-ref'},validation_findings=[],audit_ids=['audit-id'],
        raw_evidence={'id':'synthetic-raw','payload_preserved':True,'hash_matches':True,'provenance':'authenticated_webhook'},
        matching={'run_id':'recon-id','classification':'matched','completed_at':when,'candidates':[{'id':'candidate-id','accepted_effect':True,'reviewed':False,'decision':'accepted','evidence':{'constraints':{'tenant':True,'currency':True,'amount':True},'matched_attributes':['reference','currency','timestamp'],'reference_comparison':[{'equal':True,'namespace':'SYNTHETIC-guaranteed-reference'}],'amount_difference_minor':0,'timestamp_difference_microseconds':0}}]},
        financial={'id':'verification-id','status':'VERIFIED','completed_at':when,'checks':[{'rule_id':'settlement.equation','status':'VERIFIED','code':'CHECK_PASSED','event_ids':[]}]},discrepancies=[])
    return record,{'as_of':'2026-11-11T12:00:00+00:00'}


def test_five_dimensions_and_explainable_high_trust():
    record,context=trust_record();result=evaluate(record,context)
    assert result['classification']=='HIGH_TRUST' and len(result['dimensions'])==5
    for dimension in result['dimensions']:
        assert dimension['score']==100 and dimension['calculation']['passed_weight']==dimension['calculation']['total_weight']
        assert dimension['rules_applied'] and dimension['supporting_evidence'] and dimension['evaluated_at']==context['as_of']

@pytest.mark.parametrize('failure',['financial','critical','raw','ambiguous','synthetic','manual','normalization'])
def test_no_average_can_hide_a_gate(failure):
    record,context=trust_record()
    if failure=='financial':record['financial']['status']='FAILED'
    elif failure=='critical':record['discrepancies']=[{'id':'issue','severity':'critical','status':'open'}]
    elif failure=='raw':record['raw_evidence']['hash_matches']=False
    elif failure=='ambiguous':record['matching']['classification']='ambiguous'
    elif failure in ['synthetic','manual']:record['raw_evidence']['provenance']=failure
    else:record['normalization_attempt_id']=None
    result=evaluate(record,context,{'moderate_min':0,'high_min':1})
    assert result['classification']!='HIGH_TRUST'
    if failure in ['financial','critical']:assert result['classification']=='BLOCKED'
    if failure in ['synthetic','manual']:assert result['classification']!='BLOCKED'


def test_optional_fields_provider_profiles_and_stage4_findings():
    record,_=trust_record();result=assess(record)
    assert result['status']=='VALID_WITH_WARNINGS'
    profile=CompletenessProfile(provider_id=uuid4(),required_fields=['references.merchant_order_id'],optional_fields=[]).model_dump(mode='json')
    assert assess(record,[profile])['status']=='VALID_WITH_WARNINGS'
    profile['provider_id']=None
    assert assess(record,[profile])['status']=='INCOMPLETE'
    record['validation_findings']=[{'rule_id':'financial.currency','rule_version':'1','severity':'error','field':'currency','message':'Stage 4 invalid currency','code':'unsupported_currency'}]
    assert assess(record)['status']=='INVALID'


def test_old_closed_records_are_not_stale_due_to_event_age():
    record,context=trust_record();record['occurred_at']='2020-01-01T00:00:00+00:00';record['ingested_at']='2020-01-01T00:01:00+00:00'
    result=evaluate(record,context);fresh=next(d for d in result['dimensions'] if d['dimension']=='data_freshness')
    assert fresh['score']==100
    record['lifecycle_status']='pending';record['financial']=None
    fresh=next(d for d in evaluate(record,context)['dimensions'] if d['dimension']=='data_freshness');assert fresh['score']<100


def test_statistical_formulas_sparse_zero_variance_and_future_leakage():
    rows=[{'id':str(i),'value':str(v)} for i,v in enumerate([1,2,3,4,5])];summary=describe(rows,5)
    assert Decimal(summary['mean'])==3 and Decimal(summary['median'])==3 and Decimal(summary['mad'])==1 and Decimal(summary['iqr'])==2
    assert describe(rows[:2],5)['status']=='INSUFFICIENT_BASELINE_DATA'
    assert quantile([Decimal(1),Decimal(2)],Decimal('.5'))==Decimal('1.5')
    snapshot=copy.deepcopy(CASES[0]['snapshot']);history=copy.deepcopy(snapshot['history']);future=copy.deepcopy(history[0]);future.update(id='future',value='999999',occurred_at=snapshot['as_of'])
    first=detect(snapshot,{'methods':['z_score']});snapshot['history'].append(future)
    assert first==detect(snapshot,{'methods':['z_score']})


def model_samples():
    snapshot=CASES[0]['snapshot'];rows=copy.deepcopy(snapshot['history'])
    for i,row in enumerate(rows):row['value']=str(95+i)
    targets=copy.deepcopy(snapshot['targets']);targets[0]['id']='normal-holdout';targets[0]['value']='101'
    unusual=copy.deepcopy(targets[0]);unusual.update(id='anomalous-holdout',value='10000');return rows,targets+[unusual]


def test_isolation_forest_safe_artifact_reproducibility_and_metrics():
    rows,targets=model_samples();artifact=train(rows,{});assert train(rows,{})==artifact
    result=predict(targets,artifact);assert not result[0]['anomalous'] and result[1]['anomalous']
    assert predict(targets,json.loads(json.dumps(artifact)))==result
    measured=metrics(result,{'normal-holdout':False,'anomalous-holdout':True});assert measured['precision']=='1' and measured['recall']=='1' and measured['false_positive_rate']=='0'
    with pytest.raises(ValueError):predict(rows[:1],artifact)
    other=copy.deepcopy(targets);other[0]['currency']='JPY'
    with pytest.raises(ValueError):predict(other,artifact)
    with pytest.raises(ValueError):train(rows[:2],{})
    same=copy.deepcopy(rows)
    for r in same:r['value']='100'
    with pytest.raises(ValueError):train(same,{})

from sqlalchemy import select,update,func,text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from pydantic import SecretStr
from app import models as m
from app.core.config import get_settings
from app.database.session import get_db
from app.main import create_app
from app.services.persistence import TenantContext,InvalidOperation,RecordNotFound
from app.ingestion.service import Ingestion,now
from app.normalization.service import schedule,execute as normalize
from app.trust_engine.contracts import EvaluationRequest,DetectRequest,ConfigRequest,ReviewRequest,ModelRequest,TrainRequest,ModelEvaluationRequest,ActivationRequest
from app.trust_engine.service import (create_job,add_policy,register_model,train_model,evaluate_model,deploy_model,review,active_deployment)
from app.trust_engine.worker import run_one
from app.financial_integrity.worker import run_one as financial_one
from app.financial_integrity.service import create_verification
from test_reconciliation import engine,world
from test_financial_integrity import financial_world,build_financial_sources
import simplejson

@pytest.fixture
def assessment_world(engine,financial_world):
    yield financial_world
    with Session(engine) as db,db.begin():
        db.execute(update(m.AssessmentJob).where(m.AssessmentJob.tenant_id==financial_world[0].tenant_id,m.AssessmentJob.status=='queued').values(status='failed'))

def full_sources(engine,world,net_delta=0):
    request,events=build_financial_sources(engine,world,net_delta=net_delta)
    with Session(engine) as db,db.begin():identifier=create_verification(db,world[0],request).id
    assert financial_one(engine)
    return EvaluationRequest(request_key=uuid4(),reconciliation_run_id=request.reconciliation_run_id,verification_run_id=identifier),events

def submit(engine,ctx,request,kind='trust'):
    with Session(engine) as db,db.begin():return create_job(db,ctx,request,kind).id


def test_persisted_trust_quality_history_provenance_and_immutable_evidence(engine,assessment_world):
    ctx=assessment_world[0];request,events=full_sources(engine,assessment_world);identifier=submit(engine,ctx,request)
    assert run_one(engine) and not run_one(engine)
    with Session(engine) as db:
        job=db.get(m.AssessmentJob,identifier);assert job.status=='completed',job.last_error
        evaluations=db.scalars(select(m.TrustEvaluation).where(m.TrustEvaluation.job_id==identifier)).all();assert len(evaluations)==2
        assert all(e.classification in ['MODERATE_TRUST','LOW_TRUST'] and 'NON_AUTHENTICATED_PROVIDER_PROVENANCE' in e.gates for e in evaluations)
        assert db.scalar(select(func.count()).select_from(m.TrustDimensionResult).where(m.TrustDimensionResult.evaluation_id.in_({e.id for e in evaluations})))==10
        record=next(r for r in job.snapshot['events'] if r['id']==str(events['capture']));assert record['raw_evidence']['hash_matches'] and record['raw_evidence']['provenance']=='synthetic'
        assert record['financial']['status']=='VERIFIED' and record['matching']['classification']=='matched'
        assert db.get(m.FinancialEvent,events['capture']).amount_minor==1000
        for model,row,values in [(m.AssessmentJob,job,{'snapshot':{}}),(m.TrustEvaluation,evaluations[0],{'classification':'HIGH_TRUST'})]:
            with pytest.raises(IntegrityError):
                with db.begin_nested():db.execute(update(model).where(model.id==row.id).values(**values))
    assert submit(engine,ctx,request)==identifier
    new=submit(engine,ctx,request.model_copy(update={'request_key':uuid4()}));assert run_one(engine)
    with Session(engine) as db:
        assert all(e.previous_evaluation_id for e in db.scalars(select(m.TrustEvaluation).where(m.TrustEvaluation.job_id==new)))
    quality=submit(engine,ctx,request.model_copy(update={'request_key':uuid4()}),'quality');assert run_one(engine)
    with Session(engine) as db:assert db.scalar(select(func.count()).select_from(m.DataQualityResult).where(m.DataQualityResult.job_id==quality))==2


def test_failed_financial_result_blocks_trust_without_changing_it(engine,assessment_world):
    ctx=assessment_world[0];request,_=full_sources(engine,assessment_world,net_delta=1);identifier=submit(engine,ctx,request);assert run_one(engine)
    with Session(engine) as db:
        assert db.get(m.FinancialVerificationRun,request.verification_run_id).verification_status=='FAILED'
        assert all(e.classification=='BLOCKED' for e in db.scalars(select(m.TrustEvaluation).where(m.TrustEvaluation.job_id==identifier)))


def detection_request(world,policy_id=None):
    return DetectRequest(request_key=uuid4(),provider_ids=[world[2]],window_start=datetime(2026,11,10,tzinfo=timezone.utc),window_end=datetime.now(timezone.utc),baseline_days=30,policy_id=policy_id)


def test_detection_dedup_review_history_and_no_financial_mutation(engine,assessment_world):
    ctx,_,A,_=assessment_world;full_sources(engine,assessment_world)
    with Session(engine) as db,db.begin():
        policy=add_policy(db,ctx,ConfigRequest(name='synthetic-large',version='v1',kind='anomaly',source='SYNTHETIC threshold',definition={'max_amount_minor':500,'thresholds_currency':'USD','methods':[]}));policy_id=policy.id
    request=detection_request(assessment_world,policy_id);identifier=submit(engine,ctx,request,'detect');assert run_one(engine)
    with Session(engine) as db:
        job=db.get(m.AssessmentJob,identifier);assert job.status=='completed',job.last_error
        anomaly=db.scalar(select(m.Anomaly).where(m.Anomaly.first_job_id==identifier,m.Anomaly.rule_id=='transaction.large'));assert anomaly
        aid=anomaly.id;before=db.scalar(select(func.count()).select_from(m.Discrepancy).where(m.Discrepancy.tenant_id==ctx.tenant_id))
        with pytest.raises(IntegrityError):
            with db.begin_nested():db.execute(update(m.Anomaly).where(m.Anomaly.id==aid).values(status='RESOLVED'))
    decision=ReviewRequest(request_key=uuid4(),comments='SYNTHETIC expected large capture; reviewed against source')
    with Session(engine) as db,db.begin():
        result=review(db,ctx,aid,decision,'FALSE_POSITIVE');assert review(db,ctx,aid,decision,'FALSE_POSITIVE').id==result.id
    second=submit(engine,ctx,request.model_copy(update={'request_key':uuid4()}),'detect');assert run_one(engine)
    with Session(engine) as db:
        assert db.get(m.Anomaly,aid).status=='FALSE_POSITIVE'
        assert db.scalar(select(func.count()).select_from(m.AnomalyEvidence).where(m.AnomalyEvidence.anomaly_id==aid))==2
        assert db.scalar(select(func.count()).select_from(m.Discrepancy).where(m.Discrepancy.tenant_id==ctx.tenant_id))==before
        with pytest.raises(IntegrityError):
            with db.begin_nested():db.execute(update(m.AnomalyReview).where(m.AnomalyReview.anomaly_id==aid).values(comments='rewritten'))
    with Session(engine) as db,db.begin():
        review(db,ctx,aid,ReviewRequest(request_key=uuid4(),comments='Reopened after new evidence'),'INVESTIGATING')
        review(db,ctx,aid,ReviewRequest(request_key=uuid4(),comments='Confirmed unusual, not a financial authorization'),'CONFIRMED')
        review(db,ctx,aid,ReviewRequest(request_key=uuid4(),comments='Operational investigation completed'),'RESOLVED')


def test_policy_versions_scope_historical_time_and_idempotent_requests(engine,assessment_world):
    ctx,other,A,_=assessment_world;request,events=full_sources(engine,assessment_world)
    data=ConfigRequest(name='trust-policy',version='v1',kind='trust',source='Synthetic test policy',definition={})
    with Session(engine) as db,db.begin():
        first=add_policy(db,ctx,data);assert add_policy(db,ctx,data).id==first.id
        with pytest.raises(InvalidOperation):add_policy(db,ctx,data.model_copy(update={'definition':{'high_min':99}}))
        with pytest.raises(RecordNotFound):create_job(db,TenantContext(other,'other'),request,'trust')
        with pytest.raises(InvalidOperation):create_job(db,ctx,request.model_copy(update={'as_of':datetime(2020,1,1,tzinfo=timezone.utc)}),'trust')
    identifier=submit(engine,ctx,request)
    with Session(engine) as db,db.begin():
        with pytest.raises(InvalidOperation):create_job(db,ctx,request.model_copy(update={'entity_ids':[events['capture']]}),'trust')
    assert run_one(engine)


def test_atomic_retry_shutdown_concurrent_jobs_and_exhaustion(engine,assessment_world,monkeypatch):
    ctx=assessment_world[0];request,_=full_sources(engine,assessment_world)
    with ThreadPoolExecutor(max_workers=4) as pool:identifiers=list(pool.map(lambda _:submit(engine,ctx,request),range(4)))
    assert len(set(identifiers))==1;identifier=identifiers[0]
    def failure(job):raise ConnectionError('private infrastructure information')
    assert run_one(engine,hook=failure)
    with Session(engine) as db,db.begin():
        job=db.get(m.AssessmentJob,identifier);assert job.retry_count==1 and job.status=='queued';job.next_retry_at=now()
        assert db.scalar(select(func.count()).select_from(m.TrustEvaluation).where(m.TrustEvaluation.job_id==identifier))==0
    def shutdown(job):raise SystemExit('simulated worker termination')
    with pytest.raises(SystemExit):run_one(engine,hook=shutdown)
    with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(lambda _:run_one(engine),range(3)))
    with Session(engine) as db:
        assert db.get(m.AssessmentJob,identifier).status=='completed'
        assert db.scalar(select(func.count()).select_from(m.TrustEvaluation).where(m.TrustEvaluation.job_id==identifier))==2
    identifier=submit(engine,ctx,request.model_copy(update={'request_key':uuid4()}));monkeypatch.setattr(get_settings(),'assessment_max_attempts',1)
    assert run_one(engine,hook=failure)
    with Session(engine) as db:
        job=db.get(m.AssessmentJob,identifier);assert job.status=='failed' and job.last_error=='transient_dependency' and job.snapshot


def model_source_data(engine,world):
    ctx,_,A,_=world;training=[];holdout=[];end=datetime(2026,11,10,6,tzinfo=timezone.utc)
    with Session(engine) as db,db.begin():
        for index in range(32):
            when=end-timedelta(hours=30-index) if index<30 else end+timedelta(minutes=index)
            amount=95+index if index<30 else 101 if index==30 else 10000
            body={'event_type':'capture','amount':str(Decimal(amount).scaleb(-2)),'currency':'USD','occurred_at':when.isoformat(),'status':'CAPTURED','event_id':'SYNTHETIC-model-'+uuid4().hex,'transaction_id':'SYNTHETIC-model-ref-'+uuid4().hex}
            raw,_=Ingestion(db,ctx).accept(A,body,simplejson.dumps(body),'webhook',uuid4());attempt=normalize(db,schedule(db,ctx,raw.raw_event_id,uuid4()));assert attempt.canonical_event_id
            (training if index<30 else holdout).append(attempt.canonical_event_id)
    return training,holdout,end


def test_model_lifecycle_training_holdout_activation_rollback_and_tenant_isolation(engine,assessment_world):
    ctx,other,A,_=assessment_world;training,holdout,end=model_source_data(engine,assessment_world)
    with Session(engine) as db,db.begin():
        model=register_model(db,ctx,ModelRequest(name='synthetic-forest',provider_id=A,currency='USD',event_type='capture'));mid=model.id
        job=train_model(db,ctx,mid,TrainRequest(request_key=uuid4(),version='v1',start=end-timedelta(days=2),end=end));jid=job.id
    assert run_one(engine)
    with Session(engine) as db:
        job=db.get(m.AssessmentJob,jid);assert job.status=='completed',job.last_error
        version_id=UUID(job.output['version_id']);version=db.get(m.AnomalyModelVersion,version_id)
        assert version.training_metadata['training_count']==30 and version.artifact['training_ids']
        assert active_deployment(db,ctx,mid) is None
    activation=ActivationRequest(request_key=uuid4(),version_id=version_id,comments='Synthetic model activation')
    with Session(engine) as db,db.begin():
        with pytest.raises(InvalidOperation):deploy_model(db,ctx,mid,activation,'activate')
        with pytest.raises(RecordNotFound):evaluate_model(db,TenantContext(other,'other'),mid,ModelEvaluationRequest(request_key=uuid4(),version_id=version_id,labels={holdout[0]:False,holdout[1]:True},label_source='Synthetic labels',source_kind='synthetic'))
        job=evaluate_model(db,ctx,mid,ModelEvaluationRequest(request_key=uuid4(),version_id=version_id,labels={holdout[0]:False,holdout[1]:True},label_source='SYNTHETIC normal and large outlier',source_kind='synthetic'));eid=job.id
    assert run_one(engine)
    with Session(engine) as db,db.begin():
        job=db.get(m.AssessmentJob,eid);assert job.status=='completed' and job.output['passed'],job.output
        first=deploy_model(db,ctx,mid,activation,'activate');assert deploy_model(db,ctx,mid,activation,'activate').id==first.id
        assert active_deployment(db,ctx,mid).version_id==version_id
        deploy_model(db,ctx,mid,ActivationRequest(request_key=uuid4(),comments='Synthetic deactivation'),'deactivate');assert active_deployment(db,ctx,mid) is None
        deploy_model(db,ctx,mid,activation.model_copy(update={'request_key':uuid4(),'comments':'Explicit rollback to evaluated version'}),'activate')
    request=DetectRequest(request_key=uuid4(),provider_ids=[A],window_start=end,window_end=datetime.now(timezone.utc),model_version_id=version_id)
    identifier=submit(engine,ctx,request,'detect');assert run_one(engine)
    with Session(engine) as db:
        job=db.get(m.AssessmentJob,identifier);assert job.status=='completed',job.last_error
        assert len(job.output['predictions'])==2 and any(p['anomalous'] for p in job.output['predictions'])

@pytest.fixture
def assessment_client(engine,assessment_world,monkeypatch):
    settings=get_settings();monkeypatch.setattr(settings,'dev_api_enabled',True);monkeypatch.setattr(settings,'dev_tenant_id',assessment_world[0].tenant_id);monkeypatch.setattr(settings,'dev_api_token',SecretStr('s'*32))
    app=create_app()
    def session():
        with Session(engine) as db:yield db
    app.dependency_overrides[get_db]=session
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+'s'*32;yield client


def test_api_trust_quality_detection_review_static_routes_auth_and_scope(engine,assessment_world,assessment_client):
    client=assessment_client;ctx=assessment_world[0];request,events=full_sources(engine,assessment_world)
    response=client.post('/api/v1/trust/evaluate',json=request.model_dump(mode='json'));assert response.status_code==202,response.text
    identifier=response.json()['id'];assert run_one(engine)
    for path in ['trust/evaluations','trust/policies','trust/dimensions','data-quality/profiles','data-quality/rules','assessment-jobs','anomalies/rules','anomalies/baselines','anomalies/summary','anomaly-models']:
        result=client.get('/api/v1/'+path);assert result.status_code==200,(path,result.text)
    eid=client.get('/api/v1/trust/evaluations').json()['items'][0]['id']
    for path in [f'trust/evaluations/{eid}',f'trust/entities/{events["capture"]}',f'trust/entities/{events["capture"]}/history',f'assessment-jobs/{identifier}']:
        assert client.get('/api/v1/'+path).status_code==200
    body=request.model_copy(update={'request_key':uuid4()}).model_dump(mode='json');result=client.post('/api/v1/data-quality/evaluate',json=body);assert result.status_code==202;assert run_one(engine)
    assert client.get('/api/v1/data-quality/results?status=VALID').status_code==200
    assert client.get('/api/v1/trust/evaluations?limit=101').status_code==422
    assert client.get('/api/v1/trust/dimensions',headers={'Authorization':'Bearer wrong'}).status_code==401
    assert client.get('/api/v1/trust/policies',headers={'X-Tenant-ID':str(assessment_world[1])}).status_code==400
    assert client.get('/api/v1/trust/entities/'+str(uuid4())).status_code==404
    config={'name':'api-threshold','version':'v1','kind':'anomaly','source':'SYNTHETIC threshold','definition':{'max_amount_minor':500,'thresholds_currency':'USD','methods':[]}}
    response=client.post('/api/v1/assessment-configurations',json=config);assert response.status_code==201,response.text
    assert client.post('/api/v1/assessment-configurations',json=config).json()['id']==response.json()['id']
    cfgid=UUID(response.json()['id']);config['definition']['max_amount_minor']=600
    assert client.post('/api/v1/assessment-configurations',json=config).status_code==422
    result=client.post('/api/v1/anomalies/detect',json=detection_request(assessment_world,cfgid).model_dump(mode='json'));assert result.status_code==202,result.text
    assert run_one(engine)
    anomaly=client.get('/api/v1/anomalies').json()['items'][0];aid=anomaly['id']
    assert client.get('/api/v1/anomalies/'+aid).status_code==200
    assert client.get('/api/v1/anomalies/'+aid+'/evidence').json()['total']>0
    for action in ['acknowledge','investigate','confirm','resolve','investigate','false-positive','investigate','dismiss']:
        response=client.post('/api/v1/anomalies/'+aid+'/'+action,json={'request_key':str(uuid4()),'comments':'SYNTHETIC controlled operational review'})
        assert response.status_code==200,(action,response.text)
    assert client.get('/api/v1/anomalies/'+aid+'/reviews').json()['total']==8
    summary=client.get('/api/v1/anomalies/summary').json();assert summary['false_positive_reviews']==1 and summary['financial_actions_authorized'] is False
    with Session(engine) as db:
        # Anomaly review did not rewrite deterministic financial verification.
        assert db.get(m.FinancialVerificationRun,request.verification_run_id).verification_status=='VERIFIED'


def test_model_management_apis_and_safe_bounded_execution(engine,assessment_world,assessment_client):
    client=assessment_client;training,holdout,end=model_source_data(engine,assessment_world)
    response=client.post('/api/v1/anomaly-models',json={'name':'api-model','provider_id':str(assessment_world[2]),'currency':'USD','event_type':'capture'})
    assert response.status_code==201,response.text;mid=response.json()['id']
    result=client.post(f'/api/v1/anomaly-models/{mid}/train',json=TrainRequest(request_key=uuid4(),version='v1',start=end-timedelta(days=2),end=end).model_dump(mode='json'))
    assert result.status_code==202,result.text;assert run_one(engine)
    version=client.get(f'/api/v1/anomaly-models/{mid}/versions').json()['items'][0]['id']
    for path in [f'anomaly-models/{mid}',f'anomaly-models/{mid}/versions',f'anomaly-models/{mid}/evaluations',f'anomaly-models/{mid}/deployments']:
        assert client.get('/api/v1/'+path).status_code==200
    result=client.post(f'/api/v1/anomaly-models/{mid}/evaluate',json=ModelEvaluationRequest(request_key=uuid4(),version_id=UUID(version),labels={holdout[0]:False,holdout[1]:True},label_source='SYNTHETIC API holdout',source_kind='synthetic').model_dump(mode='json'))
    assert result.status_code==202,result.text;assert run_one(engine)
    result=client.post(f'/api/v1/anomaly-models/{mid}/activate',json={'request_key':str(uuid4()),'version_id':version,'comments':'Explicit tested version activation'});assert result.status_code==200,result.text
    result=client.post(f'/api/v1/anomaly-models/{mid}/deactivate',json={'request_key':str(uuid4()),'comments':'Explicit deactivation'});assert result.status_code==200,result.text
    assert client.get(f'/api/v1/anomaly-models/{mid}').json()['active_deployment'] is None


def test_exported_isolation_scores_match_official_sklearn():
    import numpy as np
    from sklearn.ensemble import IsolationForest
    from app.anomaly_detection.models import features
    rows,targets=model_samples();artifact=train(rows,{})
    official=IsolationForest(n_estimators=50,max_samples=30,contamination=.05,random_state=42,n_jobs=1).fit(np.asarray(features(rows,artifact['scale']),dtype=np.float32))
    expected=official.decision_function(np.asarray(features(targets,artifact['scale']),dtype=np.float32))
    actual=predict(targets,artifact)
    assert [float(p['decision_function']) for p in actual]==pytest.approx(expected,abs=1e-12)
    assert [p['anomalous'] for p in actual]==list(expected<0)


def test_baseline_excludes_late_history_even_when_available_by_evaluation_end():
    snapshot=copy.deepcopy(CASES[0]['snapshot']);original=detect(snapshot,{'methods':['z_score']})
    late=copy.deepcopy(snapshot['history'][0]);late.update(id='late-history',value='100000',available_at='2026-11-10T18:00:00+00:00');snapshot['history'].append(late)
    assert detect(snapshot,{'methods':['z_score']})==original

@pytest.mark.parametrize('changes',[{'z_threshold':3.5},{'min_amount_minor':3.5,'thresholds_currency':'USD'},{'enabled_rule_ids':['invented']},{'thresholds_currency':'ZZZ'}])
def test_invalid_statistical_configuration_is_rejected(changes):
    with pytest.raises(ValueError):AnomalyPolicy.model_validate(changes)


def test_rule_severity_and_enablement_are_versioned_configuration():
    case=next(c for c in CASES if c['name']=='unusually_large_transaction')
    assert not detect(case['snapshot'],case['policy']|{'enabled_rule_ids':[]})['findings']
    result=detect(case['snapshot'],case['policy']|{'severity_overrides':{'transaction.large':'CRITICAL'}})
    assert result['findings'][0]['severity']=='CRITICAL'


def test_generic_provider_api_telemetry_rule_requires_explicit_observations():
    snapshot=copy.deepcopy(CASES[0]['snapshot']);snapshot['operational']=[{'kind':'api_failures','count':6,'source_ids':['synthetic-telemetry'],'source_kind':'synthetic'}]
    result=detect(snapshot,{'methods':[]});assert any(f['rule_id']=='provider.api_failures' for f in result['findings'])
    assert not any(d['rule_id']=='provider.api_failures' for d in result['diagnostics'])


def test_model_timeout_is_a_bounded_operation(monkeypatch):
    import subprocess
    from app.trust_engine.service import model_task
    def timeout(*args,**kwargs):raise subprocess.TimeoutExpired(args[0],1)
    monkeypatch.setattr(subprocess,'run',timeout)
    with pytest.raises(subprocess.TimeoutExpired):model_task('train',{'rows':[],'configuration':{}})


def test_missing_statistical_values_and_long_trend_horizons_do_not_create_anomalies():
    snapshot=copy.deepcopy(CASES[0]['snapshot']);snapshot['targets'][0]['value']=None
    output=detect(snapshot,{'methods':['z_score','trend']})
    assert not output['findings'] and all(r['status']=='NOT_EVALUABLE' for r in output['statistical_results'])
    assert describe([{'id':str(i),'value':None} for i in range(30)],20)['status']=='INSUFFICIENT_BASELINE_DATA'
    snapshot=copy.deepcopy(CASES[0]['snapshot'])
    for i,r in enumerate(snapshot['history']):r['occurred_at']=(datetime(2026,11,10,10,tzinfo=timezone.utc)+timedelta(seconds=i)).isoformat();r['available_at']=r['occurred_at']
    result=detect(snapshot,{'methods':['trend']});assert not result['findings']
    assert result['statistical_results'][0]['status']=='INSUFFICIENT_BASELINE_DATA'


def test_absence_of_reference_conflict_is_not_strong_identifier_evidence():
    record,context=trust_record();record['matching']['candidates'][0]['evidence']['reference_comparison']=[]
    result=evaluate(record,context)
    matching=next(d for d in result['dimensions'] if d['dimension']=='match_confidence')
    assert matching['score']<100 and result['classification']!='HIGH_TRUST'


def test_failed_labelled_model_evaluation_blocks_activation(engine,assessment_world):
    ctx,_,provider,_=assessment_world;training,holdout,end=model_source_data(engine,assessment_world)
    with Session(engine) as db,db.begin():
        model=register_model(db,ctx,ModelRequest(name='synthetic-failed-evaluation',provider_id=provider,currency='USD',event_type='capture'));mid=model.id
        job=train_model(db,ctx,mid,TrainRequest(request_key=uuid4(),version='v1',start=end-timedelta(days=2),end=end));jid=job.id
    assert run_one(engine)
    with Session(engine) as db,db.begin():
        vid=UUID(db.get(m.AssessmentJob,jid).output['version_id'])
        job=evaluate_model(db,ctx,mid,ModelEvaluationRequest(request_key=uuid4(),version_id=vid,labels={holdout[0]:True,holdout[1]:False},label_source='SYNTHETIC adversarial label test, not provider performance',source_kind='synthetic'));eid=job.id
    assert run_one(engine)
    with Session(engine) as db,db.begin():
        job=db.get(m.AssessmentJob,eid);assert job.status=='completed' and not job.output['passed']
        with pytest.raises(InvalidOperation):deploy_model(db,ctx,mid,ActivationRequest(request_key=uuid4(),version_id=vid,comments='Must be blocked by failed evaluation'),'activate')
        assert active_deployment(db,ctx,mid) is None


def test_assessment_snapshot_and_result_budgets_fail_closed(engine,assessment_world,monkeypatch):
    ctx=assessment_world[0];request,_=full_sources(engine,assessment_world)
    monkeypatch.setattr(get_settings(),'assessment_max_snapshot_bytes',1024)
    with Session(engine) as db,db.begin():
        with pytest.raises(InvalidOperation):create_job(db,ctx,request,'trust')
    monkeypatch.setattr(get_settings(),'assessment_max_snapshot_bytes',52428800)
    identifier=submit(engine,ctx,request);monkeypatch.setattr(get_settings(),'assessment_max_results',1)
    assert run_one(engine)
    with Session(engine) as db:
        assert db.get(m.AssessmentJob,identifier).status=='failed'
        assert db.scalar(select(func.count()).select_from(m.TrustEvaluation).where(m.TrustEvaluation.job_id==identifier))==0


def test_tied_populations_do_not_produce_an_activatable_model():
    rows,_=model_samples()
    for i,row in enumerate(rows):row['value']=str(100+i%11)
    with pytest.raises(ValueError,match='INSUFFICIENT_FEATURE_DIVERSITY'):train(rows,{})


def test_distinct_financial_failure_codes_are_not_merged_as_one_anomaly(engine,assessment_world):
    from app.trust_engine.service import persist_findings
    ctx=assessment_world[0];full_sources(engine,assessment_world)
    with Session(engine) as db:
        job=create_job(db,ctx,detection_request(assessment_world),'detect')
        common={'method':'rule','rule_id':'financial.rule','rule_version':'1','category':'amount_integrity','severity':'HIGH','related_ids':[str(uuid4())],'observed':'12','expected':'10','deviation':'2','explanation':'SYNTHETIC independent financial component failures'}
        output={'baselines':[],'findings':[common|{'evidence':{'financial_rule_id':'settlement.components','code':code}} for code in ['FEE_MISMATCH','FEE_TAX_MISMATCH']]}
        assert persist_findings(db,ctx,job,output)==2;db.flush()
        assert db.scalar(select(func.count()).select_from(m.Anomaly).where(m.Anomaly.first_job_id==job.id))==2
        db.rollback()

@pytest.mark.parametrize('kind,rule',[('settlements','settlement.frequency'),('payouts','payout.frequency')])
def test_native_financial_record_frequency_is_detected_without_inventing_canonical_events(kind,rule):
    snapshot=copy.deepcopy(CASES[0]['snapshot']);clock=snapshot['window_start']
    snapshot[kind]=[{'id':'SYNTHETIC-'+str(i),'provider_id':'synthetic-provider','currency':'USD','reference':'SYNTHETIC-ref-'+str(i),'status':'completed','period_end':clock,'initiated_at':clock,'completed_at':clock} for i in range(3)]
    output=detect(snapshot,{'methods':[],'burst_count':2})
    assert any(f['rule_id']==rule for f in output['findings'])
