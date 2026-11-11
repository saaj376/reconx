"""Stage 7 versioned assessments and anomaly signals, separate from financial truth."""
from datetime import datetime
from typing import Any
from uuid import UUID
from sqlalchemy import String,Integer,DateTime,UniqueConstraint,CheckConstraint,Index,ForeignKeyConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base,Identity,TenantOwned,scoped,fk,choice

class AssessmentPolicy(Identity,TenantOwned,Base):
    __tablename__='assessment_policies'
    name:Mapped[str]=mapped_column(String(80))
    version:Mapped[str]=mapped_column(String(40))
    kind:Mapped[str]=mapped_column(String(20))
    source:Mapped[str]=mapped_column(String(1000))
    definition:Mapped[dict[str,Any]]=mapped_column(JSONB)
    definition_hash:Mapped[str]=mapped_column(String(64))
    __table_args__=(*scoped(__tablename__),UniqueConstraint('tenant_id','kind','name','version'),choice('kind',['trust','completeness','anomaly']))

class AnomalyModel(Identity,TenantOwned,Base):
    __tablename__='anomaly_models'
    name:Mapped[str]=mapped_column(String(80))
    provider_id:Mapped[UUID]
    currency:Mapped[str]=mapped_column(String(3))
    event_type:Mapped[str]=mapped_column(String(40))
    account_reference:Mapped[str|None]=mapped_column(String(255))
    configuration:Mapped[dict[str,Any]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('providers','provider_id'),UniqueConstraint('tenant_id','name'),CheckConstraint("currency ~ '^[A-Z]{3}$'",name='model_currency'))

class AssessmentJob(Identity,TenantOwned,Base):
    __tablename__='assessment_jobs'
    request_key:Mapped[UUID]
    request_hash:Mapped[str]=mapped_column(String(64))
    kind:Mapped[str]=mapped_column(String(30))
    policy_id:Mapped[UUID|None]
    model_id:Mapped[UUID|None]
    actor_id:Mapped[str]=mapped_column(String(255))
    engine_version:Mapped[str]=mapped_column(String(50))
    snapshot_hash:Mapped[str]=mapped_column(String(64))
    snapshot:Mapped[dict[str,Any]]=mapped_column(JSONB)
    status:Mapped[str]=mapped_column(String(20),default='queued')
    retry_count:Mapped[int]=mapped_column(Integer,default=0)
    next_retry_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    started_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    completed_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    last_error:Mapped[str|None]=mapped_column(String(100))
    statistics:Mapped[dict[str,Any]]=mapped_column(JSONB,default=dict)
    output:Mapped[dict[str,Any]]=mapped_column(JSONB,default=dict)
    __table_args__=(*scoped(__tablename__),fk('assessment_policies','policy_id'),fk('anomaly_models','model_id'),UniqueConstraint('tenant_id','request_key'),
        choice('kind',['trust','quality','detect','train','model_evaluate','predict']),choice('status',['queued','completed','failed']),CheckConstraint('retry_count>=0',name='assessment_retry_count'),Index('ix_assessment_jobs_queue','status','next_retry_at','created_at'))

class TrustEvaluation(Identity,TenantOwned,Base):
    __tablename__='trust_evaluations'
    job_id:Mapped[UUID]
    financial_event_id:Mapped[UUID]
    reconciliation_run_id:Mapped[UUID|None]
    verification_run_id:Mapped[UUID|None]
    previous_evaluation_id:Mapped[UUID|None]
    classification:Mapped[str]=mapped_column(String(30))
    policy_id:Mapped[UUID]
    gates:Mapped[list[str]]=mapped_column(JSONB)
    evaluated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    __table_args__=(*scoped(__tablename__),fk('assessment_jobs','job_id'),fk('financial_events','financial_event_id'),fk('reconciliation_runs','reconciliation_run_id'),fk('financial_verification_runs','verification_run_id'),fk('trust_evaluations','previous_evaluation_id'),fk('assessment_policies','policy_id'),
        UniqueConstraint('tenant_id','job_id','financial_event_id'),choice('classification',['HIGH_TRUST','MODERATE_TRUST','LOW_TRUST','INSUFFICIENT_EVIDENCE','BLOCKED']),Index('ix_trust_entity_history','tenant_id','financial_event_id','evaluated_at'))

class TrustDimensionResult(Identity,TenantOwned,Base):
    __tablename__='trust_dimension_results'
    evaluation_id:Mapped[UUID]
    dimension:Mapped[str]=mapped_column(String(30))
    score:Mapped[int]=mapped_column(Integer)
    status:Mapped[str]=mapped_column(String(30))
    result:Mapped[dict[str,Any]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('trust_evaluations','evaluation_id'),UniqueConstraint('tenant_id','evaluation_id','dimension'),CheckConstraint('score BETWEEN 0 AND 100',name='dimension_score'),choice('dimension',['match_confidence','data_completeness','evidence_quality','data_freshness','financial_integrity']))

class DataQualityResult(Identity,TenantOwned,Base):
    __tablename__='data_quality_results'
    job_id:Mapped[UUID]
    financial_event_id:Mapped[UUID]
    status:Mapped[str]=mapped_column(String(30))
    findings:Mapped[list[dict[str,Any]]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('assessment_jobs','job_id'),fk('financial_events','financial_event_id'),UniqueConstraint('tenant_id','job_id','financial_event_id'),choice('status',['VALID','VALID_WITH_WARNINGS','INCOMPLETE','INVALID','NOT_EVALUABLE']))

