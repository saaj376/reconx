"""Opt-in, single-tenant local access. This is not production authentication."""

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.database.session import get_db
from app.services.persistence import TenantContext

bearer = HTTPBearer(auto_error=False)


def development_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> TenantContext:
    settings = get_settings()
    from app.services.access import authenticate_development_token,resolve_development_tenant,AccessDenied
    try:
        authenticate_development_token(settings,credentials.credentials if credentials else '')
        if request.headers.get('x-tenant-id') is not None:
            raise HTTPException(400,'Tenant selection is server configured')
        tenant_id=resolve_development_tenant(db,settings)
    except AccessDenied as exc:
        raise HTTPException(exc.status_code,exc.message,headers={'WWW-Authenticate':'Bearer'} if exc.status_code==401 else None) from None
    return TenantContext(tenant_id=tenant_id,actor_id='development-operator')
