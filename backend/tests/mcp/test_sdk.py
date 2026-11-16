"""Real official SDK sessions, including an actual STDIO subprocess; no financial SDK mocks."""
from pathlib import Path
from datetime import timedelta
from uuid import uuid4
import json
import os
import subprocess
import sys
import tempfile
import anyio
import pytest
import jsonschema
from sqlalchemy import select,text,func
from sqlalchemy.orm import Session
from mcp import ClientSession
from mcp.client.stdio import stdio_client,StdioServerParameters
from mcp.shared.memory import create_connected_server_and_client_session
from app import models as m
from app.mcp_server.server import create_server
from app.mcp_server.tools.catalogue import TOOLS
from app.mcp_server.schemas.outputs import Response
from app.mcp_server.prompts import PROMPTS
from app.mcp_server.configuration import PROTOCOL_VERSION
from app.services.intelligence import Intelligence
from conftest import TOKEN


def request_for(name,world,discrepancy_id):
    from test_contracts import arguments
    return {'discrepancy_id':str(discrepancy_id)} if name=='investigate_discrepancy' else arguments(name,world)


@pytest.mark.anyio
async def test_official_sdk_all_tools_resources_and_prompts(runtime,mcp_world):
    server=create_server(runtime)
    with Session(runtime.engine) as db:
        discrepancy=db.scalar(select(m.Discrepancy).where(m.Discrepancy.tenant_id==mcp_world['context'].tenant_id,
            m.Discrepancy.reconciliation_run_id==mcp_world['run_id']))
        discrepancy_id=discrepancy.id
    async with create_connected_server_and_client_session(server,read_timeout_seconds=timedelta(seconds=20)) as session:
        tools=(await session.list_tools()).tools
        assert {tool.name for tool in tools}==set(TOOLS)
        for tool in tools:
            result=await session.call_tool(tool.name,request_for(tool.name,mcp_world,discrepancy_id))
            assert not result.isError,(tool.name,result)
            jsonschema.validate(result.structuredContent,tool.outputSchema)
        assert len((await session.list_resources()).resources)==2
        assert len((await session.list_resource_templates()).resourceTemplates)==2
        for uri in ['reconx://providers','reconx://discrepancies/open','reconx://settlements/2026-11-10','reconx://reconciliation/'+str(mcp_world['run_id'])]:
            response=await session.read_resource(uri)
            assert json.loads(response.contents[0].text)['status']=='ok'
        bad=await session.read_resource('reconx://providers?tenant_id='+str(mcp_world['other']))
        assert json.loads(bad.contents[0].text)['error']['code']=='invalid_input'
        listed=(await session.list_prompts()).prompts
        assert {p.name for p in listed}==set(PROMPTS)
        for name,(arg,kind,_) in PROMPTS.items():
            value='2026-11-10' if kind=='date' else str(mcp_world['events']['capture'])
            response=await session.get_prompt(name,{arg:value})
            content=response.messages[0].content.text
            assert 'untrusted data' in content and 'separate currencies' in content
        invalid=await session.call_tool('get_transactions',{'page_size':9999,'secret':'must-not-echo'})
        assert invalid.isError and 'must-not-echo' not in str(invalid)
        # Failure does not terminate the session.
        assert not (await session.call_tool('get_transactions',{})).isError


@pytest.mark.anyio
async def test_client_cancellation_preserves_bounded_job_and_idempotency(runtime,mcp_world):
    import time
    class Slow(Intelligence):
        def reconcile(self,data):
            time.sleep(0.15)
            return super().reconcile(data)
    runtime.service_factory=Slow
    args={'operation':'request','request_key':str(uuid4()),'authorize_execution':True,
        'source_event_ids':[str(mcp_world['events']['tax'])]}
    async with create_connected_server_and_client_session(create_server(runtime),read_timeout_seconds=timedelta(seconds=10)) as session:
        await session.list_tools()
        with anyio.move_on_after(0.05):await session.call_tool('reconcile_transactions',args)
        await anyio.sleep(0.3)
        repeat=await session.call_tool('reconcile_transactions',args)
        assert not repeat.isError,repeat
        with Session(runtime.engine) as db:
            count=db.scalar(select(func.count()).select_from(m.ReconciliationExecution).where(m.ReconciliationExecution.tenant_id==mcp_world['context'].tenant_id,
                m.ReconciliationExecution.request_key==args['request_key']))
            assert count==1
        assert runtime.metrics_snapshot()['active']==0


def child_environment(runtime,mcp_world):
    with runtime.engine.connect() as db:schema=db.scalar(text('SELECT current_schema()'))
    env=dict(os.environ)
    env.update(MCP_ENABLED='true',MCP_ACCESS_TOKEN=TOKEN,MCP_LOCAL_ROLE='reader',MCP_LOCAL_SCOPES='["reconx:read"]',
        DEV_API_ENABLED='true',DEV_API_TOKEN=TOKEN,DEV_TENANT_ID=str(mcp_world['context'].tenant_id),
        ENVIRONMENT='test',PGOPTIONS='-csearch_path='+schema)
    env.pop('MCP_TOKEN_EXPIRES_AT',None)
    return env


@pytest.mark.anyio
async def test_actual_stdio_subprocess_host_queries_scoped_data(runtime,mcp_world):
    root=Path(__file__).resolve().parents[2]
    params=StdioServerParameters(command=sys.executable,args=[str(root/'mcp_stdio.py'),'--no-operations'],
        cwd='/tmp',env=child_environment(runtime,mcp_world))
    with tempfile.TemporaryFile(mode='w+') as errors:
        async with stdio_client(params,errlog=errors) as (read,write):
            async with ClientSession(read,write,read_timeout_seconds=timedelta(seconds=15)) as client:
                result=await client.initialize()
                assert result.protocolVersion==PROTOCOL_VERSION
                assert len((await client.list_tools()).tools)==10
                response=await client.call_tool('get_transactions',{'page_size':1})
                assert not response.isError,response
                assert response.structuredContent['tenant_scope']==str(mcp_world['context'].tenant_id)
                assert len(response.structuredContent['data']['items'])==1
        errors.seek(0);stderr=errors.read()
        assert TOKEN not in stderr and 'Traceback' not in stderr


def test_invalid_stdio_credential_fails_before_protocol_session(runtime,mcp_world):
    env=child_environment(runtime,mcp_world);env['MCP_ACCESS_TOKEN']='private-invalid-credential'
    cwd=Path(__file__).resolve().parents[2]
    result=subprocess.run([sys.executable,'-m','app.mcp_server.server','--no-operations'],cwd=cwd,env=env,
        input='',text=True,capture_output=True,timeout=15)
    assert result.returncode==1
    assert not result.stdout and 'private-invalid-credential' not in result.stderr and 'Traceback' not in result.stderr
    assert 'mcp_startup_or_transport_failed' in result.stderr
