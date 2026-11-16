"""STDIO credentials are environment-held; never remote bearer passthrough."""
from datetime import datetime,timezone
from app.services.persistence import TenantContext


class SecurityError(Exception):
    def __init__(self,code='unauthorized'):
        self.code=code
        super().__init__(code)


def authenticate(db,settings,app_settings):
    if not settings.enabled:raise SecurityError()
    supplied=settings.access_token.get_secret_value() if settings.access_token else ''
    from app.services.access import authenticate_development_token,resolve_development_tenant,AccessDenied
    try:
        authenticate_development_token(app_settings,supplied)
        if settings.token_expires_at and settings.token_expires_at<=datetime.now(timezone.utc):raise SecurityError()
        tenant_id=resolve_development_tenant(db,app_settings)
    except AccessDenied as exc:raise SecurityError('forbidden' if exc.status_code==403 else 'unauthorized') from None
    return TenantContext(tenant_id,'mcp-local-'+settings.local_role)


def authorize(settings,scope):
    role_scopes={'reader':{'reconx:read'},'investigator':{'reconx:read','reconx:investigate'},
        'operator':{'reconx:read','reconx:investigate','reconx:execute'}}
    if scope not in settings.local_scopes or scope not in role_scopes[settings.local_role]:raise SecurityError('forbidden')
