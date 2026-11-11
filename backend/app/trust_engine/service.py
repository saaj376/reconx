"""Tenant-scoped immutable configuration, durable jobs, reviews and model lifecycle."""
from datetime import datetime,timezone
from decimal import Decimal,localcontext
from uuid import uuid4,UUID
from sqlalchemy import select,func
from app import models as m
from app.core.config import get_settings
from app.ingestion.payloads import fingerprint,canonical
from app.ingestion.service import CapacityExceeded
from app.normalization.service import scoped
from app.reconciliation.service import lock_tenant,audit
from app.services.persistence import InvalidOperation,TenantContext
from app.trust_engine.contracts import (ENGINE_VERSION,TrustPolicy,CompletenessProfile,AnomalyPolicy,ConfigRequest)
from app.trust_engine.snapshots import evaluation_snapshot,detection_snapshot,pinned_time,bounded,events,uid
from app.trust_engine.engine import evaluate as trust_evaluate
from app.trust_engine.quality import assess
from app.anomaly_detection.engine import detect
from app.anomaly_detection.statistics import population

CONFIGS={'trust':TrustPolicy,'completeness':CompletenessProfile,'anomaly':AnomalyPolicy}

def add_policy(db,ctx,data):
    lock_tenant(db,ctx.tenant_id)
    try:definition=CONFIGS[data.kind].model_validate(data.definition).model_dump(mode='json')
    except ValueError as exc:raise InvalidOperation('Invalid versioned assessment configuration') from exc
    if data.kind=='completeness' and definition.get('provider_id'):scoped(db,ctx,m.Provider,uid(definition['provider_id']))
    digest=fingerprint({'definition':definition,'source':data.source})
    old=db.scalar(select(m.AssessmentPolicy).where(m.AssessmentPolicy.tenant_id==ctx.tenant_id,m.AssessmentPolicy.kind==data.kind,m.AssessmentPolicy.name==data.name,m.AssessmentPolicy.version==data.version))
    if old:
        if old.definition_hash!=digest:raise InvalidOperation('Assessment configuration changed without a new version')
        return old
    row=m.AssessmentPolicy(id=uuid4(),tenant_id=ctx.tenant_id,name=data.name,version=data.version,kind=data.kind,source=data.source,definition=definition,definition_hash=digest)
    db.add(row);db.flush();audit(db,ctx,'assessment.policy_created','assessment_policies',row.id,{'kind':data.kind,'version':data.version,'definition_hash':digest});return row

def policy_for(db,ctx,identifier,kind):
    if identifier:
        row=scoped(db,ctx,m.AssessmentPolicy,identifier)
        if row.kind!=kind:raise InvalidOperation('Assessment policy kind does not match operation')
        return row
    return add_policy(db,ctx,ConfigRequest(name='reconx-'+kind,version='v1',kind=kind,source='ReconX documented evidence predicates and synthetic anomaly thresholds; not a provider contract',definition={}))

def existing(db,ctx,request,kind):
    lock_tenant(db,ctx.tenant_id);digest=fingerprint({'kind':kind,'request':request.model_dump(mode='json')})
    row=db.scalar(select(m.AssessmentJob).where(m.AssessmentJob.tenant_id==ctx.tenant_id,m.AssessmentJob.request_key==request.request_key))
    if row and row.request_hash!=digest:raise InvalidOperation('Assessment request key reused with different parameters')
    return row,digest

