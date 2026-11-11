"""Tenant-scoped assessment operations; no source mutation, money action or fraud verdict."""
from uuid import UUID
from fastapi import APIRouter,Depends,Query
from sqlalchemy import select,func
from sqlalchemy.orm import Session
from app import models as m
from app.api.access import development_context
from app.database.session import get_db
from app.normalization.service import scoped
from app.services.persistence import TenantContext,RecordNotFound
from app.trust_engine import service
from app.trust_engine.contracts import (EvaluationRequest,DetectRequest,ConfigRequest,ReviewRequest,ModelRequest,TrainRequest,ModelEvaluationRequest,ActivationRequest,DIMENSIONS)
from app.trust_engine.quality import catalogue as quality_catalogue
from app.anomaly_detection.engine import catalogue as anomaly_catalogue
from app.schemas.common import Page
from app.schemas.trust import (PolicyView,JobView,JobDetail,EvaluationView,DimensionView,EvaluationDetail,QualityView,AnomalyView,BaselineView,EvidenceView,ReviewView,ModelView,VersionView,ModelEvaluationView,DeploymentView,ModelDetail,RuleView,DimensionDescription,AnomalySummary)
router=APIRouter(tags=['trust and anomalies'],dependencies=[Depends(development_context)])
Context=Depends(development_context);Database=Depends(get_db)

def page(db,ctx,model,view,limit,offset,*clauses,descending=False):
    predicates=[model.tenant_id==ctx.tenant_id,*clauses];order=[model.created_at.desc(),model.id.desc()] if descending else [model.created_at,model.id]
    if model is m.AnomalyReview:order=[model.decision_number]
    if model is m.AnomalyDeployment:order=[model.sequence_number]
    rows=db.scalars(select(model).where(*predicates).order_by(*order).limit(limit).offset(offset)).all()
    return {'items':[view.model_validate(r) for r in rows],'total':db.scalar(select(func.count()).select_from(model).where(*predicates)),'limit':limit,'offset':offset}

@router.post('/assessment-configurations',response_model=PolicyView,status_code=201)
def configuration(data:ConfigRequest,ctx:TenantContext=Context,db:Session=Database):
    row=service.add_policy(db,ctx,data);db.commit();return row

@router.get('/assessment-jobs',response_model=Page[JobView])
def jobs(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),status:str|None=None,kind:str|None=None,ctx:TenantContext=Context,db:Session=Database):
    return page(db,ctx,m.AssessmentJob,JobView,limit,offset,*[getattr(m.AssessmentJob,k)==v for k,v in [('status',status),('kind',kind)] if v is not None])

@router.get('/assessment-jobs/{job_id}',response_model=JobDetail)
def job_detail(job_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    row=scoped(db,ctx,m.AssessmentJob,job_id);return {'job':row,'output':row.output}

@router.post('/trust/evaluate',response_model=JobView,status_code=202)
def evaluate(data:EvaluationRequest,ctx:TenantContext=Context,db:Session=Database):
    row=service.create_job(db,ctx,data,'trust');db.commit();return row

@router.get('/trust/evaluations',response_model=Page[EvaluationView])
def evaluations(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),entity_id:UUID|None=None,classification:str|None=None,policy_id:UUID|None=None,ctx:TenantContext=Context,db:Session=Database):
    clauses=[getattr(m.TrustEvaluation,k)==v for k,v in [('financial_event_id',entity_id),('classification',classification),('policy_id',policy_id)] if v is not None]
    return page(db,ctx,m.TrustEvaluation,EvaluationView,limit,offset,*clauses,descending=True)

