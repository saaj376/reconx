"""Durable background investigation worker; financial reads are exclusively MCP calls."""
from contextlib import asynccontextmanager
from datetime import timedelta
import logging
import time
from uuid import UUID,uuid4
import anyio
from sqlalchemy import select,or_
from sqlalchemy.orm import Session
from langgraph.types import Command
from app import models as m
from app.core.config import get_settings
from app.services.persistence import TenantContext
from app.mcp_server.configuration import MCPSettings
from app.ai_investigator.configuration import InvestigatorSettings,WORKFLOW_VERSION
from app.ai_investigator.repository import Repository,now,InvestigationStopped
from app.ai_investigator.checkpointer import PostgresInvestigationSaver,StateAccessError
from app.ai_investigator.graph import InvestigationGraph
from app.ai_investigator.llm import model_factory,ModelError
from app.ai_investigator.mcp_client import stdio_client,ToolError

log=logging.getLogger(__name__)


def claim(engine,settings):
    if not settings.enabled:return None
    with Session(engine) as db,db.begin():
        job=db.scalar(select(m.Investigation).where(or_(m.Investigation.status=='PENDING',
            (m.Investigation.status=='RUNNING')&(m.Investigation.lease_until<now())),m.Investigation.expires_at>now()).order_by(m.Investigation.created_at).limit(1).with_for_update(skip_locked=True))
        if job is None:return None
        if job.status=='RUNNING':
            job.retry_count+=1
            if job.retry_count>=3:job.status='FAILED';job.error_code='recovery_budget_exhausted';return None
        job.status='RUNNING';job.started_at=job.started_at or now();job.execution_owner=uuid4();job.lease_until=now()+timedelta(seconds=settings.deadline_seconds+10)
        return job.id,job.execution_owner,TenantContext(job.tenant_id,job.actor_id)


async def execute(engine,token,settings,*,model=None,client_factory=None,hook=None):
    identifier,owner,ctx=token;repo=Repository(engine,ctx,identifier,owner);started=time.monotonic()
    with Session(engine) as db:
        job=repo.job(db);query=job.query;scope=job.scope;elapsed=job.elapsed_ms;resume=job.resume_payload
        if job.workflow_version!=WORKFLOW_VERSION:raise ValueError('Unsupported workflow version')
    saver=PostgresInvestigationSaver(engine,ctx,identifier,owner=owner,max_bytes=settings.max_state_bytes)
    config={'configurable':{'thread_id':saver.thread_id,'checkpoint_ns':''},'recursion_limit':settings.max_steps+5}
    @asynccontextmanager
    async def production_client():
        async with stdio_client(ctx,settings,get_settings(),MCPSettings()) as client:yield client
    try:
        async with (client_factory(ctx,settings) if client_factory else production_client()) as client:
            await client.discover()
            runner=InvestigationGraph(repo,settings,model or model_factory(settings,namespace=str(ctx.tenant_id)+':'+ctx.actor_id+':reconx-read-investigate'),client,saver,elapsed_ms=elapsed)
            graph=runner.compile();previous=await graph.aget_state(config)
            if previous.values:
                value=Command(resume=resume) if resume else None
            else:
                value={'investigation_id':str(identifier),'original_user_query':query,'normalized_query':query,
                    'investigation_type':'general','identified_scope':scope,'authenticated_actor':ctx.actor_id,
                    'resolved_tenant_context':str(ctx.tenant_id),'permitted_tool_scopes':['reconx:read','reconx:investigate'],
                    'authorization_context':{'mode':'local-development','read_only':True},'steps':0,'remaining_steps':settings.max_steps,
                    'facts':[],'retrieved_records':[],'completed_tool_calls':[],'planned_tool_calls':[],'missing_evidence':[],
                    'limitations':[],'error_details':[],'contradictions':[],'unresolved_questions':[],'tool_call_count':0,
                    'followups':0,'review_acknowledged':False,'execution_status':'RUNNING','checkpoint_reference':saver.thread_id}
            if hook:hook('before_graph',repo)
            from langsmith import tracing_context
            with tracing_context(enabled=False):
                await graph.ainvoke(value,config,durability='sync')
            checkpoint=await graph.aget_state(config);state=checkpoint.values
            if hook:hook('after_graph',repo)
        with Session(engine) as db,db.begin():
            job=repo.job(db,lock=True);job.resume_payload=None
            job.elapsed_ms+=int((time.monotonic()-started)*1000)
            job.report=state.get('final_report');job.classification=state.get('classification')
            if checkpoint.next:
                job.status='WAITING_FOR_REVIEW'
                interruptions=[item for task in checkpoint.tasks for item in task.interrupts]
                job.review_reason=interruptions[0].value.get('reason') if interruptions else state.get('review_reason') or 'Analyst review required'
                job.classification=job.classification or 'INVESTIGATION_REQUIRED'
            else:
                job.status='FAILED' if state.get('execution_status')=='FAILED' else 'COMPLETED'
                job.completed_at=now();job.review_reason=None
            job.error_code=state.get('error_details',[None])[-1] if state.get('error_details') else None
            job.lease_until=None
            final_status,final_classification=job.status,job.classification
        repo.event('status:'+final_status+':'+str(state.get('steps',0)),'investigation_status',{'status':final_status,'classification':final_classification})
        return True
    except InvestigationStopped:
        # Cancellation/fencing is authoritative; never restore a cancelled job to RUNNING.
        return True
    except Exception as exc:
        code=exc.code if isinstance(exc,(ModelError,ToolError)) else 'investigation_execution_failed'
        with Session(engine) as db,db.begin():
            job=db.scalar(select(m.Investigation).where(m.Investigation.id==identifier,m.Investigation.tenant_id==ctx.tenant_id).with_for_update())
            if job and job.status=='RUNNING' and job.execution_owner==owner:
                job.status='FAILED';job.classification='TOOL_EXECUTION_FAILED';job.error_code=code;job.completed_at=now();job.lease_until=None
                job.elapsed_ms+=int((time.monotonic()-started)*1000)
        log.warning('investigation_failed investigation_id=%s request_actor=%s code=%s',identifier,ctx.actor_id,code)
        return True


def run_one(engine,*,settings=None,model=None,client_factory=None,hook=None):
    settings=settings or InvestigatorSettings();token=claim(engine,settings)
    if token is None:return False
    return anyio.run(lambda:execute(engine,token,settings,model=model,client_factory=client_factory,hook=hook))