def create_job(db,ctx,request,kind):
    old,digest=existing(db,ctx,request,kind)
    if old:return old
    if db.scalar(select(func.count()).select_from(m.AssessmentJob).where(m.AssessmentJob.status=='queued'))>=get_settings().assessment_max_pending:raise CapacityExceeded()
    policy=policy_for(db,ctx,request.policy_id,'anomaly' if kind in ['detect','predict'] else 'trust')
    snapshot=evaluation_snapshot(db,ctx,request) if kind in ['trust','quality'] else detection_snapshot(db,ctx,request)
    snapshot['policy']=policy.definition;snapshot['policy_version']=policy.version;snapshot['policy_hash']=policy.definition_hash
    if kind in ['trust','quality']:
        profiles=[]
        for identifier in request.profile_ids:
            profile=policy_for(db,ctx,identifier,'completeness');profiles.append(profile.definition|{'profile_id':str(profile.id),'profile_version':profile.version})
        # Metadata is carried separately; strict profile contracts receive only their actual fields.
        snapshot['profile_refs']=[{'id':p.pop('profile_id'),'version':p.pop('profile_version')} for p in profiles];snapshot['profiles']=profiles
    model_id=None
    if kind in ['detect','predict'] and request.model_version_id:
        version=scoped(db,ctx,m.AnomalyModelVersion,request.model_version_id);model=scoped(db,ctx,m.AnomalyModel,version.model_id)
        if model.provider_id not in request.provider_ids:raise InvalidOperation('Model provider is outside the selected scope')
        deployment=active_deployment(db,ctx,model.id)
        if not deployment or deployment.version_id!=version.id:raise InvalidOperation('Only an explicitly active model version can run predictions')
        if version.created_at>pinned_time(request.as_of) or deployment.created_at>pinned_time(request.as_of):raise InvalidOperation('Model was unavailable at the requested as-of time')
        snapshot['model']={'id':str(model.id),'version_id':str(version.id),'artifact_hash':version.artifact_hash,'artifact':version.artifact};model_id=model.id
    return persist_job(db,ctx,request.request_key,digest,kind,snapshot,policy.id,model_id)

def persist_job(db,ctx,key,digest,kind,snapshot,policy_id=None,model_id=None):
    if db.scalar(select(func.count()).select_from(m.AssessmentJob).where(m.AssessmentJob.status=='queued'))>=get_settings().assessment_max_pending:raise CapacityExceeded()
    if len(canonical(snapshot).encode('utf-8'))>get_settings().assessment_max_snapshot_bytes:raise InvalidOperation('Assessment snapshot exceeds configured byte budget; narrow the scope')
    row=m.AssessmentJob(id=uuid4(),tenant_id=ctx.tenant_id,request_key=key,request_hash=digest,kind=kind,policy_id=policy_id,model_id=model_id,actor_id=ctx.actor_id,engine_version=ENGINE_VERSION,snapshot_hash=fingerprint(snapshot),snapshot=snapshot)
    db.add(row);db.flush();audit(db,ctx,'assessment.queued','assessment_jobs',row.id,{'kind':kind,'snapshot_hash':row.snapshot_hash});return row

def register_model(db,ctx,data):
    lock_tenant(db,ctx.tenant_id);scoped(db,ctx,m.Provider,data.provider_id)
    from app.normalization.currency_normalizer import EXPONENTS
    from app.models.enums import EventType
    if data.currency not in EXPONENTS or data.event_type not in list(EventType):raise InvalidOperation('Unsupported model population currency/event type')
    if data.account_reference is not None:raise InvalidOperation('Canonical sources currently lack an explicit account field; no account identity is inferred from transaction references')
    old=db.scalar(select(m.AnomalyModel).where(m.AnomalyModel.tenant_id==ctx.tenant_id,m.AnomalyModel.name==data.name));definition=data.model_dump(mode='json')
    if old:
        if str(old.provider_id)!=str(data.provider_id) or old.currency!=data.currency or old.event_type!=data.event_type or old.account_reference!=data.account_reference or old.configuration!=definition['configuration']:raise InvalidOperation('Model registration is immutable; register a new model')
        return old
    row=m.AnomalyModel(id=uuid4(),tenant_id=ctx.tenant_id,**{**data.model_dump(exclude={'configuration'}),'configuration':data.configuration.model_dump(mode='json')});db.add(row);db.flush()
    audit(db,ctx,'anomaly.model_registered','anomaly_models',row.id,definition);return row

