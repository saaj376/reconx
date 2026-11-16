"""Investigation-only persistence. This module does not read canonical financial tables."""
from datetime import datetime,timezone,timedelta
from hashlib import sha256
import re
from uuid import UUID,uuid4
from sqlalchemy import select,func,text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from app import models as m
from app.ingestion.payloads import fingerprint
from app.services.persistence import RecordNotFound,InvalidOperation
from app.reconciliation.service import audit
from app.ai_investigator.configuration import WORKFLOW_VERSION


def now():return datetime.now(timezone.utc)


def redact_query(query):
    query=re.sub(r'(?i)(?:bearer\s+|sk-)[A-Za-z0-9_.-]+','[REDACTED]',query)
    query=re.sub(r'(?i)(api[_ -]?key|client[_ -]?secret|password)\s*[:=]\s*\S+',r'\1=[REDACTED]',query)
    query=re.sub(r'[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}','[REDACTED_EMAIL]',query)
    return ' '.join(query.split())


def owned(db,ctx,identifier,*,lock=False):
    stmt=select(m.Investigation).where(m.Investigation.id==identifier,m.Investigation.tenant_id==ctx.tenant_id,m.Investigation.actor_id==ctx.actor_id)
    row=db.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:raise RecordNotFound()
    if row.expires_at<=now():raise InvalidOperation('Investigation retention period expired')
    return row


def create(db,ctx,data,settings):
    if not settings.enabled:raise InvalidOperation('AI Investigator is disabled')
    db.execute(text('SELECT pg_advisory_xact_lock(73921010)'))
    digest=fingerprint(data.model_dump(mode='json'))
    old=db.scalar(select(m.Investigation).where(m.Investigation.tenant_id==ctx.tenant_id,m.Investigation.actor_id==ctx.actor_id,m.Investigation.request_key==data.request_key))
    if old:
        if old.request_hash!=digest:raise InvalidOperation('Investigation request key has different parameters')
        return old
    if db.scalar(select(func.count()).select_from(m.Investigation).where(m.Investigation.status.in_(['PENDING','RUNNING'])))>=settings.max_pending:
        raise InvalidOperation('Investigation queue budget reached')
    recent=db.scalar(select(func.count()).select_from(m.Investigation).where(m.Investigation.tenant_id==ctx.tenant_id,
        m.Investigation.actor_id==ctx.actor_id,m.Investigation.created_at>=now()-timedelta(hours=1)))
    if recent>=settings.requests_per_hour:raise InvalidOperation('Investigation rate limit reached')
    row=m.Investigation(id=uuid4(),tenant_id=ctx.tenant_id,actor_id=ctx.actor_id,request_key=data.request_key,request_hash=digest,
        correlation_id=uuid4(),query=redact_query(data.query),query_hash=sha256(data.query.encode()).hexdigest(),scope=data.scope.model_dump(mode='json'),
        workflow_version=WORKFLOW_VERSION,model_provider=settings.llm_provider,model_version=settings.llm_model or 'unconfigured',expires_at=now()+timedelta(days=settings.retention_days))
    db.add(row);db.flush();audit(db,ctx,'investigator.queued','investigations',row.id,{'request_id':str(row.correlation_id),'workflow_version':WORKFLOW_VERSION})
    return row


class InvestigationStopped(Exception):pass