class AnomalyBaseline(Identity,TenantOwned,Base):
    __tablename__='anomaly_baselines'
    job_id:Mapped[UUID]
    fingerprint:Mapped[str]=mapped_column(String(64))
    population:Mapped[list[Any]]=mapped_column(JSONB)
    definition:Mapped[dict[str,Any]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('assessment_jobs','job_id'),UniqueConstraint('tenant_id','job_id','fingerprint'))

class Anomaly(Identity,TenantOwned,Base):
    @property
    def deviation(self):
        from sqlalchemy import select
        from sqlalchemy.orm import object_session
        session=object_session(self)
        if session is None:return None
        evidence=session.scalar(select(AnomalyEvidence.evidence).where(AnomalyEvidence.tenant_id==self.tenant_id,AnomalyEvidence.anomaly_id==self.id,AnomalyEvidence.job_id==self.first_job_id))
        return evidence.get('deviation') if evidence else None

    __tablename__='anomalies'
    fingerprint:Mapped[str]=mapped_column(String(64))
    first_job_id:Mapped[UUID]
    method:Mapped[str]=mapped_column(String(30))
    rule_id:Mapped[str]=mapped_column(String(100))
    rule_version:Mapped[str]=mapped_column(String(40))
    category:Mapped[str]=mapped_column(String(60))
    severity:Mapped[str]=mapped_column(String(20))
    related_ids:Mapped[list[str]]=mapped_column(JSONB)
    observed:Mapped[str|None]=mapped_column(String(300))
    expected:Mapped[str|None]=mapped_column(String(300))
    explanation:Mapped[str]=mapped_column(String(2000))
    status:Mapped[str]=mapped_column(String(30),default='NEW')
    __table_args__=(*scoped(__tablename__),fk('assessment_jobs','first_job_id'),UniqueConstraint('tenant_id','fingerprint'),choice('severity',['INFO','LOW','MEDIUM','HIGH','CRITICAL']),choice('status',['NEW','ACKNOWLEDGED','INVESTIGATING','CONFIRMED','FALSE_POSITIVE','RESOLVED','DISMISSED']),Index('ix_anomaly_review_queue','tenant_id','status','severity','category'))

class AnomalyEvidence(Identity,TenantOwned,Base):
    __tablename__='anomaly_evidence'
    anomaly_id:Mapped[UUID]
    job_id:Mapped[UUID]
    baseline_id:Mapped[UUID|None]
    evidence:Mapped[dict[str,Any]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('anomalies','anomaly_id'),fk('assessment_jobs','job_id'),fk('anomaly_baselines','baseline_id'),UniqueConstraint('tenant_id','anomaly_id','job_id'))

class AnomalyReview(Identity,TenantOwned,Base):
    __tablename__='anomaly_reviews'
    anomaly_id:Mapped[UUID]
    request_key:Mapped[UUID]
    actor_id:Mapped[str]=mapped_column(String(255))
    decision_number:Mapped[int]=mapped_column(Integer)
    previous_status:Mapped[str]=mapped_column(String(30))
    status:Mapped[str]=mapped_column(String(30))
    comments:Mapped[str]=mapped_column(String(2000))
    __table_args__=(*scoped(__tablename__),fk('anomalies','anomaly_id'),UniqueConstraint('tenant_id','anomaly_id','request_key'),UniqueConstraint('tenant_id','anomaly_id','decision_number'),choice('status',['ACKNOWLEDGED','INVESTIGATING','CONFIRMED','FALSE_POSITIVE','RESOLVED','DISMISSED']))

class AnomalyModelVersion(Identity,TenantOwned,Base):
    __tablename__='anomaly_model_versions'
    model_id:Mapped[UUID]
    job_id:Mapped[UUID]
    version:Mapped[str]=mapped_column(String(40))
    artifact:Mapped[dict[str,Any]]=mapped_column(JSONB)
    artifact_hash:Mapped[str]=mapped_column(String(64))
    training_metadata:Mapped[dict[str,Any]]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('anomaly_models','model_id'),fk('assessment_jobs','job_id'),UniqueConstraint('tenant_id','model_id','version'),UniqueConstraint('tenant_id','id','model_id'),UniqueConstraint('tenant_id','job_id'))

class AnomalyModelEvaluation(Identity,TenantOwned,Base):
    __tablename__='anomaly_model_evaluations'
    model_id:Mapped[UUID]
    version_id:Mapped[UUID]
    job_id:Mapped[UUID]
    metrics:Mapped[dict[str,Any]]=mapped_column(JSONB)
    label_source:Mapped[str]=mapped_column(String(1000))
    source_kind:Mapped[str]=mapped_column(String(30))
    passed:Mapped[bool]
    __table_args__=(*scoped(__tablename__),fk('anomaly_model_versions','version_id','model_id'),fk('assessment_jobs','job_id'),UniqueConstraint('tenant_id','job_id'))

class AnomalyDeployment(Identity,TenantOwned,Base):
    __tablename__='anomaly_deployments'
    model_id:Mapped[UUID]
    version_id:Mapped[UUID|None]
    request_key:Mapped[UUID]
    sequence_number:Mapped[int]=mapped_column(Integer)
    action:Mapped[str]=mapped_column(String(20))
    actor_id:Mapped[str]=mapped_column(String(255))
    comments:Mapped[str]=mapped_column(String(1000))
    __table_args__=(*scoped(__tablename__),fk('anomaly_models','model_id'),fk('anomaly_model_versions','version_id','model_id'),UniqueConstraint('tenant_id','model_id','request_key'),UniqueConstraint('tenant_id','model_id','sequence_number'),choice('action',['activate','deactivate']),CheckConstraint("(action='activate')=(version_id IS NOT NULL)",name='deployment_active_version'))
