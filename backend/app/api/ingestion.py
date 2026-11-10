"""Tenant-scoped Stage 3 APIs. Uses the existing opt-in development operator access boundary."""
import logging
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Request, UploadFile, File, Form, Query, HTTPException, Response
from sqlalchemy import select, func, text
from sqlalchemy.orm import Session
from app import models as m
from app.api.access import development_context
from app.database.session import get_db
from app.core.config import get_settings
from app.services.persistence import TenantContext, RecordNotFound, InvalidOperation
from app.ingestion.service import Ingestion, now
from app.ingestion.payloads import parse_json
from app.ingestion.verification import verify
from app.ingestion.worker import replay, redis_client
from app.schemas.ingestion import (ImportOptions, JobView, ImportView, EventView, DeliveryView,
    ErrorView, ReplayRequest, ReplayView, Accepted, Page, QueueStatus, Metrics, IngestionHealth, AttemptView)

router = APIRouter(prefix='/ingestion', tags=['ingestion'], dependencies=[Depends(development_context)])
webhooks = APIRouter(tags=['webhooks'])
log = logging.getLogger(__name__)


def scoped(db, ctx, model, record_id):
    row = db.scalar(select(model).where(model.tenant_id == ctx.tenant_id, model.id == record_id))
    if row is None:
        raise RecordNotFound()
    return row


def job_view(db, job):
    view = JobView.model_validate(job)
    source = db.scalar(select(m.ImportJob).where(m.ImportJob.tenant_id == job.tenant_id, m.ImportJob.job_id == job.id))
    if source:
        view.import_job = ImportView.model_validate(source)
    return view


def page(db, ctx, model, view, limit, offset, *clauses):
    predicates = [model.tenant_id == ctx.tenant_id, *clauses]
    total = db.scalar(select(func.count()).select_from(model).where(*predicates))
    rows = db.scalars(select(model).where(*predicates).order_by(model.created_at, model.id).limit(limit).offset(offset)).all()
    return dict(items=[job_view(db, row) if model is m.IngestionJob else view.model_validate(row) for row in rows],
        total=total, limit=limit, offset=offset)

async def read_upload(file):
    limit = get_settings().ingestion_max_upload_bytes
    body = bytearray()
    while chunk := await file.read(min(65536, limit + 1 - len(body))):
        body.extend(chunk)
        if len(body) > limit:
            raise HTTPException(413, 'Upload exceeds configured size limit')
    return bytes(body)

async def import_upload(fmt, provider_id, file, options, ctx, db):
    try:
        settings = ImportOptions.model_validate(parse_json(options))
    except ValueError as exc:
        raise InvalidOperation('Invalid import options') from exc
    body = await read_upload(file)
    job = Ingestion(db, ctx).import_file(provider_id, body, file.filename or f'upload.{fmt}',
        fmt, settings.model_dump(), uuid4())
    db.commit()
    return job_view(db, job)

