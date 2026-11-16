"""Real PostgreSQL precision/isolation and signed-JWT access checks."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import json
import sys
import time
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

sys.path.insert(0, str(Path(__file__).parents[1]))
from test_canonical import pg_engine, db, world, event
from app.api.dashboard import overview
from app.services.identity import oidc_context
from app.services.access import AccessDenied
from app.services.persistence import Persistence, TenantContext


def test_dashboard_exact_groups_and_tenant_boundary(db, world):
    service, tenant, other, provider = world
    event(service, provider, amount=1001)
    event(service, provider, amount=3001, event_type="refund")
    event(service, provider, amount=500, currency="JPY", exponent=0)
    own = overview(TenantContext(tenant.id, "test"), db)
    foreign = overview(TenantContext(other.id, "test"), db)
    assert own["counts"]["events"] == 3 and foreign["counts"]["events"] == 0
    assert {
        (r["currency"], r["event_type"], r["observed_minor"]) for r in own["amounts"]
    } == {
        ("USD", "capture", "1001"),
        ("USD", "refund", "3001"),
        ("JPY", "capture", "500"),
    }
    assert foreign["amounts"] == []
    assert own["coverage"]["provider_completeness"] == "unknown"


def test_dashboard_missing_precision_is_not_zero(db, world):
    service, tenant, _, provider = world
    event(service, provider, currency="XYZ", exponent=None)
    data = overview(TenantContext(tenant.id, "test"), db)
    assert data["coverage"]["missing_precision_records"] == 1
    assert data["amounts"][0]["observed_minor"] is None


@pytest.fixture
def identity(world):
    _, tenant, other, _ = world
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    settings = SimpleNamespace(
        oidc_issuer="https://identity.example",
        oidc_audience="reconx",
        oidc_public_keys={
            "active": key.public_key()
            .public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
            .decode()
        },
        oidc_subject_bindings={
            "subject": {"tenant_id": str(tenant.id), "role": "reader"}
        },
    )
    now = datetime.now(timezone.utc)
    claims = {
        "sub": "subject",
        "iss": settings.oidc_issuer,
        "aud": "reconx",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "tenant_id": str(other.id),
        "role": "administrator",
    }

    def signed(**changes):
        return jwt.encode(
            {**claims, **changes}, key, algorithm="RS256", headers={"kid": "active"}
        )

    return settings, signed, tenant


def test_server_binding_overrides_forged_claims(db, identity):
    settings, signed, tenant = identity
    ctx = oidc_context(settings, signed(), db, "GET", "/api/v1/financial-events")
    assert ctx.tenant_id == tenant.id and ctx.actor_id.startswith("oidc:")
    with pytest.raises(AccessDenied) as denied:
        oidc_context(settings, signed(), db, "POST", "/api/v1/financial-events")
    assert denied.value.status_code == 403


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": "another-service"},
        {"iss": "https://attacker.example"},
        {"sub": "unknown"},
        {"exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
    ],
)
def test_invalid_identity_is_rejected(db, identity, changes):
    settings, signed, _ = identity
    with pytest.raises(AccessDenied):
        oidc_context(
            settings, signed(**changes), db, "GET", "/api/v1/dashboard/overview"
        )


def test_investigator_role_cannot_run_financial_mutations(db, identity):
    settings, signed, _ = identity
    settings.oidc_subject_bindings["subject"]["role"] = "investigator"
    assert oidc_context(settings, signed(), db, "POST", "/api/v1/investigations")
    with pytest.raises(AccessDenied):
        oidc_context(settings, signed(), db, "POST", "/api/v1/reconciliation/runs")


def test_measured_dashboard_projection_baseline(db, world):
    service, tenant, _, provider = world
    for _ in range(20):
        event(service, provider)
    samples = []
    for _ in range(10):
        start = time.perf_counter()
        result = overview(TenantContext(tenant.id, "test"), db)
        samples.append((time.perf_counter() - start) * 1000)
        assert result["counts"]["events"] == 20
    target = Path(__file__).parents[3] / "reports/performance/stage-11-dashboard.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            {
                "scope": "local PostgreSQL projection; 20 synthetic events; not HTTP/load certification",
                "samples": len(samples),
                "p50_ms": sorted(samples)[5],
                "max_ms": max(samples),
                "production_load_verified": False,
            },
            indent=2,
        )
        + "\n"
    )


def test_search_and_operational_projection_are_tenant_scoped(db, world):
    from app.api.dashboard import search, operations

    service, tenant, other, provider = world
    record = event(service, provider)
    own = TenantContext(tenant.id, "test")
    foreign = TenantContext(other.id, "test")
    assert search(str(record.id), own, db)["items"][0]["id"] == str(record.id)
    assert search(str(record.id), foreign, db)["items"] == []
    assert operations(own, db)["ai_24h"]["complete"] is True
    assert operations(foreign, db)["ai_24h"]["sampled_calls"] == 0


def test_dashboard_http_has_no_store_and_request_correlation(db, world):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.api.access import development_context
    from app.database.session import get_db

    _, tenant, _, _ = world
    app = create_app()
    app.dependency_overrides[development_context] = lambda: TenantContext(
        tenant.id, "test"
    )
    app.dependency_overrides[get_db] = lambda: db
    response = TestClient(app).get("/api/v1/dashboard/overview")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert len(response.headers["x-request-id"]) == 36


def test_identity_budget_fails_closed_and_bounds_requests(monkeypatch, world):
    from fastapi import HTTPException
    from pydantic import SecretStr
    from app.services import request_budget

    _, tenant, _, _ = world

    class Client:
        count = 0

        @classmethod
        def from_url(cls, *args, **kwargs):
            return cls()

        def eval(self, *args):
            type(self).count += 1
            return self.count

        def close(self):
            pass

    monkeypatch.setattr(request_budget, "Redis", Client)
    settings = SimpleNamespace(
        redis_url=SecretStr("redis://not-contacted"), http_requests_per_minute=2
    )
    context = TenantContext(tenant.id, "test")
    request_budget.enforce(settings, context)
    request_budget.enforce(settings, context)
    with pytest.raises(HTTPException) as limited:
        request_budget.enforce(settings, context)
    assert limited.value.status_code == 429

    def unavailable(*args):
        raise ConnectionError()

    monkeypatch.setattr(Client, "eval", unavailable)
    with pytest.raises(HTTPException) as unavailable:
        request_budget.enforce(settings, context)
    assert unavailable.value.status_code == 503
