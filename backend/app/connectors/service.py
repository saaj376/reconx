"""Connection management and transactional handoff to existing Stage 3 ingestion."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from uuid import uuid4
from collections import OrderedDict
from threading import Lock
from sqlalchemy import select, func, text
from app import models as m
from app.connectors.base import ProviderError
from app.connectors.registry import registry
from app.core.config import get_settings
from app.ingestion.payloads import canonical, fingerprint
from app.ingestion.service import Ingestion, CapacityExceeded
from app.normalization.service import scoped
from app.reconciliation.service import audit
from app.services.persistence import InvalidOperation, TenantContext


_token_states = OrderedDict()
_token_states_lock = Lock()

def now():
    return datetime.now(timezone.utc)


def adapter_for(connection):
    settings = get_settings()
    if connection.status == 'DISCONNECTED':
        raise ProviderError('connection_disconnected')
    if connection.credential_reference != 'env:PAYPAL_SANDBOX' or connection.provider_type != 'paypal':
        raise ProviderError('credential_reference_unavailable')
    from app.connectors.paypal import TokenState
    client_id=settings.paypal_client_id.get_secret_value() if settings.paypal_client_id else ''
    client_secret=settings.paypal_client_secret.get_secret_value() if settings.paypal_client_secret else ''
    key=fingerprint({'id':client_id,'secret':client_secret,'origin':settings.paypal_base_url})
    with _token_states_lock:
        state=_token_states.pop(key,None) or TokenState()
        _token_states[key]=state
        while len(_token_states)>4:_token_states.popitem(last=False)
    return registry.resolve('paypal',client_id=client_id,client_secret=client_secret,
        base_url=settings.paypal_base_url,token_state=state)


def create_connection(db, ctx, data):
    provider = Ingestion(db,ctx).provider(data.provider_id)
    if provider.adapter_type != 'paypal' or provider.provider_type in ('test','synthetic'):
        raise InvalidOperation('Connection requires a native PayPal provider, not a synthetic source')
    if db.scalar(select(m.ProviderConnection.id).where(m.ProviderConnection.credential_reference=='env:PAYPAL_SANDBOX')):
        raise InvalidOperation('Sandbox credential slot is already assigned; update its existing connection')
    from app.connectors.paypal import PayPalAdapter
    row = m.ProviderConnection(id=uuid4(),tenant_id=ctx.tenant_id,provider_id=provider.id,
        name=data.name,provider_type='paypal',environment='SANDBOX',
        credential_reference='env:PAYPAL_SANDBOX',capabilities=sorted(PayPalAdapter.capabilities))
    db.add(row); db.flush()
    audit(db,ctx,'provider.connection_created','provider_connections',row.id,{'environment':'SANDBOX'})
    return row


def schedule_sync(db,ctx,connection_id,data):
    # Bounded admission and request identity serialize across API workers.
    db.execute(text('SELECT pg_advisory_xact_lock(73918008)'))
    connection = scoped(db,ctx,m.ProviderConnection,connection_id,lock=True)
    if connection.status=='DISCONNECTED':
        raise InvalidOperation('Reconnect before synchronization')
    material = data.model_dump(mode='json') | {'connection_id':str(connection_id)}
    digest = fingerprint(material)
    old = db.scalar(select(m.ProviderSync).where(m.ProviderSync.tenant_id==ctx.tenant_id,m.ProviderSync.request_key==data.request_key))
    if old:
        if old.request_hash != digest:
            raise InvalidOperation('Sync request key reused with different parameters')
        return old
    end = data.end or now()-timedelta(hours=3)
    start = data.start or ((connection.last_successful_sync-timedelta(hours=3)) if connection.last_successful_sync else end-timedelta(days=1))
    if not start<end or end-start>timedelta(days=31) or end>now():
        raise InvalidOperation('Use an increasing historical range of at most 31 days')
    if db.scalar(select(func.count()).select_from(m.ProviderSync).where(m.ProviderSync.status.in_(['PENDING','RUNNING']))) >= get_settings().provider_sync_max_pending:
        raise CapacityExceeded()
    row = m.ProviderSync(id=uuid4(),tenant_id=ctx.tenant_id,connection_id=connection.id,provider_id=connection.provider_id,
        request_key=data.request_key,request_hash=digest,requested_start=start,requested_end=end,
        kind=data.kind,resource_id=data.resource_id)
    db.add(row);db.flush()
    connection.last_sync_status='PENDING'
    audit(db,ctx,'provider.sync_requested','provider_syncs',row.id,{'kind':row.kind})
    return row


def accept_page(db,job,adapter,page):
    ctx = TenantContext(job.tenant_id,'provider-sync-worker')
    db.add(m.ProviderSourcePage(tenant_id=job.tenant_id,sync_id=job.id,provider_id=job.provider_id,
        page=job.checkpoint,endpoint=page.endpoint,payload=page.payload,original_body=page.original_body,
        payload_hash=sha256(page.original_body.encode()).hexdigest(),adapter_version=adapter.version,
        metadata_details={'environment':'SANDBOX','requested_start':job.requested_start.isoformat(),
            'requested_end':job.requested_end.isoformat(),'retrieved_at':now().isoformat(),'page':page.page,'total_pages':page.total_pages}))
    db.flush()
    for record in page.records:
        job.retrieved += 1
        if job.kind=='transactions':
            info=record.get('transaction_info',{})
            identifier=info.get('transaction_id') if isinstance(info,dict) else None
            payload={**record,'schema_version':'paypal-reporting-v1'}
        else:
            identifier=record.get('id')
            payload={'schema_version':'paypal-'+job.kind+'-v2','resource_kind':job.kind,'resource':record}
        if not isinstance(identifier,str) or not 1 <= len(identifier) <= 100 or job.kind in ('balances','order'):
            # Original response is durable even when it cannot represent a financial event.
            job.rejected += 1
            continue
        # Different lifecycle revisions preserve distinct evidence. Raw ID is never a payment ID.
        external='api:'+job.kind+':'+identifier+':'+fingerprint(record)[:40]
        _, outcome = Ingestion(db,ctx).accept(job.provider_id,payload,canonical(payload),'json',uuid4(),
            external_id=external,metadata={'environment':'SANDBOX','source_endpoint':page.endpoint,
                'sync_id':str(job.id),'adapter_version':adapter.version,'oauth_authenticated':True},
            source_endpoint=page.endpoint)
        from app.connectors.mappings import fee_observation
        fee = fee_observation(payload)
        if fee:
            Ingestion(db,ctx).accept(job.provider_id,fee,canonical(fee),'json',uuid4(),
                external_id='fee:'+external,source_endpoint=page.endpoint,
                metadata={'environment':'SANDBOX','sync_id':str(job.id),'component':'reported_fee','oauth_authenticated':True})
        if outcome=='accepted':job.accepted+=1
        elif outcome=='duplicate':job.duplicates+=1
        else:job.rejected+=1
    job.checkpoint += 1
