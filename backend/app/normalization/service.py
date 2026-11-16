"""Atomic version-pinned jobs, immutable attempts, canonical writes and authorized quarantine review."""
import logging
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4, uuid5, NAMESPACE_URL
from sqlalchemy import select, func, text
from sqlalchemy.dialects.postgresql import insert
from app import models as m
from app.core.config import get_settings
from app.ingestion.payloads import fingerprint
from app.ingestion.service import CapacityExceeded
from app.normalization import adapters  # register built-in contracts
from app.normalization.registry import registry
from app.normalization.engine import normalize
from app.normalization.types import ENGINE_VERSION, POLICY_VERSION, CURRENCY_VERSION, ValidationError, Result, Finding
from app.normalization.currency_normalizer import EXPONENTS, SOURCE
from app.services.persistence import RecordNotFound, InvalidOperation, TenantContext

log = logging.getLogger(__name__)

def scoped(db, ctx, model, identifier, *, lock=False):
    stmt = select(model).where(model.tenant_id == ctx.tenant_id, model.id == identifier)
    row = db.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise RecordNotFound()
    return row


def choose_mapping(provider, payload, version, mappings=registry):
    candidates = [a for a in mappings.adapters.values() if a.name == provider.adapter_type and a.version == version]
    for adapter in candidates:
        try:
            adapter.detect_schema(payload)
            return adapter.definition()
        except ValidationError:
            pass
    schema = payload.get('schema_version') if isinstance(payload,dict) else None
    return {'adapter':provider.adapter_type, 'mapping_version':version, 'adapter_version':'1',
            'schema':schema if isinstance(schema,str) and len(schema)<=100 else 'unsupported', 'unavailable':True}


def schedule(db, ctx, raw_id, request_key, *, mapping_version='v1', reason='Normalization requested',
             payment_reference_id=None, mappings=registry):
    db.execute(text('SELECT pg_advisory_xact_lock(73914004)'))
    raw = scoped(db, ctx, m.RawEvent, raw_id, lock=True)
    old = db.scalar(select(m.NormalizationJob).where(m.NormalizationJob.tenant_id == ctx.tenant_id,
        m.NormalizationJob.raw_event_id == raw_id, m.NormalizationJob.request_key == request_key))
    if old:
        mapping = scoped(db,ctx,m.ProviderMappingVersion,old.mapping_id)
        if mapping.mapping_version != mapping_version or old.payment_reference_id != payment_reference_id:
            raise InvalidOperation('Request key already exists with different normalization parameters')
        return old
    provider = scoped(db,ctx,m.Provider,raw.provider_id)
    tenant = db.get(m.Tenant,ctx.tenant_id)
    if tenant is None:
        raise RecordNotFound()
    if provider.status != 'active' or tenant.status != 'active':
        raise InvalidOperation('Normalization requires an active provider and tenant')
    # Admission lock was acquired before any source locks to keep batch lock order stable.
    if db.scalar(select(func.count()).select_from(m.NormalizationJob).where(m.NormalizationJob.status=='pending')) >= get_settings().normalization_max_pending:
        raise CapacityExceeded()
    definition = choose_mapping(provider,raw.payload,mapping_version,mappings)
    if payment_reference_id:
        reference = scoped(db,ctx,m.PaymentReference,payment_reference_id)
        proposed = normalize(raw.payload,definition)
        reference_fields = {'transaction':'provider_transaction_id','event':'provider_event_id','payment':'payment_reference','ledger':'internal_ledger_reference'}
        field_name = reference_fields.get(reference.reference_type)
        if reference.provider_id != provider.id or not proposed.output or not field_name or proposed.output['identifiers'].get(field_name) != reference.provider_reference:
            raise InvalidOperation('Payment reference must exactly match a typed identifier from the validated source and provider')
    # Pin the exact currency metadata as well as the provider interpretation.
    definition['currency_metadata'] = dict(EXPONENTS)
    definition['currency_source'] = SOURCE
    digest = fingerprint(definition)
    mapping = db.scalar(select(m.ProviderMappingVersion).where(m.ProviderMappingVersion.tenant_id==ctx.tenant_id,
        m.ProviderMappingVersion.provider_id==provider.id, m.ProviderMappingVersion.adapter==provider.adapter_type,
        m.ProviderMappingVersion.mapping_version==mapping_version, m.ProviderMappingVersion.schema_version==definition['schema']))
    if mapping and mapping.definition_hash != digest:
        raise InvalidOperation('Mapping definition changed without a new version')
    if not mapping:
        mapping = m.ProviderMappingVersion(id=uuid4(),tenant_id=ctx.tenant_id,provider_id=provider.id,
            adapter=provider.adapter_type,mapping_version=mapping_version,schema_version=definition['schema'],
            definition=definition,definition_hash=digest)
        db.add(mapping)
        db.flush()
    for code, exponent in EXPONENTS.items():
        db.execute(insert(m.CurrencyMetadata).values(id=uuid4(),code=code,exponent=exponent,version=CURRENCY_VERSION,source=SOURCE)
            .on_conflict_do_nothing(index_elements=['code','version']))
    job = m.NormalizationJob(id=uuid4(),tenant_id=ctx.tenant_id,provider_id=provider.id,raw_event_id=raw.id,
        mapping_id=mapping.id,request_key=request_key,actor_id=ctx.actor_id,reason=reason,
        engine_version=ENGINE_VERSION,policy_version=POLICY_VERSION,currency_version=CURRENCY_VERSION,
        payment_reference_id=payment_reference_id)
    db.add(job)
    db.flush()
    return job


