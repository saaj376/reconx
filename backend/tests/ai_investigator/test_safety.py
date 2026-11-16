from datetime import datetime,timezone,timedelta
from uuid import uuid4
import copy
import json
import pytest
import httpx
from pydantic import SecretStr,ValidationError
from sqlalchemy import select,func
from sqlalchemy.orm import Session
from app import models as m
from app.ai_investigator.llm import OpenAIProvider,ModelError,ModelResult
from app.ai_investigator.schemas import Interpretation,Draft,Scope,Fact
from app.ai_investigator.evidence import extract_facts,validate_facts,evaluate_facts,validate_report
from app.ai_investigator.mcp_client import MCPClient,ToolError
from app.ai_investigator.repository import create,redact_query,Repository
from app.ai_investigator.worker import run_one,claim
from app.ai_investigator.checkpointer import PostgresInvestigationSaver,StateAccessError
from test_workflows import submit,run_until


def test_redaction_and_structured_scope_rejects_identity():
    assert 'sk-private-secret' not in redact_query('Investigate api_key=sk-private-secret for payer x@example.com')
    with pytest.raises(ValidationError):Scope.model_validate({'tenant_id':str(uuid4())})
    with pytest.raises(ValidationError):Interpretation.model_validate({'workflow':'daily','objective':'investigate','scope':{},'needs_clarification':False,'tools':['execute_sql']})


@pytest.mark.anyio
async def test_real_api_adapter_contract_and_rate_limit(settings):
    settings.llm_api_key=SecretStr('private-model-key')
    attempts=[]
    def handler(request):
        attempts.append(request)
        data=json.loads(request.content)
        assert request.url=='https://api.openai.com/v1/responses' and data['store'] is False
        assert data['text']['format']['type']=='json_schema' and data['text']['format']['strict'] is True
        if len(attempts)==1:return httpx.Response(429,json={'secret':'must-not-leak'})
        payload={'workflow':'daily','objective':'investigate','scope':{},'needs_clarification':False}
        return httpx.Response(200,json={'status':'completed','model':'api-model-snapshot','usage':{'input_tokens':10,'output_tokens':5},
            'output':[{'content':[{'type':'output_text','text':json.dumps(payload)}]}]})
    result=await OpenAIProvider(settings,transport=httpx.MockTransport(handler)).structured(Interpretation,{'query':'Investigate today'},256)
    assert result.attempts==2 and result.model_version=='api-model-snapshot'
    provider=OpenAIProvider(settings,transport=httpx.MockTransport(lambda request:httpx.Response(401,json={'secret':'private-model-key'})))
    with pytest.raises(ModelError) as error:await provider.structured(Interpretation,{},256)
    assert str(error.value)=='model_authentication_failed' and 'private-model-key' not in str(error.value)


def test_fabricated_citations_and_amounts_are_blocked(engine,world,settings,model,clients):
    identifier=submit(engine,world,settings,'Investigate transaction details',{'transaction_ids':[str(world['events']['capture'])]})
    row=run_until(engine,identifier,settings,model,clients)
    with Session(engine) as db:
        calls=db.scalars(select(m.InvestigationCall).where(m.InvestigationCall.investigation_id==identifier,m.InvestigationCall.kind!='model',m.InvestigationCall.response.is_not(None))).all()
        responses={str(c.id):c.response for c in calls}
    report=copy.deepcopy(row.report)
    assert report['calculated_values']
    report['calculated_values'][0]['value']+=1
    with pytest.raises(ValueError):validate_report(report,responses,world['context'].tenant_id)
    report=copy.deepcopy(row.report);report['evidence_citations']=[str(uuid4())]
    with pytest.raises(ValueError):validate_report(report,responses,world['context'].tenant_id)
    facts=row.report['confirmed_facts']+row.report['calculated_values']
    _,errors=validate_facts(facts,responses,world['other']);assert errors


def test_fabricated_model_ids_never_reach_mcp(engine,world,settings,clients):
    class Fabricated:
        async def structured(self,schema,payload,max_output_tokens):
            return ModelResult({'workflow':'transaction','objective':'investigate','scope':{'transaction_ids':[str(uuid4())]},'needs_clarification':False},1,1,'fixture-adversarial')
    identifier=submit(engine,world,settings,'Inspect transaction TXN-123',{})
    row=run_until(engine,identifier,settings,Fabricated(),clients)
    assert row.status=='FAILED' and row.error_code=='model_fabricated_identifier'
    with Session(engine) as db:assert db.scalar(select(func.count()).select_from(m.InvestigationCall).where(m.InvestigationCall.investigation_id==identifier,m.InvestigationCall.kind!='model'))==0


def test_model_report_citation_injection_is_qualified(engine,world,settings,model,clients):
    original=model.structured
    async def malicious(schema,payload,max_output_tokens):
        if schema.__name__=='Draft':return ModelResult({'selected_fact_ids':[str(uuid4())],'hypotheses':[]},1,1,'fixture-adversarial')
        return await original(schema,payload,max_output_tokens)
    model.structured=malicious
    identifier=submit(engine,world,settings,'Investigate transaction details',{'transaction_ids':[str(world['events']['capture'])]})
    row=run_until(engine,identifier,settings,model,clients)
    assert row.status=='WAITING_FOR_REVIEW'
    assert row.report['classification']=='INVESTIGATION_REQUIRED'
    assert row.report['confirmed_facts']==[] and row.report['calculated_values']==[]
    assert any('Unsupported model citations' in value for value in row.report['limitations'])


