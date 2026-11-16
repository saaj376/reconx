"""Shared local-development credential and tenant checks for REST and STDIO."""
from hmac import compare_digest
from app.models import Tenant


class AccessDenied(Exception):
    def __init__(self,status_code,message):
        self.status_code,self.message=status_code,message
        super().__init__(message)


def authenticate_development_token(settings,supplied):
    if not settings.dev_api_enabled or settings.environment not in ('development','test'):
        raise AccessDenied(404,'Entity management API is disabled')
    expected=settings.dev_api_token.get_secret_value() if settings.dev_api_token else ''
    if not supplied or len(expected)<32 or not compare_digest(supplied.encode(),expected.encode()):
        raise AccessDenied(401,'Valid development access token required')


def resolve_development_tenant(db,settings):
    tenant=db.get(Tenant,settings.dev_tenant_id)
    if tenant is None or tenant.status!='active':raise AccessDenied(403,'Configured tenant is unavailable')
    return tenant.id
