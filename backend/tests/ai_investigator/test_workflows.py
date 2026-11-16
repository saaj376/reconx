from datetime import date,datetime,timezone,timedelta
from uuid import UUID,uuid4
import copy
import pytest
from sqlalchemy import select,func,text
from sqlalchemy.orm import Session
from langgraph.types import Command
from app import models as m
from app.ai_investigator.repository import create,owned
from app.ai_investigator.schemas import CreateInvestigation,Scope,ResumeInvestigation,Report
from app.ai_investigator.worker import run_one,claim
from app.ai_investigator.evidence import validate_report,validate_facts
from app.api.investigations import resume,cancel
from app.services.persistence import TenantContext,RecordNotFound,InvalidOperation


def submit(engine,world,settings,query,scope):
    with Session(engine) as db,db.begin():
        row=create(db,world['context'],CreateInvestigation(request_key=uuid4(),query=query,scope=Scope.model_validate(scope)),settings)
        return row.id


def run_until(engine,identifier,settings,model,clients):
    for _ in range(12):
        with Session(engine) as db:
            status=db.get(m.Investigation,identifier).status
        if status not in ('PENDING','RUNNING'):break
        assert run_one(engine,settings=settings,model=model,client_factory=clients)
    with Session(engine) as db:
        row=db.get(m.Investigation,identifier);db.expunge(row);return row


@pytest.mark.parametrize('workflow',['settlement','transaction','fee','duplicate','daily'])
def test_specialized_graph_workflows(engine,world,settings,model,clients,workflow):
    if workflow=='settlement':
        with Session(engine) as db:identifier=db.scalar(select(m.SettlementBatch.id).where(m.SettlementBatch.tenant_id==world['context'].tenant_id))
        scope={'settlement_ids':[str(identifier)]}
    elif workflow=='transaction':scope={'transaction_ids':[str(world['events']['capture'])]}
    elif workflow=='daily':scope={'date':'2026-11-10','provider_id':str(world['provider'])}
    else:scope={'reconciliation_run_ids':[str(world['run_id'])]}
    identifier=submit(engine,world,settings,'Investigate '+workflow+' financial evidence',scope)
    row=run_until(engine,identifier,settings,model,clients)
    assert row.status in ('COMPLETED','WAITING_FOR_REVIEW'),(row.status,row.error_code)
    assert row.report is not None,(row.status,row.error_code)
    report=Report.model_validate(row.report)
    assert report.workflow==workflow and report.token_usage['model_calls']==2
    with Session(engine) as db:
        calls=db.scalars(select(m.InvestigationCall).where(m.InvestigationCall.investigation_id==identifier,m.InvestigationCall.kind!='model',m.InvestigationCall.status=='COMPLETED')).all()
        responses={str(c.id):c.response for c in calls}
        validate_report(row.report,responses,world['context'].tenant_id)
        assert db.scalar(select(func.count()).select_from(m.InvestigationCheckpoint).where(m.InvestigationCheckpoint.investigation_id==identifier))>5
        assert all(c.name not in ('reconcile_transactions','reconcile_payouts','generate_reconciliation_report') for c in calls)
    if row.status=='WAITING_FOR_REVIEW':
        with Session(engine) as db:
            resume(identifier,ResumeInvestigation(request_key=uuid4(),decision='acknowledge'),world['context'],db)
        row=run_until(engine,identifier,settings,model,clients)
        assert row.status=='COMPLETED',(row.status,row.error_code)
        assert row.report['classification']==report.classification # Review cannot upgrade financial truth.


def test_clarification_interrupt_and_resume(engine,world,settings,model,clients):
    identifier=submit(engine,world,settings,'Why is transaction TXN-2041 unmatched?',{})
    row=run_until(engine,identifier,settings,model,clients)
    assert row.status=='WAITING_FOR_REVIEW' and row.report is None,(row.status,row.error_code)
    with Session(engine) as db:
        resume(identifier,ResumeInvestigation(request_key=uuid4(),decision='clarify',scope=Scope(transaction_ids=[world['events']['capture']])),world['context'],db)
    row=run_until(engine,identifier,settings,model,clients)
    assert row.status in ('WAITING_FOR_REVIEW','COMPLETED') and row.report is not None,(row.status,row.error_code)


def test_cancel_and_ownership(engine,world,settings,model,clients):
    identifier=submit(engine,world,settings,'Investigate transaction',{'transaction_ids':[str(world['events']['capture'])]})
    with Session(engine) as db:
        with pytest.raises(RecordNotFound):owned(db,TenantContext(world['other'],'other'),identifier)
        with pytest.raises(RecordNotFound):owned(db,TenantContext(world['context'].tenant_id,'different-actor'),identifier)
        result=cancel(identifier,world['context'],db)
        assert result.status=='CANCELLED'
    assert run_until(engine,identifier,settings,model,clients).status=='CANCELLED'


def test_model_mutation_request_has_no_financial_tools(engine,world,settings,model,clients):
    identifier=submit(engine,world,settings,'Initiate a refund for this transaction',{'transaction_ids':[str(world['events']['capture'])]})
    row=run_until(engine,identifier,settings,model,clients)
    assert row.report['classification']=='INVESTIGATION_REQUIRED'
    with Session(engine) as db:assert db.scalar(select(func.count()).select_from(m.InvestigationCall).where(m.InvestigationCall.investigation_id==identifier,m.InvestigationCall.kind!='model'))==0
