"""OIDC JWT verification with server-owned tenant and role bindings.

JWT tenant/role claims never grant access. Only configured subjects are admitted.
Key rotation accepts a bounded kid->PEM map provisioned by the operator.
"""

from hashlib import sha256
from uuid import UUID
import jwt
from app import models as m
from app.services.access import AccessDenied
from app.services.persistence import TenantContext

ROLES = {"reader", "investigator", "operator", "administrator"}


def oidc_context(settings, token, db, method, path):
    try:
        header = jwt.get_unverified_header(token)
        key = settings.oidc_public_keys.get(header.get("kid"))
        if not key or header.get("alg") != "RS256":
            raise ValueError()
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=settings.oidc_issuer,
            audience=settings.oidc_audience,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            leeway=15,
        )
        binding = settings.oidc_subject_bindings.get(claims["sub"])
        if not binding or binding.get("role") not in ROLES:
            raise AccessDenied(403, "Identity has no workspace grant")
        tenant_id = UUID(binding["tenant_id"])
    except AccessDenied:
        raise
    except Exception:
        raise AccessDenied(401, "Identity verification failed") from None
    tenant = db.get(m.Tenant, tenant_id)
    if not tenant or tenant.status != "active":
        raise AccessDenied(403, "Workspace is unavailable")
    if method not in ("GET", "HEAD", "OPTIONS"):
        role = binding["role"]
        investigation = path.startswith("/api/v1/investigations")
        if role == "reader" or (role == "investigator" and not investigation):
            raise AccessDenied(403, "Workspace role does not permit this operation")
    return TenantContext(
        tenant_id, "oidc:" + sha256(claims["sub"].encode()).hexdigest()[:32]
    )
