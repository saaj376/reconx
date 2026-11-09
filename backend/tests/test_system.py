import os
from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from app.main import create_app
from app.core.config import Settings, get_settings
from app.database.session import get_db

@pytest.fixture
def client():
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        yield client

def test_public_contracts(client):
    assert client.get("/").json() == {"name": "ReconX", "version": "0.1.0", "status": "running"}
    assert client.get("/health").json() == {"status": "healthy", "service": "application"}
    info = client.get("/api/v1/system/info").json()
    assert set(info) == {"name", "version", "api_version", "stage"}
    assert client.get("/docs").status_code == 200
    assert "/health/database" in client.get("/openapi.json").json()["paths"]

def test_database_readiness_success_and_failure(client):
    session = Mock()
    client.app.dependency_overrides[get_db] = lambda: session
    assert client.get("/health/database").json()["status"] == "healthy"
    session.execute.side_effect = OperationalError("SECRET SQL", {}, Exception("SECRET PASSWORD"))
    response = client.get("/health/database")
    assert response.status_code == 503
    assert response.json() == {"status": "unhealthy", "service": "database"}
    assert "SECRET" not in response.text

def test_cors_and_errors(client):
    origin = get_settings().cors_origins[0]
    response = client.options("/api/v1/system/info", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
    assert response.headers["access-control-allow-origin"] == origin
    response = client.get("/health", headers={"Origin": "https://untrusted.example"})
    assert "access-control-allow-origin" not in response.headers
    assert client.get("/missing").json()["error"]["code"] == "http_404"

def test_environment_configuration(monkeypatch):
    monkeypatch.setenv("APP_NAME", "Custom ReconX")
    monkeypatch.setenv("CORS_ORIGINS", '["https://workspace.example"]')
    monkeypatch.setenv("POSTGRES_PASSWORD", "special@:/password")
    settings = Settings(_env_file=None)
    assert settings.app_name == "Custom ReconX"
    assert settings.cors_origins == ["https://workspace.example"]
    assert settings.database_url.password == "special@:/password"
    assert "special" not in str(settings.database_url)

def test_unexpected_errors_are_sanitized(client):
    def broken_db():
        raise RuntimeError("SECRET")
    client.app.dependency_overrides[get_db] = broken_db
    response = client.get("/health/database")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "SECRET" not in response.text

@pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="Set RUN_DB_TESTS=1 for PostgreSQL integration")
def test_real_database(client):
    assert client.get("/health/database").status_code == 200
