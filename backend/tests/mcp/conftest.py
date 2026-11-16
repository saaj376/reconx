"""Real PostgreSQL fixtures; all financial inputs are explicitly synthetic regression data."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datetime import datetime,timezone
from uuid import uuid4
import pytest
from pydantic import SecretStr
from sqlalchemy.orm import Session
from test_ingestion import engine
from test_reconciliation import world as reconciliation_world
from test_trust_engine import full_sources
from app import models as m
from app.core.config import Settings
from app.mcp_server.configuration import MCPSettings
from app.mcp_server.runtime import Runtime
from app.trust_engine.service import create_job,execute
from app.trust_engine.contracts import DetectRequest

TOKEN='mcp-test-credential-abcdefghijklmnopqrstuvwxyz'


@pytest.fixture(scope='module')
def mcp_world(engine):
    generator=reconciliation_world.__wrapped__(engine)
    world=next(generator)
    evaluation,events=full_sources(engine,world,net_delta=1)
    with Session(engine) as db,db.begin():
        trust=create_job(db,world[0],evaluation,'trust');execute(db,trust)
        detection=create_job(db,world[0],DetectRequest(request_key=uuid4(),provider_ids=[world[2]],
            window_start=datetime(2026,11,10,tzinfo=timezone.utc),window_end=datetime(2026,11,11,tzinfo=timezone.utc)),'detect');execute(db,detection)
    yield {'context':world[0],'other':world[1],'provider':world[2],'events':events,
        'run_id':evaluation.reconciliation_run_id,'verification_id':evaluation.verification_run_id}
    try:next(generator)
    except StopIteration:pass


@pytest.fixture
def runtime(engine,mcp_world):
    app=Settings(_env_file=None,postgres_password=SecretStr('not-used-in-injected-engine'),environment='test',
        dev_api_enabled=True,dev_tenant_id=mcp_world['context'].tenant_id,dev_api_token=SecretStr(TOKEN))
    settings=MCPSettings(_env_file=None,enabled=True,access_token=SecretStr(TOKEN),local_role='operator',
        local_scopes=['reconx:read','reconx:investigate','reconx:execute'],requests_per_minute=1000)
    return Runtime(settings,engine=engine,app_settings=app)


@pytest.fixture
def anyio_backend():return 'asyncio'
