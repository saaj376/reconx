"""Stage 3 worker extension: durable queued runs, atomic rollback and bounded retry recovery."""
import logging
from datetime import datetime,timezone,timedelta
from sqlalchemy import select,text
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError,InterfaceError
from app import models as m
from app.core.config import get_settings
from app.ingestion.worker import backoff
from app.reconciliation.service import execute,lock_tenant,audit
from app.services.persistence import TenantContext

log=logging.getLogger(__name__)

def run_one(engine,hook=None):
    identifier=None
    attempt_started=None
    try:
        with Session(engine) as db,db.begin():
            now=datetime.now(timezone.utc)
            pending=db.scalars(select(m.ReconciliationExecution).where(m.ReconciliationExecution.status=='queued',
                (m.ReconciliationExecution.next_retry_at.is_(None))|(m.ReconciliationExecution.next_retry_at<=now))
                .order_by(m.ReconciliationExecution.created_at,m.ReconciliationExecution.id).limit(get_settings().reconciliation_poll_batch)).all()
            job=None
            for observed in pending:
                # Never block every replica behind a busy tenant's oldest queued transaction.
                if not db.scalar(text('SELECT pg_try_advisory_xact_lock(hashtextextended(:tenant,73915005))'),{'tenant':str(observed.tenant_id)}):
                    continue
                job=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.id==observed.id,
                    m.ReconciliationExecution.status=='queued').with_for_update(skip_locked=True).execution_options(populate_existing=True))
                if job is not None:
                    break
            if job is None: return False
            identifier=job.id
            attempt_started=datetime.now(timezone.utc)
            execute(db,job,hook=hook)
        return True
    except Exception as exc:
        if identifier is None: raise
        retryable=isinstance(exc,(OperationalError,InterfaceError,ConnectionError,TimeoutError,OSError))
        with Session(engine) as db,db.begin():
            observed=db.get(m.ReconciliationExecution,identifier)
            lock_tenant(db,observed.tenant_id)
            job=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.id==identifier).with_for_update().execution_options(populate_existing=True))
            if job.status=='queued':
                job.started_at=job.started_at or attempt_started
                job.retry_count+=1; job.last_error='transient_dependency' if retryable else 'execution_failure'
                if not retryable or job.retry_count>=get_settings().reconciliation_max_attempts:
                    job.status='failed'; job.completed_at=datetime.now(timezone.utc)
                else: job.next_retry_at=datetime.now(timezone.utc)+timedelta(seconds=backoff(job.retry_count))
                audit(db,TenantContext(job.tenant_id,'reconciliation-worker'),'reconciliation.worker_failure','reconciliation_runs',job.reconciliation_run_id,
                    {'code':job.last_error,'attempt':job.retry_count,'status':job.status})
        log.warning('reconciliation_failure job_id=%s retryable=%s',identifier,retryable)
        return True
