"""Page-at-a-time durable acquisition. Row locks release automatically on process death."""
from datetime import timedelta
from sqlalchemy import select, or_
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError, InterfaceError
from app import models as m
from app.connectors.base import ProviderError
from app.connectors.service import adapter_for, accept_page, now
from app.ingestion.service import CapacityExceeded


def run_one(engine, factory=adapter_for, hook=None):
    identifier = None
    try:
        with Session(engine) as db, db.begin():
            # Connection lock serializes its pages and disconnect/configuration changes.
            connection = db.scalar(select(m.ProviderConnection).join(m.Provider,m.Provider.id==m.ProviderConnection.provider_id).join(m.Tenant,m.Tenant.id==m.ProviderConnection.tenant_id).where(
                m.ProviderConnection.status!='DISCONNECTED',m.Provider.status=='active',m.Tenant.status=='active',
                select(m.ProviderSync.id).where(m.ProviderSync.connection_id==m.ProviderConnection.id,
                    m.ProviderSync.tenant_id==m.ProviderConnection.tenant_id,
                    m.ProviderSync.status.in_(['PENDING','RUNNING']),
                    or_(m.ProviderSync.next_retry_at.is_(None),m.ProviderSync.next_retry_at<=now())).exists())
                .order_by(m.ProviderConnection.created_at).limit(1).with_for_update(skip_locked=True,of=m.ProviderConnection))
            if connection is None:return False
            tenant = db.get(m.Tenant,connection.tenant_id)
            provider = db.get(m.Provider,connection.provider_id)
            if not tenant or tenant.status!='active' or not provider or provider.status!='active':
                return False
            job = db.scalar(select(m.ProviderSync).where(m.ProviderSync.connection_id==connection.id,
                m.ProviderSync.tenant_id==connection.tenant_id,m.ProviderSync.status.in_(['PENDING','RUNNING']),
                or_(m.ProviderSync.next_retry_at.is_(None),m.ProviderSync.next_retry_at<=now()))
                .order_by(m.ProviderSync.created_at).limit(1).with_for_update(skip_locked=True))
            if job is None:return False
            identifier=job.id
            job.status='RUNNING';job.started_at=job.started_at or now()
            adapter = factory(connection)
            try:
                page = adapter.transactions(job.requested_start,job.requested_end,job.checkpoint) if job.kind=='transactions' else adapter.balances() if job.kind=='balances' else adapter.retrieve(job.kind,job.resource_id)
                accept_page(db,job,adapter,page)
            finally:
                adapter.close()
            if hook:hook(db,job)
            job.last_error=None;job.next_retry_at=None;job.retry_count=0
            if job.checkpoint>page.total_pages:
                job.status='COMPLETED_WITH_WARNINGS' if job.rejected else 'COMPLETED'
                job.completed_at=now()
                if job.kind=='transactions':
                    connection.last_successful_sync=max(connection.last_successful_sync or job.requested_end,job.requested_end)
            connection.last_sync_status=job.status
        return True
    except Exception as exc:
        if identifier is None:raise
        retryable = isinstance(exc,(OperationalError,InterfaceError,CapacityExceeded)) or isinstance(exc,ProviderError) and exc.retryable
        code = exc.code if isinstance(exc,ProviderError) else 'dependency_unavailable' if retryable else 'sync_worker_failure'
        with Session(engine) as db, db.begin():
            reference = db.get(m.ProviderSync,identifier)
            connection = db.scalar(select(m.ProviderConnection).where(m.ProviderConnection.id==reference.connection_id).with_for_update())
            job = db.scalar(select(m.ProviderSync).where(m.ProviderSync.id==identifier).with_for_update())
            if job.status not in ('PENDING','RUNNING'):return True
            job.retry_count+=1;job.last_error=code;job.failed+=1;job.started_at=job.started_at or now()
            if retryable and job.retry_count<5:
                job.status='PENDING'
                job.next_retry_at=now()+timedelta(seconds=max(min(300,2**job.retry_count),getattr(exc,'retry_after',0)))
            else:
                job.status='FAILED';job.completed_at=now()
            connection.last_sync_status=job.status
        return True