@router.get('/trust/evaluations/{evaluation_id}',response_model=EvaluationDetail)
def evaluation_detail(evaluation_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    row=scoped(db,ctx,m.TrustEvaluation,evaluation_id);dimensions=db.scalars(select(m.TrustDimensionResult).where(m.TrustDimensionResult.tenant_id==ctx.tenant_id,m.TrustDimensionResult.evaluation_id==row.id).order_by(m.TrustDimensionResult.dimension)).all()
    previous=dict(db.execute(select(m.TrustDimensionResult.dimension,m.TrustDimensionResult.score).where(m.TrustDimensionResult.tenant_id==ctx.tenant_id,m.TrustDimensionResult.evaluation_id==row.previous_evaluation_id)).all()) if row.previous_evaluation_id else {}
    return {'evaluation':row,'dimensions':dimensions,'previous_dimension_score_changes':{d.dimension:d.score-previous[d.dimension] for d in dimensions if d.dimension in previous}}

@router.get('/trust/entities/{entity_id}',response_model=EvaluationDetail)
def entity(entity_id:UUID,ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.FinancialEvent,entity_id)
    row=db.scalar(select(m.TrustEvaluation).where(m.TrustEvaluation.tenant_id==ctx.tenant_id,m.TrustEvaluation.financial_event_id==entity_id).order_by(m.TrustEvaluation.evaluated_at.desc(),m.TrustEvaluation.created_at.desc(),m.TrustEvaluation.id.desc()).limit(1))
    if not row:raise RecordNotFound()
    return evaluation_detail(row.id,ctx,db)

@router.get('/trust/entities/{entity_id}/history',response_model=Page[EvaluationView])
def history(entity_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.FinancialEvent,entity_id);return page(db,ctx,m.TrustEvaluation,EvaluationView,limit,offset,m.TrustEvaluation.financial_event_id==entity_id,descending=True)

@router.get('/trust/policies',response_model=Page[PolicyView])
def policies(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):return page(db,ctx,m.AssessmentPolicy,PolicyView,limit,offset,m.AssessmentPolicy.kind=='trust')

@router.get('/trust/dimensions',response_model=Page[DimensionDescription])
def dimensions(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0)):
    descriptions=['Stored Stage 5 match evidence, constraints and review without rematching','Versioned mandatory/optional completeness plus Stage 4 findings','Traceable original, normalized, matching, financial and audit evidence; provenance is explicit','Lifecycle-aware reporting timeliness, not event age alone','Actual Stage 6 results and unresolved discrepancies; no recomputation']
    items=[{'dimension':d,'description':explanation} for d,explanation in zip(DIMENSIONS,descriptions)]
    return {'items':items[offset:offset+limit],'total':len(items),'limit':limit,'offset':offset}

@router.post('/data-quality/evaluate',response_model=JobView,status_code=202)
def quality_evaluate(data:EvaluationRequest,ctx:TenantContext=Context,db:Session=Database):
    row=service.create_job(db,ctx,data,'quality');db.commit();return row

@router.get('/data-quality/results',response_model=Page[QualityView])
def quality_results(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),entity_id:UUID|None=None,status:str|None=None,job_id:UUID|None=None,ctx:TenantContext=Context,db:Session=Database):
    return page(db,ctx,m.DataQualityResult,QualityView,limit,offset,*[getattr(m.DataQualityResult,k)==v for k,v in [('financial_event_id',entity_id),('status',status),('job_id',job_id)] if v is not None])

@router.get('/data-quality/profiles',response_model=Page[PolicyView])
def profiles(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):return page(db,ctx,m.AssessmentPolicy,PolicyView,limit,offset,m.AssessmentPolicy.kind=='completeness')

@router.get('/data-quality/rules',response_model=Page[RuleView])
def quality_rules(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0)):
    items=quality_catalogue();return {'items':items[offset:offset+limit],'total':len(items),'limit':limit,'offset':offset}

@router.post('/anomalies/detect',response_model=JobView,status_code=202)
def detect(data:DetectRequest,ctx:TenantContext=Context,db:Session=Database):
    row=service.create_job(db,ctx,data,'detect');db.commit();return row

@router.get('/anomalies/summary',response_model=AnomalySummary)
def anomaly_summary(ctx:TenantContext=Context,db:Session=Database):
    def counts(column):return dict(db.execute(select(column,func.count()).where(m.Anomaly.tenant_id==ctx.tenant_id).group_by(column)).all())
    statuses=counts(m.Anomaly.status)
    return {'total':sum(statuses.values()),'by_status':statuses,'by_method':counts(m.Anomaly.method),'by_severity':counts(m.Anomaly.severity),'false_positive_reviews':db.scalar(select(func.count()).select_from(m.AnomalyReview).where(m.AnomalyReview.tenant_id==ctx.tenant_id,m.AnomalyReview.status=='FALSE_POSITIVE')),'financial_actions_authorized':False}

@router.get('/anomalies/baselines',response_model=Page[BaselineView])
def baselines(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),job_id:UUID|None=None,ctx:TenantContext=Context,db:Session=Database):
    return page(db,ctx,m.AnomalyBaseline,BaselineView,limit,offset,*([m.AnomalyBaseline.job_id==job_id] if job_id else []))

@router.get('/anomalies/rules',response_model=Page[RuleView])
def anomaly_rules(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0)):
    items=anomaly_catalogue();return {'items':items[offset:offset+limit],'total':len(items),'limit':limit,'offset':offset}

@router.get('/anomalies',response_model=Page[AnomalyView])
def anomalies(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),status:str|None=None,severity:str|None=None,method:str|None=None,category:str|None=None,ctx:TenantContext=Context,db:Session=Database):
    return page(db,ctx,m.Anomaly,AnomalyView,limit,offset,*[getattr(m.Anomaly,k)==v for k,v in [('status',status),('severity',severity),('method',method),('category',category)] if v is not None],descending=True)