@router.post('/csv', response_model=JobView, status_code=202)
async def csv_import(provider_id: UUID = Form(...), file: UploadFile = File(...), options: str = Form('{}'),
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    return await import_upload('csv', provider_id, file, options, ctx, db)

@router.post('/json', response_model=JobView, status_code=202)
async def json_import(request: Request, provider_id: UUID = Query(...), records_key: str | None = Query(None, max_length=255),
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    # Supports raw JSON single/array/structured bodies and JSON multipart file uploads.
    if request.headers.get('content-type', '').startswith('multipart/form-data'):
        async with request.form(max_files=1, max_fields=1, max_part_size=65536) as form:
            file = form.get('file')
            if file is None or not hasattr(file, 'read'):
                raise InvalidOperation('Expected JSON file upload')
            body = await read_upload(file)
            filename = file.filename or 'upload.json'
    else:
        body = await limited_body(request)
        filename = 'request.json'
    job = Ingestion(db, ctx).import_file(provider_id, body, filename, 'json',
        ImportOptions(records_key=records_key).model_dump(), uuid4())
    db.commit()
    return job_view(db, job)

async def limited_body(request):
    limit = get_settings().ingestion_max_upload_bytes
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise HTTPException(413, 'Request exceeds configured size limit')
    return bytes(body)

@router.get('/jobs', response_model=Page[JobView])
def jobs(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
    status: str | None = None, provider_id: UUID | None = None, source_type: str | None = None,
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    filters = [getattr(m.IngestionJob, key) == value for key, value in
        [('status', status), ('provider_id', provider_id), ('source_type', source_type)] if value is not None]
    return page(db, ctx, m.IngestionJob, JobView, limit, offset, *filters)

@router.get('/jobs/{job_id}', response_model=JobView)
def job_detail(job_id: UUID, ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    return job_view(db, scoped(db, ctx, m.IngestionJob, job_id))

@router.get('/jobs/{job_id}/errors', response_model=Page[ErrorView])
def job_errors(job_id: UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    scoped(db, ctx, m.IngestionJob, job_id)
    return page(db, ctx, m.IngestionError, ErrorView, limit, offset, m.IngestionError.job_id == job_id)

@router.get('/jobs/{job_id}/attempts', response_model=Page[AttemptView])
def job_attempts(job_id: UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    scoped(db, ctx, m.IngestionJob, job_id)
    return page(db, ctx, m.ProcessingAttempt, AttemptView, limit, offset, m.ProcessingAttempt.job_id == job_id)

@router.get('/jobs/{job_id}/events', response_model=Page[EventView])
def job_events(job_id: UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    scoped(db, ctx, m.IngestionJob, job_id)
    ids = select(m.IngestionDelivery.event_id).where(m.IngestionDelivery.tenant_id == ctx.tenant_id,
        m.IngestionDelivery.submission_job_id == job_id)
    return page(db, ctx, m.EventRegistry, EventView, limit, offset,
        (m.EventRegistry.job_id == job_id) | m.EventRegistry.id.in_(ids))

@router.get('/events', response_model=Page[EventView])
def events(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), status: str | None = None,
    provider_id: UUID | None = None, ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    filters = [getattr(m.EventRegistry, key) == value for key, value in [('status', status), ('provider_id', provider_id)] if value is not None]
    return page(db, ctx, m.EventRegistry, EventView, limit, offset, *filters)

@router.get('/events/{event_id}', response_model=EventView)
def event_detail(event_id: UUID, ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    return scoped(db, ctx, m.EventRegistry, event_id)

@router.get('/events/{event_id}/deliveries', response_model=Page[DeliveryView])
def deliveries(event_id: UUID, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    scoped(db, ctx, m.EventRegistry, event_id)
    return page(db, ctx, m.IngestionDelivery, DeliveryView, limit, offset, m.IngestionDelivery.event_id == event_id)

@router.post('/jobs/{job_id}/replay', response_model=ReplayView, status_code=202)
def job_replay(job_id: UUID, data: ReplayRequest, ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    result = replay(db, ctx, job_id, data.request_key, data.reason)
    db.commit()
    return result

@router.post('/events/{event_id}/replay', response_model=ReplayView, status_code=202)
def event_replay(event_id: UUID, data: ReplayRequest, ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    event = scoped(db, ctx, m.EventRegistry, event_id)
    return job_replay(event.job_id, data, ctx, db)

@router.get('/dead-letter', response_model=Page[JobView])
def dead_letter(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    return page(db, ctx, m.IngestionJob, JobView, limit, offset, m.IngestionJob.status == 'dead_letter')

def queue_data(db, ctx):
    counts = dict(db.execute(select(m.IngestionJob.status, func.count()).where(
        m.IngestionJob.tenant_id == ctx.tenant_id).group_by(m.IngestionJob.status)).all())
    last = db.scalar(select(func.max(m.IngestionJob.last_success_at)).where(m.IngestionJob.tenant_id == ctx.tenant_id))
    try:
        available = bool(redis_client().ping())
    except Exception:
        available = False
    # Heartbeats are written by the worker process, including while idle.
    try:
        healthy = bool(redis_client().exists('reconx:ingestion:worker'))
    except Exception:
        healthy = False
    return QueueStatus(pending=counts.get('persisted', 0), queued=counts.get('queued', 0), processing=counts.get('processing', 0),
        retry_pending=counts.get('retry_pending', 0), dead_letter=counts.get('dead_letter', 0),
        redis_available=available, worker_healthy=healthy, last_success_at=last)

@router.get('/queue-status', response_model=QueueStatus)
def queue_status(ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    return queue_data(db, ctx)

@router.get('/health', response_model=IngestionHealth)
def health(ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    db.execute(text('SELECT 1'))
    queue = queue_data(db, ctx)
    return IngestionHealth(database=True, redis=queue.redis_available, worker=queue.worker_healthy)

@router.get('/metrics', response_model=Metrics)
def metrics(ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)):
    counts = dict(db.execute(select(m.IngestionDelivery.outcome, func.count()).where(
        m.IngestionDelivery.tenant_id == ctx.tenant_id).group_by(m.IngestionDelivery.outcome)).all())
    queue = queue_data(db, ctx)
    failed = db.scalar(select(func.count()).select_from(m.IngestionError).where(m.IngestionError.tenant_id == ctx.tenant_id))
    retries = db.scalar(select(func.count()).select_from(m.ProcessingAttempt).where(
        m.ProcessingAttempt.tenant_id == ctx.tenant_id, m.ProcessingAttempt.outcome == 'retry_pending'))
    latency = db.scalar(select(func.avg(func.extract('epoch', m.IngestionJob.completed_at - m.IngestionJob.created_at))).where(
        m.IngestionJob.tenant_id == ctx.tenant_id, m.IngestionJob.status == 'completed'))
    imports = dict(db.execute(select(m.ImportJob.status, func.count()).where(m.ImportJob.tenant_id == ctx.tenant_id).group_by(m.ImportJob.status)).all())
    return Metrics(received=sum(counts.values()), accepted=counts.get('accepted', 0), duplicates=counts.get('duplicate', 0),
        rejected=counts.get('rejected', 0) + counts.get('conflict', 0), failed_attempts=failed, retry_count=retries,
        dead_letter_count=queue.dead_letter, average_processing_seconds=latency,
        import_completion_rate=(imports.get('completed', 0) + imports.get('completed_with_warnings', 0)) / sum(imports.values()) if imports else None,
        queue_depth=queue.pending + queue.queued + queue.retry_pending, last_success_at=queue.last_success_at)

@webhooks.post('/webhooks/{provider_id}', response_model=Accepted, status_code=202)
async def webhook(provider_id: UUID, request: Request, response: Response, db: Session = Depends(get_db)):
    provider = db.scalar(select(m.Provider).where(m.Provider.id == provider_id, m.Provider.status == 'active'))
    if provider is None:
        raise RecordNotFound()
    tenant = db.get(m.Tenant, provider.tenant_id)
    if tenant is None or tenant.status != 'active':
        raise HTTPException(403, 'Provider tenant is unavailable')
    if request.headers.get('x-tenant-id'):
        raise HTTPException(400, 'Tenant selection is server configured')
    body = await limited_body(request)
    policy = get_settings().webhook_policies.get(str(provider_id), {})
    transport_id = verify(body, request.headers, policy)
    payload = parse_json(body)
    if not isinstance(payload, dict) or not payload:
        raise InvalidOperation('Webhook payload must be a nonempty object')
    # Body tenant fields remain untrusted evidence; they never select a tenant.
    event_field, business_field = policy.get('event_id_field'), policy.get('business_id_field')
    correlation = uuid4()
    event, outcome = Ingestion(db, TenantContext(provider.tenant_id, 'webhook')).accept(provider_id,
        payload, body.decode('utf-8'), 'webhook', correlation,
        external_id=payload.get(event_field) if event_field else None,
        business_id=payload.get(business_field) if business_field else None,
        fingerprint_identity=bool(policy.get('fingerprint_identity', False)), transport_id=transport_id,
        metadata={'content_type': request.headers.get('content-type', '')[:100], 'verified': transport_id is not None})
    db.commit()  # Successful response is possible only after raw + registry + outbox are durable.
    response.status_code = 200 if outcome == 'duplicate' else 409 if outcome == 'conflict' else 202
    response.headers['X-Correlation-ID'] = str(correlation)
    log.info('webhook_received event_id=%s correlation_id=%s outcome=%s', event.id, correlation, outcome)
    return Accepted(event_id=event.id, job_id=event.job_id, outcome=outcome)
