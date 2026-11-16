"""Official remote verification; tenant/connection are selected only by server settings."""
from hashlib import sha256
from uuid import uuid4
from fastapi import APIRouter, Depends, Request, HTTPException, Response
from starlette.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session
from app import models as m
from app.core.config import get_settings
from app.database.session import get_db
from app.api.ingestion import limited_body
from app.connectors.base import ProviderError
from app.connectors.service import adapter_for
from app.ingestion.payloads import parse_json, canonical
from app.ingestion.service import Ingestion
from app.services.persistence import TenantContext, InvalidOperation

router=APIRouter(tags=['PayPal webhooks'])


@router.post('/webhooks/paypal')
async def paypal_webhook(request:Request,response:Response,db:Session=Depends(get_db)):
    settings=get_settings()
    if not settings.paypal_webhook_connection_id or not settings.paypal_webhook_id:
        raise HTTPException(503,'PayPal webhook is not configured',headers={'Retry-After':'30'})
    if request.headers.get('x-tenant-id') is not None:raise HTTPException(400,'Tenant selection is server configured')
    connection=db.scalar(select(m.ProviderConnection).where(m.ProviderConnection.id==settings.paypal_webhook_connection_id,
        m.ProviderConnection.status!='DISCONNECTED').with_for_update())
    if connection is None:raise HTTPException(503,'PayPal webhook connection is unavailable')
    tenant=db.get(m.Tenant,connection.tenant_id)
    provider=db.get(m.Provider,connection.provider_id)
    if not tenant or tenant.status!='active' or not provider or provider.status!='active':
        raise HTTPException(503,'PayPal webhook connection is unavailable')
    body=await limited_body(request)
    digest=sha256(body).hexdigest()
    def record(outcome):
        db.add(m.ProviderWebhookAudit(tenant_id=connection.tenant_id,connection_id=connection.id,
            outcome=outcome,body_hash=digest))
    try:
        payload=parse_json(body)
        if not isinstance(payload,dict) or not isinstance(payload.get('id'),str) or not 1<=len(payload['id'])<=255 or not isinstance(payload.get('event_type'),str):
            raise InvalidOperation('Malformed webhook event')
    except InvalidOperation:
        record('MALFORMED');db.commit();raise HTTPException(400,'Malformed webhook event') from None
    adapter=None
    try:
        adapter=adapter_for(connection)
        verified=await run_in_threadpool(adapter.verify_webhook,payload,request.headers,settings.paypal_webhook_id.get_secret_value())
    except ProviderError as exc:
        missing=exc.code=='webhook_verification_metadata_missing'
        record('MISSING_METADATA' if missing else 'UNAVAILABLE');db.commit()
        raise HTTPException(400 if missing else 503,'Webhook verification unavailable',headers={'Retry-After':'30'}) from None
    finally:
        if adapter:adapter.close()
    if not verified:
        record('INVALID');db.commit();raise HTTPException(400,'Invalid PayPal webhook signature')
    # Preserve exact body in immutable delivery evidence; envelope adds a pinned native schema.
    envelope={'schema_version':'paypal-webhook-v1',**payload}
    envelope['schema_version']='paypal-webhook-v1'
    event,outcome=Ingestion(db,TenantContext(connection.tenant_id,'paypal-webhook')).accept(
        connection.provider_id,envelope,canonical(envelope),'webhook',uuid4(),external_id=payload['id'],
        source_endpoint='/api/v1/webhooks/paypal',metadata={'verified':True,'environment':'SANDBOX',
            'verification':'paypal_remote_signature','original_wire_body':body.decode('utf-8'),'wire_sha256':digest})
    from app.connectors.mappings import fee_observation
    fee=fee_observation(envelope)
    if fee:
        Ingestion(db,TenantContext(connection.tenant_id,'paypal-webhook')).accept(
            connection.provider_id,fee,canonical(fee),'webhook',uuid4(),external_id='fee:'+sha256(payload['id'].encode()).hexdigest(),
            source_endpoint='/api/v1/webhooks/paypal',metadata={'verified':True,'environment':'SANDBOX',
                'verification':'paypal_remote_signature','component':'reported_fee','wire_sha256':digest})
    record('VERIFIED');db.commit()
    response.status_code=200 if outcome=='duplicate' else 409 if outcome=='conflict' else 202
    return {'event_id':event.id,'job_id':event.job_id,'outcome':outcome}