def execute(db, job):
    """Caller holds job lock; every effect commits together or remains pending after rollback."""
    if job.status != 'pending':
        return db.scalar(select(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==job.tenant_id,
            m.NormalizationAttempt.job_id==job.id))
    ctx = TenantContext(job.tenant_id,'normalization-worker')
    raw = scoped(db,ctx,m.RawEvent,job.raw_event_id,lock=True)
    mapping = scoped(db,ctx,m.ProviderMappingVersion,job.mapping_id)
    if (job.engine_version,job.policy_version,job.currency_version) != (ENGINE_VERSION,POLICY_VERSION,CURRENCY_VERSION):
        raise InvalidOperation('Pinned engine/policy/currency version is unavailable; deploy a compatible worker')
    if fingerprint(mapping.definition) != mapping.definition_hash or mapping.definition.get('currency_metadata') != EXPONENTS:
        raise InvalidOperation('Pinned normalization manifest is inconsistent')
    result = normalize(raw.payload,mapping.definition)
    # A version-pinned acquisition mapping may declare resource lifecycle identity.
    # Preserve every raw observation, but quarantine repeated financial observations
    # across API reporting, lifecycle retrieval and webhook delivery before canonical writes.
    if result.output and mapping.definition.get('resource_identity') == 'provider_reference_type_status_v1':
        output = result.output
        identity = fingerprint({'tenant':str(job.tenant_id),'provider':str(job.provider_id),
            'reference':output['source_reference'],'event_type':output['event_type'],'status':output['lifecycle_status']})
        db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key':int(identity[:16],16)-2**63})
        prior = db.scalar(select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==job.tenant_id,
            m.FinancialEvent.provider_id==job.provider_id,m.FinancialEvent.raw_event_id!=raw.id,
            m.FinancialEvent.source_reference==output['source_reference'],m.FinancialEvent.event_type==output['event_type'],
            m.FinancialEvent.lifecycle_status==output['lifecycle_status']).limit(1))
        if prior:
            agrees = prior.amount_minor==output['amount_minor'] and prior.currency==output['currency'] and prior.currency_exponent==output['currency_exponent']
            result = Result('quarantined',None,result.findings+(Finding('semantic.identifiers',
                'duplicate_resource_observation' if agrees else 'conflicting_resource_observation','error','provider_transaction_id',
                'An existing canonical lifecycle observation has this provider resource identity; source is retained without a second financial effect.'),))
    canonical = None
    provenance = {'engine_version':job.engine_version,'policy_version':job.policy_version,'currency_version':job.currency_version,
        'adapter':mapping.adapter,'adapter_version':mapping.definition['adapter_version'],
        'mapping_version':mapping.mapping_version,'mapping_schema_version':mapping.schema_version,
        'mapping_definition_hash':mapping.definition_hash,'payment_reference_id':str(job.payment_reference_id) if job.payment_reference_id else None,
        'rounding_policy':'reject_inexact'}
    if result.output:
        output = result.output
        revision = 'norm:'+fingerprint(provenance)[:40]
        canonical = db.scalar(select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==job.tenant_id,
            m.FinancialEvent.raw_event_id==raw.id,m.FinancialEvent.event_type==output['event_type'],
            m.FinancialEvent.source_reference==output['source_reference'],m.FinancialEvent.schema_version==revision))
        reference = scoped(db,ctx,m.PaymentReference,job.payment_reference_id) if job.payment_reference_id else None
        if canonical is not None:
            prior = db.scalar(select(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==job.tenant_id,
                m.NormalizationAttempt.canonical_event_id==canonical.id).limit(1))
            if prior is None or prior.output != output:
                raise InvalidOperation('Canonical output changed under an existing version; deploy a new engine/mapping version')
        if canonical is None:
            canonical = m.FinancialEvent(id=uuid4(),tenant_id=job.tenant_id,provider_id=raw.provider_id,raw_event_id=raw.id,
                event_type=output['event_type'],lifecycle_status=output['lifecycle_status'],amount_minor=output['amount_minor'],
                amount_decimal=Decimal(output['amount_decimal']),original_amount=output['original_amount'],
                currency=output['currency'],currency_exponent=output['currency_exponent'],
                occurred_at=datetime.fromisoformat(output['occurred_at']),ingested_at=raw.received_at,
                source_reference=output['source_reference'],schema_version=revision,validation_status='valid',
                canonical_payment_id=reference.canonical_payment_id if reference else None)
            db.add(canonical)
            db.flush()
            if reference:
                db.add(m.EventPaymentReference(tenant_id=job.tenant_id,financial_event_id=canonical.id,
                    payment_reference_id=reference.id,canonical_payment_id=reference.canonical_payment_id))
    previous = db.scalar(select(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==job.tenant_id,
        m.NormalizationAttempt.raw_event_id==raw.id).order_by(m.NormalizationAttempt.attempt_number.desc()).limit(1))
    output_hash = fingerprint({'outcome':result.outcome,'output':result.output,'findings':[asdict(f) for f in result.findings]})
    attempt = m.NormalizationAttempt(id=uuid4(),tenant_id=job.tenant_id,job_id=job.id,raw_event_id=raw.id,
        provider_id=raw.provider_id,canonical_event_id=canonical.id if canonical else None,
        previous_attempt_id=previous.id if previous else None,attempt_number=previous.attempt_number+1 if previous else 1,outcome=result.outcome,output=result.output,
        output_hash=output_hash,output_changed=(previous.output_hash!=output_hash) if previous else None,provenance=provenance)
    db.add(attempt)
    db.flush()
    for finding in result.findings:
        db.add(m.ValidationFinding(tenant_id=job.tenant_id,attempt_id=attempt.id,raw_event_id=raw.id,
            provider_id=raw.provider_id,**asdict(finding)))
    if result.outcome in ['quarantined','rejected']:
        pending_reviews = db.scalars(select(m.QuarantinedRecord).where(m.QuarantinedRecord.tenant_id==job.tenant_id,
            m.QuarantinedRecord.raw_event_id==raw.id,m.QuarantinedRecord.status=='reprocessing').with_for_update()).all()
        for record in pending_reviews:
            record.status='reviewed'
            db.add(m.QuarantineReview(tenant_id=job.tenant_id,quarantine_id=record.id,job_id=job.id,
                actor_id=job.actor_id,action='validation_failed',reason='New attempt still has blocking validation failures'))
        db.add(m.QuarantinedRecord(tenant_id=job.tenant_id,attempt_id=attempt.id,raw_event_id=raw.id,provider_id=raw.provider_id))
    else:
        old_records = db.scalars(select(m.QuarantinedRecord).where(m.QuarantinedRecord.tenant_id==job.tenant_id,
            m.QuarantinedRecord.raw_event_id==raw.id,m.QuarantinedRecord.status!='resolved').with_for_update()).all()
        for record in old_records:
            record.status = 'resolved'
            db.add(m.QuarantineReview(tenant_id=job.tenant_id,quarantine_id=record.id,job_id=job.id,
                actor_id=job.actor_id,action='validated',reason='All blocking validation rules passed in a new historical attempt'))
    job.status,job.completed_at,job.last_error = 'completed',datetime.now(timezone.utc),None
    db.add(m.AuditEvent(tenant_id=job.tenant_id,financial_event_id=canonical.id if canonical else None,
        actor_id=job.actor_id,actor_type='service',action='normalization.'+result.outcome,
        target_type='normalization_attempts',target_id=attempt.id,after_state={'outcome':result.outcome,'output_hash':output_hash},
        event_metadata={'job_id':str(job.id),'raw_event_id':str(raw.id)}))
    db.flush()
    log.info('normalization_completed job_id=%s raw_event_id=%s attempt_id=%s outcome=%s',job.id,raw.id,attempt.id,result.outcome)
    return attempt


