"""PostgreSQL durable queue, leased workers and Redis wakeups. No normalization occurs here."""
import argparse
import logging
import random
import time
import threading
from datetime import timedelta
from uuid import uuid4
import redis
from sqlalchemy import select, func, update
from sqlalchemy.exc import OperationalError, InterfaceError
from sqlalchemy.orm import Session
from app import models as m
from app.core.config import get_settings
from app.database.session import get_engine
from app.ingestion.service import Ingestion, now, CapacityExceeded
from app.ingestion.payloads import csv_rows, json_rows, fingerprint
from app.services.persistence import TenantContext, InvalidOperation

log = logging.getLogger(__name__)


def redis_client():
    return redis.Redis.from_url(get_settings().redis_url.get_secret_value(), socket_connect_timeout=1, socket_timeout=1)


def backoff(attempt):
    s = get_settings()
    return random.uniform(0.5, 1.0) * min(s.ingestion_retry_cap_seconds, s.ingestion_retry_base_seconds * 2 ** min(attempt - 1, 20))


def dispatch(engine, limit=100, notifier=None):
    """Publication is a durable DB queue state transition; Redis is only a wakeup hint."""
    count = 0
    with Session(engine) as db, db.begin():
        rows = db.scalars(select(m.OutboxEvent).where(m.OutboxEvent.status == 'pending',
            m.OutboxEvent.available_at <= now()).order_by(m.OutboxEvent.created_at).limit(limit).with_for_update(skip_locked=True)).all()
        for row in rows:
            # Dispatchers and workers use job-before-outbox locks. Skip a busy job to avoid lock inversion.
            job = db.scalar(select(m.IngestionJob).where(m.IngestionJob.id == row.job_id,
                m.IngestionJob.tenant_id == row.tenant_id).with_for_update(skip_locked=True))
            if job is None:
                continue
            if row.generation != job.generation or job.status in ['completed', 'dead_letter', 'failed']:
                row.status = 'consumed'
                continue
            if job.status not in ['persisted', 'retry_pending']:
                continue
            row.status, row.published_at = 'published', now()
            job.status = 'queued'
            db.execute(update(m.EventRegistry).where(m.EventRegistry.job_id == job.id,
                m.EventRegistry.tenant_id == job.tenant_id).values(status='queued'))
            count += 1
    if count:
        try:
            (notifier or (lambda: redis_client().publish('reconx:ingestion:wakeup', 'ready')))()
        except (redis.RedisError, OSError):
            log.warning('ingestion_notification_unavailable')
    return count


def claim(engine):
    with Session(engine) as db, db.begin():
        job = db.scalar(select(m.IngestionJob).where(m.IngestionJob.status == 'queued').order_by(
            func.coalesce(m.IngestionJob.next_retry_at, m.IngestionJob.created_at)).limit(1).with_for_update(skip_locked=True))
        if job is None:
            return None
        job.status = 'processing'
        job.attempt_count += 1
        job.retry_count += 1
        job.started_at = job.started_at or now()
        job.lease_until = now() + timedelta(seconds=get_settings().ingestion_lease_seconds)
        db.add(m.ProcessingAttempt(tenant_id=job.tenant_id, job_id=job.id, attempt=job.attempt_count,
            generation=job.generation, outcome='processing'))
        db.execute(update(m.OutboxEvent).where(m.OutboxEvent.job_id == job.id,
            m.OutboxEvent.tenant_id == job.tenant_id, m.OutboxEvent.generation == job.generation).values(status='consumed'))
        db.execute(update(m.EventRegistry).where(m.EventRegistry.job_id == job.id,
            m.EventRegistry.tenant_id == job.tenant_id).values(status='processing'))
        return job.id, job.attempt_count


def record_failure(db, job, code, retryable):
    s = get_settings()
    terminal = not retryable or job.retry_count >= s.ingestion_max_attempts
    job.status = 'dead_letter' if terminal else 'retry_pending'
    job.last_error = code
    job.lease_until = None
    job.next_retry_at = None if terminal else now() + timedelta(seconds=backoff(job.retry_count))
    job.completed_at = now() if terminal else None
    db.add(m.IngestionError(tenant_id=job.tenant_id, job_id=job.id, attempt=job.attempt_count,
        code=code, message='Processing failed; inspect infrastructure health or source structure.', retryable=retryable))
    attempt = db.scalar(select(m.ProcessingAttempt).where(m.ProcessingAttempt.job_id == job.id,
        m.ProcessingAttempt.tenant_id == job.tenant_id, m.ProcessingAttempt.attempt == job.attempt_count))
    if attempt:
        attempt.outcome, attempt.finished_at = job.status, now()
    db.execute(update(m.EventRegistry).where(m.EventRegistry.job_id == job.id,
        m.EventRegistry.tenant_id == job.tenant_id).values(status=job.status, last_error=code))
    source = db.scalar(select(m.ImportJob).where(m.ImportJob.job_id == job.id, m.ImportJob.tenant_id == job.tenant_id))
    if source and terminal:
        source.status = 'failed'
    if not terminal:
        job.generation += 1
        Ingestion(db, TenantContext(job.tenant_id, 'ingestion-worker')).outbox(job, job.next_retry_at)