@router.get('/anomalies/{anomaly_id}',response_model=AnomalyView)
def anomaly(anomaly_id:UUID,ctx:TenantContext=Context,db:Session=Database):return scoped(db,ctx,m.Anomaly,anomaly_id)

@router.get('/anomalies/{anomaly_id}/evidence',response_model=Page[EvidenceView])
def evidence(anomaly_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.Anomaly,anomaly_id);return page(db,ctx,m.AnomalyEvidence,EvidenceView,limit,offset,m.AnomalyEvidence.anomaly_id==anomaly_id)

@router.get('/anomalies/{anomaly_id}/reviews',response_model=Page[ReviewView])
def reviews(anomaly_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.Anomaly,anomaly_id);return page(db,ctx,m.AnomalyReview,ReviewView,limit,offset,m.AnomalyReview.anomaly_id==anomaly_id)

def reviewer(status):
    def action(anomaly_id:UUID,data:ReviewRequest,ctx:TenantContext=Context,db:Session=Database):
        row=service.review(db,ctx,anomaly_id,data,status);db.commit();return row
    return action
for path,status in [('acknowledge','ACKNOWLEDGED'),('investigate','INVESTIGATING'),('confirm','CONFIRMED'),('false-positive','FALSE_POSITIVE'),('resolve','RESOLVED'),('dismiss','DISMISSED')]:
    router.add_api_route('/anomalies/{anomaly_id}/'+path,reviewer(status),methods=['POST'],response_model=ReviewView,name='anomaly_'+path)

@router.post('/anomaly-models',response_model=ModelView,status_code=201)
def register(data:ModelRequest,ctx:TenantContext=Context,db:Session=Database):
    row=service.register_model(db,ctx,data);db.commit();return row

@router.get('/anomaly-models',response_model=Page[ModelView])
def models(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),provider_id:UUID|None=None,currency:str|None=None,ctx:TenantContext=Context,db:Session=Database):
    return page(db,ctx,m.AnomalyModel,ModelView,limit,offset,*[getattr(m.AnomalyModel,k)==v for k,v in [('provider_id',provider_id),('currency',currency)] if v is not None])

@router.get('/anomaly-models/{model_id}',response_model=ModelDetail)
def model_detail(model_id:UUID,ctx:TenantContext=Context,db:Session=Database):return {'model':scoped(db,ctx,m.AnomalyModel,model_id),'active_deployment':service.active_deployment(db,ctx,model_id)}

@router.get('/anomaly-models/{model_id}/versions',response_model=Page[VersionView])
def versions(model_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.AnomalyModel,model_id);return page(db,ctx,m.AnomalyModelVersion,VersionView,limit,offset,m.AnomalyModelVersion.model_id==model_id)

@router.get('/anomaly-models/{model_id}/evaluations',response_model=Page[ModelEvaluationView])
def model_evaluations(model_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.AnomalyModel,model_id);return page(db,ctx,m.AnomalyModelEvaluation,ModelEvaluationView,limit,offset,m.AnomalyModelEvaluation.model_id==model_id)

@router.get('/anomaly-models/{model_id}/deployments',response_model=Page[DeploymentView])
def deployments(model_id:UUID,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),ctx:TenantContext=Context,db:Session=Database):
    scoped(db,ctx,m.AnomalyModel,model_id);return page(db,ctx,m.AnomalyDeployment,DeploymentView,limit,offset,m.AnomalyDeployment.model_id==model_id)

@router.post('/anomaly-models/{model_id}/train',response_model=JobView,status_code=202)
def train(model_id:UUID,data:TrainRequest,ctx:TenantContext=Context,db:Session=Database):
    row=service.train_model(db,ctx,model_id,data);db.commit();return row

@router.post('/anomaly-models/{model_id}/evaluate',response_model=JobView,status_code=202)
def evaluate_model(model_id:UUID,data:ModelEvaluationRequest,ctx:TenantContext=Context,db:Session=Database):
    row=service.evaluate_model(db,ctx,model_id,data);db.commit();return row

@router.post('/anomaly-models/{model_id}/activate',response_model=DeploymentView)
def activate(model_id:UUID,data:ActivationRequest,ctx:TenantContext=Context,db:Session=Database):
    row=service.deploy_model(db,ctx,model_id,data,'activate');db.commit();return row

@router.post('/anomaly-models/{model_id}/deactivate',response_model=DeploymentView)
def deactivate(model_id:UUID,data:ActivationRequest,ctx:TenantContext=Context,db:Session=Database):
    row=service.deploy_model(db,ctx,model_id,data,'deactivate');db.commit();return row