def review(db, ctx, record_id, action, reason):
    record = scoped(db,ctx,m.QuarantinedRecord,record_id,lock=True)
    if record.status == 'resolved':
        raise InvalidOperation('Resolved historical quarantine records cannot be manually reopened')
    record.status = 'reviewed'
    row = m.QuarantineReview(tenant_id=ctx.tenant_id,quarantine_id=record.id,actor_id=ctx.actor_id,action=action,reason=reason)
    db.add(row)
    db.flush()
    return row


def reprocess(db,ctx,record_id,request_key,mapping_version,reason):
    # Lock source before quarantine, matching worker lock order.
    db.execute(text('SELECT pg_advisory_xact_lock(73914004)'))
    record = scoped(db,ctx,m.QuarantinedRecord,record_id)
    raw = scoped(db,ctx,m.RawEvent,record.raw_event_id,lock=True)
    record = scoped(db,ctx,m.QuarantinedRecord,record_id,lock=True)
    job = schedule(db,ctx,raw.id,request_key,mapping_version=mapping_version,reason=reason)
    old = db.scalar(select(m.QuarantineReview).where(m.QuarantineReview.tenant_id==ctx.tenant_id,
        m.QuarantineReview.quarantine_id==record.id,m.QuarantineReview.job_id==job.id,m.QuarantineReview.action=='reprocess'))
    if not old:
        record.status='reprocessing'
        db.add(m.QuarantineReview(tenant_id=ctx.tenant_id,quarantine_id=record.id,job_id=job.id,
            actor_id=ctx.actor_id,action='reprocess',reason=reason))
    db.flush()
    return job


