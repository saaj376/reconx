"""Synthetic sources, actual LangGraph/PostgreSQL/MCP, explicitly fixture-backed model only."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from contextlib import asynccontextmanager
from uuid import UUID
import importlib.util
import pytest
from pydantic import SecretStr
from mcp.shared.memory import create_connected_server_and_client_session
from test_ingestion import engine
from app.core.config import Settings
from app.mcp_server.configuration import MCPSettings
from app.mcp_server.runtime import Runtime
from app.mcp_server.server import create_server
from app.ai_investigator.configuration import InvestigatorSettings
from app.ai_investigator.mcp_client import MCPClient
from app.ai_investigator.llm import ModelResult

spec=importlib.util.spec_from_file_location('stage9_fixture_support',Path(__file__).resolve().parents[1]/'mcp'/'conftest.py')
shared=importlib.util.module_from_spec(spec);spec.loader.exec_module(shared)
TOKEN='investigator-test-token-abcdefghijklmnopqrstuvwxyz'


@pytest.fixture(scope='module')
def world(engine):
    generator=shared.mcp_world.__wrapped__(engine)
    yield next(generator)
    try:next(generator)
    except StopIteration:pass


@pytest.fixture
def settings():
    return InvestigatorSettings(_env_file=None,enabled=True,llm_model='fixture-model-v1',max_context_bytes=24000,token_budget=100000,deadline_seconds=120)


class FixtureModel:
    """Deterministic test fixture; never used by production model_factory."""
    async def structured(self,schema,payload,max_output_tokens):
        if schema.__name__=='Interpretation':
            query=payload['query'].lower();scope=payload['provided_scope']
            workflow='settlement' if 'settlement' in query else 'fee' if 'fee' in query else 'duplicate' if 'duplicate' in query else 'daily' if 'daily' in query else 'transaction'
            output={'workflow':workflow,'objective':'financial_mutation' if 'initiate' in query else 'investigate',
                'scope':scope,'needs_clarification':not any(scope.values())}
        else:output={'selected_fact_ids':[f['id'] for f in payload['facts']],'hypotheses':[]}
        return ModelResult(output,100,40,'fixture-model-v1')


@pytest.fixture
def model():return FixtureModel()


@pytest.fixture
def clients(engine):
    @asynccontextmanager
    async def factory(ctx,settings):
        app=Settings(_env_file=None,postgres_password=SecretStr('injected-engine'),environment='test',dev_api_enabled=True,
            dev_tenant_id=ctx.tenant_id,dev_api_token=SecretStr(TOKEN))
        policy=MCPSettings(_env_file=None,enabled=True,access_token=SecretStr(TOKEN),local_role='investigator',
            local_scopes=['reconx:read','reconx:investigate'],requests_per_minute=1000)
        runtime=Runtime(policy,engine=engine,app_settings=app)
        async with create_connected_server_and_client_session(create_server(runtime)) as session:
            client=MCPClient(session,ctx,settings);await client.discover();yield client
    return factory


@pytest.fixture
def anyio_backend():return 'asyncio'