def test_persisted_recovery_does_not_repeat_completed_model_or_tools(engine,world,settings,model,clients):
    identifier=submit(engine,world,settings,'Investigate transaction recovery',{'transaction_ids':[str(world['events']['capture'])]})
    def crash(stage,repo):
        if stage=='after_graph':raise SystemExit('simulated process stop')
    with pytest.raises(BaseException) as crashed:run_one(engine,settings=settings,model=model,client_factory=clients,hook=crash)
    def leaves(error):
        return [leaf for item in error.exceptions for leaf in leaves(item)] if isinstance(error,BaseExceptionGroup) else [error]
    assert any(isinstance(error,SystemExit) for error in leaves(crashed.value))
    with Session(engine) as db,db.begin():
        calls_before=db.scalar(select(func.count()).select_from(m.InvestigationCall).where(m.InvestigationCall.investigation_id==identifier))
        row=db.get(m.Investigation,identifier);row.lease_until=datetime.now(timezone.utc)-timedelta(seconds=1)
    row=run_until(engine,identifier,settings,model,clients)
    assert row.status in ('WAITING_FOR_REVIEW','COMPLETED'),row.error_code
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(m.InvestigationCall).where(m.InvestigationCall.investigation_id==identifier))==calls_before
        saver=PostgresInvestigationSaver(engine,world['context'],identifier)
        with pytest.raises(StateAccessError):saver.get_tuple({'configurable':{'thread_id':str(world['other'])+':'+str(identifier)}})


def test_model_outage_and_token_budget_are_safe(engine,world,settings,clients):
    class Unavailable:
        async def structured(self,*args):raise ModelError('model_unavailable')
    identifier=submit(engine,world,settings,'Investigate transaction outage',{'transaction_ids':[str(world['events']['capture'])]})
    row=run_until(engine,identifier,settings,Unavailable(),clients)
    assert row.status=='FAILED' and row.error_code=='model_unavailable'
    assert row.report['confirmed_facts']==[]
    settings.token_budget=1000
    identifier=submit(engine,world,settings,'Investigate token budget',{'transaction_ids':[str(world['events']['capture'])]})
    row=run_until(engine,identifier,settings,Unavailable(),clients)
    assert row.status=='FAILED'


@pytest.mark.anyio
async def test_client_discovery_allowlist_and_tenant_validation(world,settings):
    from mcp import types
    from app.mcp_server.tools.catalogue import TOOLS
    class SessionFixture:
        async def list_tools(self):return types.ListToolsResult(tools=[types.Tool(name=name,inputSchema=spec.input.model_json_schema()) for name,spec in TOOLS.items()])
        async def call_tool(self,*args,**kwargs):
            return types.CallToolResult(structuredContent={'status':'ok','request_id':str(uuid4()),'tenant_scope':str(world['other']),
                'as_of':datetime.now(timezone.utc).isoformat(),'data':{'items':[]}} ,content=[])
    client=MCPClient(SessionFixture(),world['context'],settings);tools=await client.discover()
    assert 'reconcile_payouts' not in tools and 'get_transactions' in tools
    with pytest.raises(ToolError):await client.call('reconcile_payouts',{})
    with pytest.raises(ToolError,match='mcp_tenant_mismatch'):await client.call('get_transactions',{})


def test_trust_dimensions_are_not_mistaken_for_conflicts():
    identifier=str(uuid4());base={'entity_id':identifier,'field':'status','category':'trust','value':'PASSED','completeness':'PERSISTED_EVIDENCE_ONLY'}
    state,contradictions=evaluate_facts([base|{'dimension':'data_completeness'},base|{'dimension':'financial_integrity','value':'DEGRADED'}])
    assert not contradictions
    state,contradictions=evaluate_facts([base|{'dimension':'financial_integrity'},base|{'dimension':'financial_integrity','value':'FAILED'}])
    assert state=='CONFLICTING_EVIDENCE' and contradictions


@pytest.mark.anyio
async def test_actual_stage10_stdio_client(engine,world,settings,monkeypatch):
    from app.core.config import get_settings
    from app.mcp_server.configuration import MCPSettings
    from app.ai_investigator.mcp_client import stdio_client
    with engine.connect() as db:schema=db.scalar(__import__('sqlalchemy').text('SELECT current_schema()'))
    monkeypatch.setenv('PGOPTIONS','-csearch_path='+schema)
    app=get_settings().model_copy(update={'environment':'test','dev_api_enabled':True,'dev_tenant_id':world['context'].tenant_id,
        'dev_api_token':SecretStr('stdio-investigator-token-abcdefghijklmnopqrstuvwxyz')})
    policy=MCPSettings(_env_file=None,access_token=app.dev_api_token)
    async with stdio_client(world['context'],settings,app,policy) as client:
        result=await client.call('get_transaction_details',{'transaction_id':str(world['events']['capture'])})
        assert result['tenant_scope']==str(world['context'].tenant_id)
        assert result['data']['transaction']['amount_minor']==1000


def test_model_report_failure_returns_explicit_diagnostic_report(engine,world,settings,model,clients):
    original=model.structured
    async def unavailable(schema,payload,max_output_tokens):
        if schema.__name__=='Draft':raise ModelError('model_timeout')
        return await original(schema,payload,max_output_tokens)
    model.structured=unavailable
    identifier=submit(engine,world,settings,'Investigate transaction model timeout',{'transaction_ids':[str(world['events']['capture'])]})
    row=run_until(engine,identifier,settings,model,clients)
    assert row.status=='FAILED' and row.error_code=='model_timeout'
    assert row.report['classification']=='TOOL_EXECUTION_FAILED' and row.report['confirmed_facts']==[]
