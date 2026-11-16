"""REST access to the same bounded evidence facade used by MCP. Read-only operations only."""
from fastapi import APIRouter,Depends,Body,HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.api.access import development_context
from app.database.session import get_db
from app.core.config import get_settings
from app.services.persistence import TenantContext,InvalidOperation
from app.services.intelligence import Intelligence
from app.mcp_server.tools.catalogue import TOOLS
from app.mcp_server.schemas.outputs import Response as EvidenceResponse
from pydantic import ValidationError
from uuid import uuid4
from datetime import datetime,timezone
from app.ingestion.payloads import canonical
from app.reconciliation.service import audit

router=APIRouter(prefix='/intelligence',tags=['bounded evidence'])


@router.post('/{operation}')
def evidence(operation:str,arguments:dict=Body(...),ctx:TenantContext=Depends(development_context),db:Session=Depends(get_db)):
    spec=TOOLS.get(operation)
    if not spec or spec.category=='C':raise HTTPException(403,'Controlled execution uses the existing protected job APIs or scoped MCP')
    try:data=spec.input.model_validate(arguments)
    except ValidationError:raise InvalidOperation('Invalid evidence query') from None
    key=get_settings().dev_api_token.get_secret_value().encode()
    from app.mcp_server.configuration import MCPSettings
    # REST authentication already resolved ctx. Apply the same role/scope gate for bounded investigation.
    from app.mcp_server.security.authentication import authorize,SecurityError
    try:authorize(MCPSettings(),spec.scope)
    except SecurityError:raise HTTPException(403,'Evidence scope is unavailable') from None
    db.execute(text("SET LOCAL statement_timeout = '2000ms'"))
    service=Intelligence(db,ctx,cursor_key=key)
    method=getattr(service,spec.method)
    result=method(data,spec.variant) if spec.variant else method(data)
    response=EvidenceResponse[spec.output](status='ok',request_id=uuid4(),tenant_scope=ctx.tenant_id,as_of=datetime.now(timezone.utc),data=result)
    if len(canonical(response.model_dump(mode='json')).encode())>MCPSettings().max_output_bytes:raise InvalidOperation('Evidence response too large; narrow scope')
    audit(db,ctx,'intelligence.read','intelligence_request',response.request_id,{'operation':operation})
    db.commit();return response
