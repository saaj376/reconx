"""Private investigation execution state; financial truth remains in existing source tables."""
from datetime import datetime
from uuid import UUID
from sqlalchemy import String,Text,Integer,DateTime,UniqueConstraint,CheckConstraint,Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base,Identity,TenantOwned,Updated,scoped,fk,choice


class Investigation(Identity,TenantOwned,Updated,Base):
    __tablename__='investigations'
    actor_id:Mapped[str]=mapped_column(String(255))
    request_key:Mapped[UUID]
    request_hash:Mapped[str]=mapped_column(String(64))
    correlation_id:Mapped[UUID]
    query:Mapped[str]=mapped_column(Text)
    query_hash:Mapped[str]=mapped_column(String(64))
    scope:Mapped[dict]=mapped_column(JSONB)
    workflow_version:Mapped[str]=mapped_column(String(50))
    model_provider:Mapped[str]=mapped_column(String(50))
    model_version:Mapped[str]=mapped_column(String(100))
    status:Mapped[str]=mapped_column(String(30),default='PENDING')
    classification:Mapped[str|None]=mapped_column(String(40))
    review_reason:Mapped[str|None]=mapped_column(String(1000))
    resume_payload:Mapped[dict|None]=mapped_column(JSONB(none_as_null=True))
    resume_history:Mapped[dict]=mapped_column(JSONB,default=dict)
    report:Mapped[dict|None]=mapped_column(JSONB(none_as_null=True))
    error_code:Mapped[str|None]=mapped_column(String(100))
    started_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    completed_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    lease_until:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    execution_owner:Mapped[UUID|None]
    retry_count:Mapped[int]=mapped_column(Integer,default=0)
    elapsed_ms:Mapped[int]=mapped_column(Integer,default=0)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    __table_args__=(*scoped(__tablename__),UniqueConstraint('tenant_id','actor_id','request_key'),
        choice('status',['PENDING','RUNNING','WAITING_FOR_REVIEW','COMPLETED','FAILED','CANCELLED']),
        CheckConstraint('retry_count >= 0 AND elapsed_ms >= 0',name='investigation_counters'),
        Index('ix_investigation_queue','status','lease_until','created_at'))


class InvestigationCall(Identity,TenantOwned,Base):
    __tablename__='investigation_calls'
    investigation_id:Mapped[UUID]
    call_key:Mapped[str]=mapped_column(String(64))
    kind:Mapped[str]=mapped_column(String(20))
    name:Mapped[str]=mapped_column(String(100))
    status:Mapped[str]=mapped_column(String(20),default='RESERVED')
    response:Mapped[dict|None]=mapped_column(JSONB(none_as_null=True))
    usage:Mapped[dict]=mapped_column(JSONB,default=dict)
    reserved_tokens:Mapped[int]=mapped_column(Integer,default=0)
    duration_ms:Mapped[int]=mapped_column(Integer,default=0)
    error_code:Mapped[str|None]=mapped_column(String(100))
    __table_args__=(*scoped(__tablename__),fk('investigations','investigation_id'),UniqueConstraint('tenant_id','investigation_id','call_key'),
        choice('kind',['model','tool','resource']),choice('status',['RESERVED','COMPLETED','FAILED']),
        CheckConstraint('reserved_tokens >= 0 AND duration_ms >= 0',name='investigation_call_budget'))


class InvestigationEvent(Identity,TenantOwned,Base):
    __tablename__='investigation_events'
    investigation_id:Mapped[UUID]
    event_key:Mapped[str]=mapped_column(String(100))
    name:Mapped[str]=mapped_column(String(100))
    details:Mapped[dict]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('investigations','investigation_id'),UniqueConstraint('tenant_id','investigation_id','event_key'))


class InvestigationCheckpoint(Identity,TenantOwned,Base):
    __tablename__='investigation_checkpoints'
    investigation_id:Mapped[UUID]
    checkpoint_id:Mapped[str]=mapped_column(String(100))
    parent_id:Mapped[str|None]=mapped_column(String(100))
    checkpoint:Mapped[dict]=mapped_column(JSONB)
    checkpoint_metadata:Mapped[dict]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('investigations','investigation_id'),
        UniqueConstraint('tenant_id','investigation_id','checkpoint_id'))


class InvestigationWrite(Identity,TenantOwned,Base):
    __tablename__='investigation_writes'
    investigation_id:Mapped[UUID]
    checkpoint_id:Mapped[str]=mapped_column(String(100))
    task_id:Mapped[str]=mapped_column(String(100))
    idx:Mapped[int]=mapped_column(Integer)
    channel:Mapped[str]=mapped_column(String(100))
    value:Mapped[dict]=mapped_column(JSONB)
    __table_args__=(*scoped(__tablename__),fk('investigations','investigation_id'),
        UniqueConstraint('tenant_id','investigation_id','checkpoint_id','task_id','idx'))
