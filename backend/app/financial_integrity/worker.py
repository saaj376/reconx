"""Durable Stage 3 worker mode: pin/commit verification atomically; retry safely."""
from datetime import datetime,timezone,timedelta
import logging
from sqlalchemy import select,text
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError,InterfaceError
from app import models as m
from app.core.config import get_settings
from app.ingestion.worker import backoff
from app.reconciliation.service import lock_tenant,audit
from app.financial_integrity.service import execute
from app.services.persistence import TenantContext
log=logging.getLogger(__name__)

def run_one(engine,hook=None):
    identifier=None; started=None
    try:
        with Session(engine) as db,db.begin():
            now=datetime.now(timezone.utc)
            pending=db.scalars(select(m.FinancialVerificationRun).where(m.FinancialVerificationRun.status=='queued',
                m.FinancialVerificationRun.next_retry_at.is_(None)|(m.FinancialVerificationRun.next_retry_at<=now))
                .order_by(m.FinancialVerificationRun.created_at,m.FinancialVerificationRun.id).limit(get_settings().financial_verification_poll_batch)).all()
            job=None
            for observed in pending:
                if not db.scalar(text('SELECT pg_try_advisory_xact_lock(hashtextextended(:tenant,73915005))'),{'tenant':str(observed.tenant_id)}): continue
                job=db.scalar(select(m.FinancialVerificationRun).where(m.FinancialVerificationRun.id==observed.id,m.FinancialVerificationRun.status=='queued').with_for_update(skip_locked=True).execution_options(populate_existing=True))
                if job: break
            if not job: return False
            identifier=job.id; started=datetime.now(timezone.utc)
            execute(db,job,hook)
        return True
    except Exception as exc:
        if identifier is None: raise
        retryable=isinstance(exc,(OperationalError,InterfaceError,ConnectionError,TimeoutError,OSError))
        with Session(engine) as db,db.begin():
            observed=db.get(m.FinancialVerificationRun,identifier); lock_tenant(db,observed.tenant_id)
            job=db.scalar(select(m.FinancialVerificationRun).where(m.FinancialVerificationRun.id==identifier).with_for_update().execution_options(populate_existing=True))
            if job.status=='queued':
                job.started_at=job.started_at or started; job.retry_count+=1
                job.last_error='transient_dependency' if retryable else 'verification_worker_failure'
                if not retryable or job.retry_count>=get_settings().financial_verification_max_attempts:
                    job.status='failed'; job.verification_status='NOT_VERIFIABLE'; job.completed_at=datetime.now(timezone.utc)
                else: job.next_retry_at=datetime.now(timezone.utc)+timedelta(seconds=backoff(job.retry_count))
                audit(db,TenantContext(job.tenant_id,'financial-integrity-worker'),'financial_integrity.worker_failure','financial_verification_runs',job.id,
                    {'status':job.status,'retry_count':job.retry_count,'code':job.last_error})
        log.warning('financial_verification_failure verification_id=%s retryable=%s',identifier,retryable)
        return True