def model_rows(db,ctx,model,rows,as_of):
    selected=events(db,ctx,rows,as_of);output=[];seen=set()
    for e in reversed(selected):
        if e['raw_event_id'] in seen:continue
        seen.add(e['raw_event_id'])
        if e.get('amount_minor') is None or e['validation_status']!='valid':continue
        if e['provider_id']!=str(model.provider_id) or e['currency']!=model.currency or e['event_type']!=model.event_type:raise InvalidOperation('Model source records must share the registered population')
        output.append({'id':e['id'],'tenant_id':str(ctx.tenant_id),'provider_id':str(model.provider_id),'currency':model.currency,'event_type':model.event_type,'account_reference':model.account_reference,
            'metric':'amount','value':str(e['amount_minor']),'occurred_at':e['occurred_at'],'available_at':e['ingested_at']})
    return sorted(output,key=lambda e:(e['occurred_at'],e['id']))

def train_model(db,ctx,model_id,request):
    old,digest=existing(db,ctx,request,'train:'+str(model_id))
    if old:return old
    model=scoped(db,ctx,m.AnomalyModel,model_id);as_of=pinned_time(request.as_of)
    if request.end>as_of:raise InvalidOperation('Training end cannot be in the future')
    if db.scalar(select(m.AnomalyModelVersion.id).where(m.AnomalyModelVersion.tenant_id==ctx.tenant_id,m.AnomalyModelVersion.model_id==model.id,m.AnomalyModelVersion.version==request.version)):raise InvalidOperation('Model version already exists')
    pending=db.scalars(select(m.AssessmentJob).where(m.AssessmentJob.tenant_id==ctx.tenant_id,m.AssessmentJob.model_id==model.id,m.AssessmentJob.kind=='train',m.AssessmentJob.status=='queued')).all()
    if any(j.snapshot.get('version')==request.version for j in pending):raise InvalidOperation('Model version is already queued')
    rows=bounded(db,select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==ctx.tenant_id,m.FinancialEvent.provider_id==model.provider_id,m.FinancialEvent.currency==model.currency,m.FinancialEvent.event_type==model.event_type,m.FinancialEvent.occurred_at>=request.start,m.FinancialEvent.occurred_at<request.end,m.FinancialEvent.ingested_at<=as_of).order_by(m.FinancialEvent.created_at,m.FinancialEvent.id))
    snapshot={'tenant_id':str(ctx.tenant_id),'as_of':as_of.isoformat(),'version':request.version,'configuration':model.configuration,'rows':model_rows(db,ctx,model,rows,as_of),'training_start':request.start.isoformat(),'training_end':request.end.isoformat()}
    return persist_job(db,ctx,request.request_key,digest,'train',snapshot,model_id=model.id)

def evaluate_model(db,ctx,model_id,request):
    old,digest=existing(db,ctx,request,'model_evaluate:'+str(model_id))
    if old:return old
    model=scoped(db,ctx,m.AnomalyModel,model_id);version=scoped(db,ctx,m.AnomalyModelVersion,request.version_id)
    if version.model_id!=model.id:raise InvalidOperation('Model version does not belong to selected model')
    as_of=pinned_time(request.as_of)
    if version.created_at>as_of:raise InvalidOperation('Model version was unavailable at requested time')
    if set(request.labels.values())!={True,False}:raise InvalidOperation('Evaluation requires labelled normal and anomalous holdout observations')
    rows=bounded(db,select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==ctx.tenant_id,m.FinancialEvent.id.in_(request.labels),m.FinancialEvent.ingested_at<=as_of))
    if len(rows)!=len(request.labels):raise InvalidOperation('Evaluation records are unavailable in tenant/as-of scope')
    sample=model_rows(db,ctx,model,rows,as_of)
    training_ids=set(version.artifact['training_ids']);end=datetime.fromisoformat(version.training_metadata['training_end'])
    if len(sample)!=len(rows) or any(r['id'] in training_ids or datetime.fromisoformat(r['occurred_at'])<end for r in sample):raise InvalidOperation('Evaluation must use valid holdout data after the training window')
    snapshot={'tenant_id':str(ctx.tenant_id),'as_of':as_of.isoformat(),'version_id':str(version.id),'artifact':version.artifact,'artifact_hash':version.artifact_hash,'rows':sample,'labels':{str(k):v for k,v in request.labels.items()},'label_source':request.label_source,'source_kind':request.source_kind,'configuration':model.configuration}
    return persist_job(db,ctx,request.request_key,digest,'model_evaluate',snapshot,model_id=model.id)

