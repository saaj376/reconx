from uuid import uuid4
import pytest
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient
from app.main import create_app
from app.database.session import get_db
from app.core.config import get_settings
from pydantic import SecretStr
from app.ai_investigator.worker import run_one
from test_workflows import run_until


@pytest.fixture
def client(engine,world,monkeypatch):
    settings=get_settings();monkeypatch.setattr(settings,'dev_api_enabled',True);monkeypatch.setattr(settings,'dev_tenant_id',world['context'].tenant_id)
    monkeypatch.setattr(settings,'dev_api_token',SecretStr('api-investigator-test-token-abcdefghijklmnopqrstuvwxyz'))
    monkeypatch.setenv('INVESTIGATOR_ENABLED','true');monkeypatch.setenv('INVESTIGATOR_LLM_MODEL','fixture-model-v1')
    app=create_app()
    def db():
        with Session(engine) as session:yield session
    app.dependency_overrides[get_db]=db
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+settings.dev_api_token.get_secret_value()
        yield client


def test_authenticated_api_idempotency_privacy_and_cancel(client,world):
    request={'request_key':str(uuid4()),'query':'Investigate transaction via API','scope':{'transaction_ids':[str(world['events']['capture'])]}}
    response=client.post('/api/v1/investigations',json=request)
    assert response.status_code==202,response.text
    identifier=response.json()['id'];url='/api/v1/investigations/'+identifier
    assert client.post('/api/v1/investigations',json=request).json()['id']==identifier
    assert client.get(url).status_code==200
    assert client.get(url+'/report').status_code==409
    assert client.get(url+'/events').status_code==200 and client.get(url+'/evidence').status_code==200
    assert 'query' not in client.get(url).json() and 'resume_payload' not in client.get(url).json()
    assert client.get(url,headers={'x-tenant-id':str(world['other'])}).status_code==400
    assert client.post(url+'/cancel').json()['status']=='CANCELLED'
    assert client.post('/api/v1/investigations',json=request|{'tenant_id':str(world['other'])}).status_code==422
    client.headers.pop('Authorization')
    assert client.get(url).status_code==401