def fail(engine, job_id, attempt, code, retryable):
    with Session(engine) as db, db.begin():
        job = db.scalar(select(m.IngestionJob).where(m.IngestionJob.id == job_id).with_for_update())
        if job and job.status == 'processing' and job.attempt_count == attempt:
            record_failure(db, job, code, retryable)


def process(engine, token, hook=None):
    """Commit bounded import chunks; checkpoint and row evidence commit atomically."""
    job_id, attempt = token
    try:
        finished = False
        while not finished:
            with Session(engine) as db, db.begin():
                job = db.scalar(select(m.IngestionJob).where(m.IngestionJob.id == job_id).with_for_update())
                if job.status != 'processing' or job.attempt_count != attempt:
                    return
                if hook:
                    hook(job)
                source = db.scalar(select(m.ImportJob).where(m.ImportJob.tenant_id == job.tenant_id, m.ImportJob.job_id == job.id))
                capacity_wait = False
                if source:
                    source.status = 'processing'
                    service = Ingestion(db, TenantContext(job.tenant_id, 'ingestion-worker'))
                    parser = csv_rows if source.format == 'csv' else json_rows
                    count = 0
                    finished = True
                    for number, payload, original, error in parser(source.source_bytes, source.options, get_settings().ingestion_max_batch_rows):
                        if number <= job.checkpoint:
                            continue
                        if count >= get_settings().ingestion_chunk_rows:
                            finished = False
                            break
                        outcome = 'rejected'
                        if error is None:
                            try:
                                with db.begin_nested():
                                    policy = get_settings().webhook_policies.get(str(job.provider_id), {})
                                    field = policy.get('event_id_field')
                                    business = policy.get('business_id_field')
                                    _, outcome = service.accept(job.provider_id, payload, original, source.format,
                                        job.correlation_id, external_id=payload.get(field) if field else None,
                                        business_id=payload.get(business) if business else None,
                                        file_checksum=source.file_checksum, row_number=number, submission_job_id=job.id)
                                    if outcome == 'conflict':
                                        error = 'Stable identity was reused with a different payload'
                            except CapacityExceeded:
                                # Commit earlier rows/checkpoint and let child jobs drain before resuming.
                                capacity_wait = True
                                finished = False
                                break
                            except InvalidOperation as exc:
                                error = str(exc)
                        if error:
                            db.add(m.IngestionError(tenant_id=job.tenant_id, job_id=job.id,
                                row_number=number, attempt=attempt, code='invalid_row', message=error, retryable=False))
                            if outcome == 'rejected':
                                db.add(m.IngestionDelivery(tenant_id=job.tenant_id, provider_id=job.provider_id,
                                    submission_job_id=job.id, row_number=number, outcome='rejected',
                                    payload_hash=fingerprint(payload if payload is not None else original),
                                    original_body=original, correlation_id=job.correlation_id))
                        source.total_rows += 1
                        if outcome == 'accepted':
                            source.accepted_rows += 1
                        elif outcome == 'duplicate':
                            source.duplicate_rows += 1
                        else:
                            source.rejected_rows += 1
                        job.checkpoint = number
                        count += 1
                    if finished:
                        source.status = 'completed_with_warnings' if source.rejected_rows else 'completed'
                else:
                    # Stage 3 ends here: source is durably available for a future normalization consumer.
                    finished = True
                job.lease_until = now() + timedelta(seconds=get_settings().ingestion_lease_seconds)
                if capacity_wait:
                    job.status = 'retry_pending'
                    job.retry_count -= 1  # Backpressure does not consume the infrastructure failure budget.
                    job.lease_until = None
                    job.next_retry_at = now() + timedelta(seconds=1)
                    job.generation += 1
                    Ingestion(db, TenantContext(job.tenant_id, 'ingestion-worker')).outbox(job, job.next_retry_at)
                    db.execute(update(m.ProcessingAttempt).where(m.ProcessingAttempt.job_id == job.id,
                        m.ProcessingAttempt.tenant_id == job.tenant_id, m.ProcessingAttempt.attempt == attempt).values(
                        outcome='capacity_wait', finished_at=now()))
                    return
                if finished:
                    job.status = 'completed'
                    job.completed_at = job.last_success_at = now()
                    job.lease_until = job.next_retry_at = None
                    job.last_error = None
                    db.execute(update(m.EventRegistry).where(m.EventRegistry.job_id == job.id,
                        m.EventRegistry.tenant_id == job.tenant_id).values(status='completed', last_error=None))
                    db.execute(update(m.ProcessingAttempt).where(m.ProcessingAttempt.job_id == job.id,
                        m.ProcessingAttempt.tenant_id == job.tenant_id, m.ProcessingAttempt.attempt == attempt).values(
                        outcome='completed', finished_at=now()))
                    log.info('ingestion_completed job_id=%s correlation_id=%s attempt=%s', job.id, job.correlation_id, attempt)
    except Exception as exc:
        retryable = isinstance(exc, (OperationalError, InterfaceError, ConnectionError, TimeoutError, OSError, CapacityExceeded))
        code = 'transient_dependency' if retryable else 'permanent_processing_failure'
        try:
            fail(engine, job_id, attempt, code, retryable)
        except (OperationalError, InterfaceError):
            # Durable lease remains for recovery once PostgreSQL returns.
            log.error('ingestion_failure_record_unavailable job_id=%s', job_id)