def active_deployment(db,ctx,model_id):
    row=db.scalar(select(m.AnomalyDeployment).where(m.AnomalyDeployment.tenant_id==ctx.tenant_id,m.AnomalyDeployment.model_id==model_id).order_by(m.AnomalyDeployment.sequence_number.desc()).limit(1))
    return row if row and row.action=='activate' else None

def deploy_model(db,ctx,model_id,data,action):
    lock_tenant(db,ctx.tenant_id);model=scoped(db,ctx,m.AnomalyModel,model_id)
    old=db.scalar(select(m.AnomalyDeployment).where(m.AnomalyDeployment.tenant_id==ctx.tenant_id,m.AnomalyDeployment.model_id==model.id,m.AnomalyDeployment.request_key==data.request_key))
    if old:
        if old.action!=action or old.version_id!=data.version_id or old.comments!=data.comments:raise InvalidOperation('Deployment key reused with different decision')
        return old
    if action=='activate':
        if not data.version_id:raise InvalidOperation('Activation requires an explicit version')
        version=scoped(db,ctx,m.AnomalyModelVersion,data.version_id)
        if version.model_id!=model.id:raise InvalidOperation('Model version does not belong to model')
        evaluation=db.scalar(select(m.AnomalyModelEvaluation).where(m.AnomalyModelEvaluation.tenant_id==ctx.tenant_id,m.AnomalyModelEvaluation.version_id==version.id).order_by(m.AnomalyModelEvaluation.created_at.desc()).limit(1))
        if not evaluation or not evaluation.passed:raise InvalidOperation('Latest labelled holdout evaluation must pass configured release thresholds')
    elif data.version_id is not None:raise InvalidOperation('Deactivation does not select a model version')
    sequence=(db.scalar(select(func.max(m.AnomalyDeployment.sequence_number)).where(m.AnomalyDeployment.tenant_id==ctx.tenant_id,m.AnomalyDeployment.model_id==model.id)) or 0)+1
    row=m.AnomalyDeployment(id=uuid4(),tenant_id=ctx.tenant_id,sequence_number=sequence,model_id=model.id,version_id=data.version_id,request_key=data.request_key,action=action,actor_id=ctx.actor_id,comments=data.comments)
    db.add(row);db.flush();audit(db,ctx,'anomaly.model_'+action,'anomaly_models',model.id,{'deployment_id':str(row.id),'version_id':str(data.version_id) if data.version_id else None});return row

