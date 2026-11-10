"""Single-transaction normalization workers: crashes roll back and leave durable jobs pending."""
import argparse
import logging
import time
from datetime import datetime, timezone, timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError, InterfaceError
from app import models as m
from app.database.session import get_engine
from app.core.config import get_settings
from app.ingestion.service import CapacityExceeded
from app.ingestion.worker import backoff
from app.normalization.service import dispatch, execute

log = logging.getLogger(__name__)

def run_one(engine, hook=None):
    identifier = None
    try:
        with Session(engine) as db,db.begin():
            job = db.scalar(select(m.NormalizationJob).where(m.NormalizationJob.status=='pending',
                (m.NormalizationJob.next_retry_at.is_(None)) | (m.NormalizationJob.next_retry_at<=datetime.now(timezone.utc)))
                .order_by(m.NormalizationJob.created_at).limit(1).with_for_update(skip_locked=True))
            if job is None:
                return False
            identifier = job.id
            if hook:
                hook(job)
            execute(db,job)
        return True
    except Exception as exc:
        if identifier is None:
            raise
        retryable = isinstance(exc,(OperationalError,InterfaceError,ConnectionError,TimeoutError,OSError))
        with Session(engine) as db,db.begin():
            job = db.scalar(select(m.NormalizationJob).where(m.NormalizationJob.id==identifier).with_for_update())
            if job.status=='pending':
                job.retry_count += 1
                retryable = isinstance(exc,(OperationalError,InterfaceError,ConnectionError,TimeoutError,OSError))
                job.last_error = 'transient_dependency' if retryable else 'worker_failure'
                db.add(m.AuditEvent(tenant_id=job.tenant_id,actor_id='normalization-worker',actor_type='service',
                    action='normalization.worker_failure',target_type='normalization_jobs',target_id=job.id,
                    after_state={'retry_count':job.retry_count,'code':job.last_error},event_metadata={}))
                if not retryable or job.retry_count>=get_settings().normalization_max_attempts:
                    job.status='failed'
                    job.completed_at=datetime.now(timezone.utc)
                else:
                    job.next_retry_at=datetime.now(timezone.utc)+timedelta(seconds=backoff(job.retry_count))
        log.warning('normalization_worker_failure job_id=%s code=%s',identifier,'transient' if retryable else 'permanent')
        return True


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--once',action='store_true')
    args=parser.parse_args()
    engine=get_engine()
    while True:
        try:
            with Session(engine) as db,db.begin():
                dispatch(db)
            processed=run_one(engine)
        except (OperationalError,InterfaceError,CapacityExceeded):
            # Even when admission is full, drain queued work rather than starving the worker.
            try:
                processed=run_one(engine)
            except (OperationalError,InterfaceError):
                processed=False
            log.warning('normalization_dependency_unavailable')
        if args.once:
            return
        if not processed:
            time.sleep(1)

if __name__=='__main__':
    main()
