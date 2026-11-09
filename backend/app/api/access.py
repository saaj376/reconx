"""Opt-in, single-tenant local access. This is not production authentication."""

from hmac import compare_digest
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.database.session import get_db
from app.models import Tenant
from app.services.persistence import TenantContext

bearer = HTTPBearer(auto_error=False)


def development_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> TenantContext:
    settings = get_settings()
    if not settings.dev_api_enabled or settings.environment not in (
        "development",
        "test",
    ):
        raise HTTPException(404, "Entity management API is disabled")
    token = settings.dev_api_token.get_secret_value() if settings.dev_api_token else ""
    if credentials is None or not compare_digest(
        credentials.credentials.encode(), token.encode()
    ):
        raise HTTPException(
            401,
            "Valid development access token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if request.headers.get("x-tenant-id") is not None:
        raise HTTPException(400, "Tenant selection is server configured")
    tenant = db.get(Tenant, settings.dev_tenant_id)
    if tenant is None or tenant.status != "active":
        raise HTTPException(403, "Configured tenant is unavailable")
    return TenantContext(tenant_id=tenant.id, actor_id="development-operator")