TRANSITIONS={'NEW':{'ACKNOWLEDGED','INVESTIGATING','CONFIRMED','FALSE_POSITIVE','DISMISSED'},'ACKNOWLEDGED':{'INVESTIGATING','CONFIRMED','FALSE_POSITIVE','DISMISSED'},'INVESTIGATING':{'CONFIRMED','FALSE_POSITIVE','RESOLVED','DISMISSED'},'CONFIRMED':{'INVESTIGATING','RESOLVED','FALSE_POSITIVE'},'FALSE_POSITIVE':{'INVESTIGATING'},'RESOLVED':{'INVESTIGATING'},'DISMISSED':{'INVESTIGATING'}}
def review(db,ctx,anomaly_id,data,status):
    lock_tenant(db,ctx.tenant_id);row=scoped(db,ctx,m.Anomaly,anomaly_id)
    old=db.scalar(select(m.AnomalyReview).where(m.AnomalyReview.tenant_id==ctx.tenant_id,m.AnomalyReview.anomaly_id==row.id,m.AnomalyReview.request_key==data.request_key))
    if old:
        if old.status!=status or old.comments!=data.comments:raise InvalidOperation('Review key reused with different decision')
        return old
    if status not in TRANSITIONS.get(row.status,set()):raise InvalidOperation('Invalid anomaly review transition')
    number=(db.scalar(select(func.max(m.AnomalyReview.decision_number)).where(m.AnomalyReview.tenant_id==ctx.tenant_id,m.AnomalyReview.anomaly_id==row.id)) or 0)+1
    result=m.AnomalyReview(id=uuid4(),tenant_id=ctx.tenant_id,decision_number=number,anomaly_id=row.id,request_key=data.request_key,actor_id=ctx.actor_id,previous_status=row.status,status=status,comments=data.comments)
    db.add(result);db.flush();row.status=status;db.flush();audit(db,ctx,'anomaly.reviewed','anomalies',row.id,{'review_id':str(result.id),'status':status});return result