def recover(engine, limit=100):
    """Repeated safe sweeps; active row locks fence workers from stale lease recovery."""
    with Session(engine) as db, db.begin():
        rows = db.scalars(select(m.IngestionJob).where(m.IngestionJob.status == 'processing',
            m.IngestionJob.lease_until < now()).limit(limit).with_for_update(skip_locked=True)).all()
        for job in rows:
            record_failure(db, job, 'worker_lease_expired', True)
        return len(rows)


def replay(db, context, job_id, request_key, reason):
    job = db.scalar(select(m.IngestionJob).where(m.IngestionJob.id == job_id,
        m.IngestionJob.tenant_id == context.tenant_id).with_for_update())
    if job is None:
        from app.services.persistence import RecordNotFound
        raise RecordNotFound()
    old = db.scalar(select(m.ReplayRecord).where(m.ReplayRecord.tenant_id == context.tenant_id,
        m.ReplayRecord.job_id == job_id, m.ReplayRecord.request_key == request_key))
    if old:
        return old
    if job.status not in ['dead_letter', 'failed', 'completed']:
        raise InvalidOperation('Replay requires a terminal job')
    Ingestion(db, context).capacity(import_job=job.source_type != 'event')
    job.generation += 1
    job.status, job.last_error, job.completed_at = 'persisted', None, None
    # Lifetime attempt count remains auditable; each replay gets a fresh bounded retry budget.
    job.next_retry_at = None
    job.retry_count = 0
    record = m.ReplayRecord(tenant_id=context.tenant_id, job_id=job_id, request_key=request_key,
        actor_id=context.actor_id, reason=reason, generation=job.generation)
    db.add(record)
    Ingestion(db, context).outbox(job)
    db.execute(update(m.EventRegistry).where(m.EventRegistry.job_id == job.id,
        m.EventRegistry.tenant_id == job.tenant_id).values(status='persisted', last_error=None))
    db.flush()
    return record


def heartbeat(stop):
    """Keep liveness independent of long import transactions and slow dependencies."""
    while not stop.is_set():
        try:
            redis_client().set('reconx:ingestion:worker', 'alive', ex=30)
        except (redis.RedisError, OSError):
            pass
        stop.wait(5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['worker', 'dispatcher', 'recovery', 'reconciliation', 'financial-integrity', 'assessment', 'provider-sync', 'investigation'])
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    engine = get_engine()
    subscription = None
    if args.mode == 'worker':
        threading.Thread(target=heartbeat, args=(threading.Event(),), daemon=True).start()
        try:
            subscription = redis_client().pubsub()
            subscription.subscribe('reconx:ingestion:wakeup')
        except redis.RedisError:
            subscription = None
    while True:
        try:
            if args.mode == 'investigation':
                from app.ai_investigator.worker import run_one
                if run_one(engine) and not args.once:
                    continue
            elif args.mode == 'provider-sync':
                from app.connectors.worker import run_one
                if run_one(engine) and not args.once:
                    continue
            elif args.mode == 'assessment':
                from app.trust_engine.worker import run_one
                if run_one(engine) and not args.once:
                    continue
            elif args.mode == 'financial-integrity':
                from app.financial_integrity.worker import run_one
                if run_one(engine) and not args.once:
                    continue
            elif args.mode == 'reconciliation':
                from app.reconciliation.worker import run_one
                if run_one(engine) and not args.once:
                    continue
            elif args.mode == 'dispatcher':
                dispatch(engine)
            elif args.mode == 'recovery':
                recover(engine)
            else:
                try:
                    redis_client().set('reconx:ingestion:worker', 'alive', ex=30)
                except redis.RedisError:
                    pass
                token = claim(engine)
                if token:
                    process(engine, token)
                    if not args.once:
                        continue
            if args.once:
                return
        except (OperationalError, InterfaceError, redis.RedisError):
            log.warning('ingestion_dependency_unavailable mode=%s', args.mode)
        if subscription:
            try:
                subscription.get_message(timeout=1)
            except redis.RedisError:
                subscription = None
        else:
            time.sleep(1)

if __name__ == '__main__':
    main()