def dispatch(db,limit=100):
    """Durable sweep of completed Stage 3 handoffs; existing Stage 2 raw rows remain explicitly schedulable."""
    db.execute(text('SELECT pg_advisory_xact_lock(73914004)'))
    pending = db.scalar(select(func.count()).select_from(m.NormalizationJob).where(m.NormalizationJob.status=='pending'))
    limit = min(limit,max(0,get_settings().normalization_max_pending-pending))
    if not limit:
        return 0
    rows = db.scalars(select(m.EventRegistry).join(m.Provider,m.Provider.id==m.EventRegistry.provider_id)
        .join(m.Tenant,m.Tenant.id==m.EventRegistry.tenant_id).where(m.EventRegistry.status=='completed',
        m.Provider.status=='active',m.Tenant.status=='active',
        ~select(m.NormalizationJob.id).where(m.NormalizationJob.tenant_id==m.EventRegistry.tenant_id,
            m.NormalizationJob.raw_event_id==m.EventRegistry.raw_event_id).exists()).order_by(m.EventRegistry.created_at).limit(limit)).all()
    count = 0
    for event in rows:
        provider = db.get(m.Provider,event.provider_id)
        tenant = db.get(m.Tenant,event.tenant_id)
        if provider.status!='active' or tenant.status!='active':
            continue
        schedule(db,TenantContext(event.tenant_id,'normalization-dispatcher'),event.raw_event_id,
            uuid5(NAMESPACE_URL,'reconx:normalize:'+str(event.raw_event_id)),reason='Completed ingestion handoff')
        count += 1
    return count