def model_task(operation,snapshot,rows=None):
    import subprocess,sys,os,json
    payload={'operation':operation,'rows':rows if rows is not None else snapshot['rows']}
    if operation=='train':payload['configuration']=snapshot['configuration']
    else:payload['artifact']=snapshot['artifact']
    environment=os.environ|{'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'1'}
    result=subprocess.run([sys.executable,'-m','app.anomaly_detection.model_worker'],input=canonical(payload),text=True,capture_output=True,
        timeout=get_settings().assessment_model_timeout_seconds,env=environment)
    if result.returncode:raise InvalidOperation('Model execution failed validation or lacked a usable baseline; inspect the pinned source population')
    return json.loads(result.stdout)

def persist_findings(db,ctx,job,output):
    baseline_rows={}
    for baseline in output.get('baselines',[]):
        digest=fingerprint(baseline);row=m.AnomalyBaseline(id=uuid4(),tenant_id=ctx.tenant_id,job_id=job.id,fingerprint=digest,population=baseline['population'],definition=baseline);db.add(row)
        baseline_rows[tuple(baseline['population'])+(tuple(baseline['season']) if baseline.get('season') else None,)]=row
    db.flush();count=0
    for finding in output['findings']:
        key=fingerprint({k:finding.get(k) for k in ['method','rule_id','rule_version','category','related_ids','observed','expected']}|{'policy_hash':job.snapshot.get('policy_hash'),'model_version':job.snapshot.get('model',{}).get('version_id'),'source_rule':finding.get('evidence',{}).get('financial_rule_id'),'source_code':finding.get('evidence',{}).get('code'),'source_component':finding.get('evidence',{}).get('financial_component')})
        anomaly=db.scalar(select(m.Anomaly).where(m.Anomaly.tenant_id==ctx.tenant_id,m.Anomaly.fingerprint==key))
        if anomaly is None:
            anomaly=m.Anomaly(id=uuid4(),tenant_id=ctx.tenant_id,fingerprint=key,first_job_id=job.id,**{k:finding[k] for k in ['method','rule_id','rule_version','category','severity','related_ids','observed','expected','explanation']})
            db.add(anomaly);db.flush();count+=1
        old=db.scalar(select(m.AnomalyEvidence.id).where(m.AnomalyEvidence.tenant_id==ctx.tenant_id,m.AnomalyEvidence.anomaly_id==anomaly.id,m.AnomalyEvidence.job_id==job.id))
        if old:continue
        evidence=finding.get('evidence',{});baseline_key=evidence.get('baseline_key');base=baseline_rows.get(tuple(baseline_key[:-1])+(tuple(baseline_key[-1]) if baseline_key[-1] else None,)) if baseline_key else None
        db.add(m.AnomalyEvidence(id=uuid4(),tenant_id=ctx.tenant_id,anomaly_id=anomaly.id,job_id=job.id,baseline_id=base.id if base else None,evidence=finding|{'source_snapshot_hash':job.snapshot_hash,'detected_as_of':job.snapshot['as_of']}))
    return count

def execute(db,job,hook=None):
    if job.status!='queued':return
    if job.engine_version!=ENGINE_VERSION or fingerprint(job.snapshot)!=job.snapshot_hash:raise InvalidOperation('Pinned assessment engine or snapshot changed')
    ctx=TenantContext(job.tenant_id,'assessment-worker');snapshot=job.snapshot;started=datetime.now(timezone.utc);job.started_at=job.started_at or started;output={};stats={}
    if job.policy_id:
        policy=scoped(db,ctx,m.AssessmentPolicy,job.policy_id)
        if policy.definition_hash!=snapshot['policy_hash'] or policy.definition!=snapshot['policy']:raise InvalidOperation('Pinned assessment policy is inconsistent')
    if job.kind in ['trust','quality']:
        output={'evaluations':[]};profile_data=snapshot.get('profiles',[]);result_count=0
        for record in snapshot['events']:
            result=trust_evaluate(record,snapshot,snapshot['policy'],profile_data) if job.kind=='trust' else {'entity_id':record['id'],'quality':assess(record,profile_data,record.get('financial',{}).get('checks',[]))}
            quality=result['quality'];result_count+=len(quality['findings'])+sum(1+len(d['rules_applied']) for d in result.get('dimensions',[]))
            if result_count>get_settings().assessment_max_results:raise InvalidOperation('Assessment result budget exceeded; narrow the scope')
            for finding in quality['findings']:finding['evidence']['completeness_profile_versions']=snapshot.get('profile_refs',[])
            db.add(m.DataQualityResult(id=uuid4(),tenant_id=job.tenant_id,job_id=job.id,financial_event_id=uid(record['id']),status=quality['status'],findings=quality['findings']))
            if job.kind=='trust':
                previous=db.scalar(select(m.TrustEvaluation).where(m.TrustEvaluation.tenant_id==job.tenant_id,m.TrustEvaluation.financial_event_id==uid(record['id'])).order_by(m.TrustEvaluation.created_at.desc(),m.TrustEvaluation.id.desc()).limit(1))
                evaluation=m.TrustEvaluation(id=uuid4(),tenant_id=job.tenant_id,job_id=job.id,financial_event_id=uid(record['id']),reconciliation_run_id=uid(record['matching']['run_id']) if record.get('matching') else None,
                    verification_run_id=uid(record['financial']['id']) if record.get('financial') else None,previous_evaluation_id=previous.id if previous else None,classification=result['classification'],policy_id=job.policy_id,gates=result['gates'],evaluated_at=datetime.fromisoformat(snapshot['as_of']))
                db.add(evaluation);db.flush()
                for dimension in result['dimensions']:db.add(m.TrustDimensionResult(id=uuid4(),tenant_id=job.tenant_id,evaluation_id=evaluation.id,dimension=dimension['dimension'],score=dimension['score'],status=dimension['status'],result=dimension))
                result['evaluation_id']=str(evaluation.id)
            output['evaluations'].append(result)
        stats={'records_examined':len(snapshot['events']),'quality_checks':sum(len(r['quality']['findings']) for r in output['evaluations'])}
    elif job.kind in ['detect','predict']:
        output=detect(snapshot,snapshot['policy'])
        if snapshot.get('model'):
            model=snapshot['model'];artifact=model['artifact']
            if fingerprint(artifact)!=model['artifact_hash']:raise InvalidOperation('Pinned model artifact changed')
            rows=[r for r in snapshot['targets'] if list(population(r))==artifact['population']]
            if any(datetime.fromisoformat(r['occurred_at'])<=datetime.fromisoformat(artifact['training_end']) for r in rows):raise InvalidOperation('Model prediction targets must be after training observations')
            # Metric IDs differ from canonical training IDs; compare source IDs as well.
            training_ids=set(artifact['training_ids'])
            if any(r.get('source_id') in training_ids for r in rows):raise InvalidOperation('Prediction targets overlap model training sources')
            predictions=model_task('predict',{'artifact':artifact},rows);output['predictions']=predictions;rows_by_id={r['id']:r for r in rows}
            for p in predictions:
                if p['anomalous']:
                    row=rows_by_id[p['record_id']]
                    with localcontext() as context:
                        context.prec=80;deviation=str(Decimal(p['observed'])-Decimal(p['training_scale']))
                    output['findings'].append({'method':'isolation_forest','rule_id':'isolation_forest','rule_version':str(model['version_id']),'category':'amount','severity':'MEDIUM','related_ids':[row.get('source_id',row['id'])],
                        'observed':p['observed'],'expected':p['training_scale'],'deviation':deviation,'explanation':p['explanation'],'evidence':p|{'version_id':model['version_id']},'confidence':{'interpretation':'Statistical isolation score, never fraud probability'},'review_status':'NEW'})
        if len(output['findings'])+len(output['statistical_results'])>get_settings().assessment_max_results:raise InvalidOperation('Assessment result budget exceeded; narrow the scope')
        new=persist_findings(db,ctx,job,output);stats={'records_examined':len(snapshot['events']),'anomaly_occurrences':len(output['findings']),'new_anomalies':new,'statistical_results':len(output['statistical_results']),'baselines':len(output['baselines'])}
    elif job.kind=='train':
        artifact=model_task('train',snapshot);version=m.AnomalyModelVersion(id=uuid4(),tenant_id=job.tenant_id,model_id=job.model_id,job_id=job.id,version=snapshot['version'],artifact=artifact,artifact_hash=fingerprint(artifact),training_metadata={k:snapshot[k] for k in ['training_start','training_end','as_of']}|{'source_hash':fingerprint(snapshot['rows']),'training_count':len(snapshot['rows']),'configuration':snapshot['configuration']})
        db.add(version);db.flush();output={'version_id':str(version.id),'artifact_hash':version.artifact_hash,'activated':False};stats={'training_records':len(snapshot['rows'])}
    elif job.kind=='model_evaluate':
        from app.anomaly_detection.models import metrics
        if fingerprint(snapshot['artifact'])!=snapshot['artifact_hash']:raise InvalidOperation('Pinned model artifact hash mismatch')
        predictions=model_task('predict',snapshot);measure=metrics(predictions,snapshot['labels']);config=snapshot['configuration']
        passed=all(measure[k] is not None and (Decimal(measure[k])<=Decimal(config['max_false_positive_rate']) if k=='false_positive_rate' else Decimal(measure[k])>=Decimal(config['min_'+k])) for k in ['precision','recall','false_positive_rate'])
        db.add(m.AnomalyModelEvaluation(id=uuid4(),tenant_id=job.tenant_id,model_id=job.model_id,version_id=uid(snapshot['version_id']),job_id=job.id,metrics=measure,label_source=snapshot['label_source'],source_kind=snapshot['source_kind'],passed=passed));output={'metrics':measure,'predictions':predictions,'passed':passed};stats={'evaluated_records':len(predictions)}
    else:raise InvalidOperation('Unsupported assessment job kind')
    job.status='completed';job.completed_at=datetime.now(timezone.utc);job.last_error=None;job.statistics=stats|{'execution_milliseconds':str(Decimal(str((job.completed_at-started).total_seconds()))*1000)};job.output=output
    audit(db,ctx,'assessment.completed','assessment_jobs',job.id,{'kind':job.kind,'output_hash':fingerprint(output),'statistics':job.statistics});db.flush()
    if hook:hook(job)