class Repository:
    def __init__(self,engine,ctx,identifier,owner=None):self.engine=engine;self.ctx=ctx;self.identifier=identifier;self.owner=owner
    def job(self,db,lock=False):
        row=owned(db,self.ctx,self.identifier,lock=lock)
        if row.status=='CANCELLED' or self.owner is not None and row.execution_owner!=self.owner:raise InvestigationStopped('Investigation stopped or superseded')
        return row
    def event(self,key,name,details):
        with Session(self.engine) as db,db.begin():
            row=self.job(db)
            result=db.execute(insert(m.InvestigationEvent).values(id=uuid4(),tenant_id=self.ctx.tenant_id,investigation_id=self.identifier,
                event_key=key,name=name,details=details).on_conflict_do_nothing(index_elements=['tenant_id','investigation_id','event_key']).returning(m.InvestigationEvent.id)).scalar_one_or_none()
            if result:audit(db,self.ctx,'investigator.node','investigations',row.id,{'node':name,'event_id':str(result),'request_id':str(row.correlation_id)})
    def heartbeat(self,seconds):
        with Session(self.engine) as db,db.begin():
            row=self.job(db,lock=True)
            row.lease_until=now()+timedelta(seconds=seconds)
    def call(self,key):
        with Session(self.engine) as db:
            self.job(db)
            return db.scalar(select(m.InvestigationCall).where(m.InvestigationCall.tenant_id==self.ctx.tenant_id,m.InvestigationCall.investigation_id==self.identifier,m.InvestigationCall.call_key==key))
    def reserve(self,key,kind,name,settings,reserved_tokens=0):
        with Session(self.engine) as db,db.begin():
            self.job(db,lock=True)
            old=db.scalar(select(m.InvestigationCall).where(m.InvestigationCall.tenant_id==self.ctx.tenant_id,m.InvestigationCall.investigation_id==self.identifier,m.InvestigationCall.call_key==key))
            if old:return old
            calls=list(db.scalars(select(m.InvestigationCall).where(m.InvestigationCall.tenant_id==self.ctx.tenant_id,m.InvestigationCall.investigation_id==self.identifier)))
            count=sum(c.kind=='model' for c in calls) if kind=='model' else sum(c.kind!='model' for c in calls)
            if count>=(settings.max_model_calls if kind=='model' else settings.max_tool_calls):raise InvalidOperation('Investigation call budget exceeded')
            if sum(c.reserved_tokens for c in calls)+reserved_tokens>settings.token_budget:raise InvalidOperation('Investigation token budget exceeded')
            row=m.InvestigationCall(id=uuid4(),tenant_id=self.ctx.tenant_id,investigation_id=self.identifier,call_key=key,kind=kind,name=name,reserved_tokens=reserved_tokens)
            db.add(row);db.flush();db.expunge(row);return row
    def complete(self,key,*,response=None,usage=None,duration_ms=0,error=None):
        with Session(self.engine) as db,db.begin():
            self.job(db,lock=True)
            row=db.scalar(select(m.InvestigationCall).where(m.InvestigationCall.tenant_id==self.ctx.tenant_id,m.InvestigationCall.investigation_id==self.identifier,m.InvestigationCall.call_key==key).with_for_update())
            if row.status!='RESERVED':return
            row.status='FAILED' if error else 'COMPLETED';row.response=response;row.usage=usage or {};row.duration_ms=int(duration_ms);row.error_code=error
    def estimated_cost(self):
        from decimal import Decimal
        with Session(self.engine) as db:
            self.job(db)
            calls=list(db.scalars(select(m.InvestigationCall).where(m.InvestigationCall.tenant_id==self.ctx.tenant_id,m.InvestigationCall.investigation_id==self.identifier,m.InvestigationCall.kind=='model')))
            if not calls or any(c.status!='COMPLETED' or c.usage.get('cost_usd') is None for c in calls):return None
            return str(sum((Decimal(c.usage['cost_usd']) for c in calls),Decimal(0)))

    def usage(self):
        with Session(self.engine) as db:
            self.job(db)
            calls=list(db.scalars(select(m.InvestigationCall).where(m.InvestigationCall.tenant_id==self.ctx.tenant_id,m.InvestigationCall.investigation_id==self.identifier)))
            return {'cached_input_tokens':sum(c.usage.get('cached_input_tokens',0) for c in calls),'input_tokens':sum(c.usage.get('input_tokens',0) for c in calls),'output_tokens':sum(c.usage.get('output_tokens',0) for c in calls),
                'reserved_tokens':sum(c.reserved_tokens for c in calls),'tool_calls':sum(c.kind!='model' for c in calls),'model_calls':sum(c.kind=='model' for c in calls)}
