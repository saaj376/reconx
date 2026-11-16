"""Unified transactional ingestion and explicit, source-specific identity rules."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import PurePath
from uuid import uuid4
from sqlalchemy import select, func, text
from sqlalchemy.dialects.postgresql import insert
from app import models as m
from app.core.config import get_settings
from app.ingestion.payloads import fingerprint, csv_rows, json_rows
from app.services.persistence import TenantContext, RecordNotFound, InvalidOperation


def now():
    return datetime.now(timezone.utc)


class CapacityExceeded(Exception):
    pass


class Ingestion:
    def __init__(self, db, context: TenantContext):
        self.db, self.context = db, context

    def provider(self, provider_id):
        p = self.db.scalar(select(m.Provider).where(m.Provider.id == provider_id,
            m.Provider.tenant_id == self.context.tenant_id, m.Provider.status == 'active'))
        if p is None:
            raise RecordNotFound()
        return p

    def capacity(self, *, import_job=False):
        # Serializes admission across API processes. Worker transitions need no admission lock.
        self.db.execute(text('SELECT pg_advisory_xact_lock(73913003)'))
        count = self.db.scalar(select(func.count()).select_from(m.IngestionJob).where(
            m.IngestionJob.status.in_(['persisted', 'queued', 'processing', 'retry_pending']),
            (m.IngestionJob.source_type != 'event') if import_job else (m.IngestionJob.source_type == 'event')))
        # Separate bounded import/event budgets prevent import admission from starving its child events.
        if count >= get_settings().ingestion_max_pending:
            raise CapacityExceeded()

    def job(self, provider_id, source_type, correlation_id):
        job = m.IngestionJob(id=uuid4(), tenant_id=self.context.tenant_id,
            provider_id=provider_id, source_type=source_type, correlation_id=correlation_id)
        self.db.add(job)
        self.db.flush()
        return job

    def outbox(self, job, available_at=None):
        self.db.add(m.OutboxEvent(tenant_id=job.tenant_id, job_id=job.id,
            generation=job.generation, available_at=available_at or now()))

    def accept(self, provider_id, payload, original_body, source_type, correlation_id,
               *, external_id=None, business_id=None, fingerprint_identity=False,
               file_checksum=None, row_number=None, submission_job_id=None, metadata=None, transport_id=None, source_endpoint=None):
        self.provider(provider_id)
        if not isinstance(payload, dict) or not payload:
            raise InvalidOperation('Event must be a nonempty JSON object')
        digest = fingerprint(payload)
        if external_id is not None:
            if not isinstance(external_id, str) or not 1 <= len(external_id) <= 255:
                raise InvalidOperation('Configured event identifier must be a string of 1 to 255 characters')
            rule, identity = 'provider_event_id', external_id
        elif business_id is not None:
            if not isinstance(business_id, str) or not 1 <= len(business_id) <= 255:
                raise InvalidOperation('Configured business identifier must be a bounded string')
            rule, identity = 'business_id', business_id
        elif file_checksum:
            rule, identity = 'file_row', f'{file_checksum}:{row_number}'
        elif transport_id:
            rule, identity = 'verified_transport', transport_id
        elif fingerprint_identity:
            rule, identity = 'payload_fingerprint', digest
        else:
            rule, identity = 'distinct_submission', str(uuid4())
        self.db.execute(text('SELECT pg_advisory_xact_lock(73913003)'))
        key = sha256(f'{rule}:{identity}'.encode()).hexdigest()
        # Lock BEFORE creating raw evidence; prevents both concurrent registry and Stage 2 raw ID conflicts.
        lock_key = int.from_bytes(sha256(f'{self.context.tenant_id}:{provider_id}:{key}'.encode()).digest()[:8], 'big', signed=True)
        self.db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': lock_key})
        registry = self.db.scalar(select(m.EventRegistry).where(
            m.EventRegistry.tenant_id == self.context.tenant_id, m.EventRegistry.provider_id == provider_id,
            m.EventRegistry.identity_key == key).with_for_update())
        if registry:
            registry.delivery_count += 1
            registry.last_received_at = now()
            outcome = 'duplicate' if registry.payload_hash == digest else 'conflict'
        else:
            self.capacity()
            # Existing Stage 2 evidence may precede Stage 3 registry creation; attach instead of overwriting.
            raw = self.db.scalar(select(m.RawEvent).where(m.RawEvent.tenant_id == self.context.tenant_id,
                m.RawEvent.provider_id == provider_id, m.RawEvent.provider_event_id == external_id)) if external_id else None
            if raw is not None and fingerprint(raw.payload) != digest:
                raise InvalidOperation('Event identity conflicts with preexisting immutable evidence')
            if raw is None:
                raw = m.RawEvent(id=uuid4(), tenant_id=self.context.tenant_id, provider_id=provider_id,
                    provider_event_id=external_id, payload=payload, original_body=original_body.removeprefix("\ufeff"),
                    payload_hash=sha256(original_body.removeprefix("\ufeff").encode("utf-8")).hexdigest(),
                    hash_method="wire_utf8_sha256", source_endpoint=source_endpoint or ('webhook' if source_type == 'webhook' else 'import'),
                    ingestion_method='webhook' if source_type == 'webhook' else 'batch',
                    source_batch_reference=str(submission_job_id) if submission_job_id else None, schema_version='source-v1')
                self.db.add(raw)
                self.db.flush()
            job = self.job(provider_id, 'event', correlation_id)
            registry = m.EventRegistry(id=uuid4(), tenant_id=self.context.tenant_id, provider_id=provider_id,
                external_event_id=external_id, identity_key=key, identity_rule=rule, payload_hash=digest,
                source_type=source_type, raw_event_id=raw.id, job_id=job.id)
            self.db.add(registry)
            self.db.flush()
            self.outbox(job)
            outcome = 'accepted'
        delivery = m.IngestionDelivery(tenant_id=self.context.tenant_id, provider_id=provider_id,
            event_id=registry.id, submission_job_id=submission_job_id, row_number=row_number,
            outcome=outcome, payload_hash=digest, original_body=original_body,
            request_metadata=metadata or {}, correlation_id=correlation_id)
        self.db.add(delivery)
        self.db.flush()
        return registry, outcome

    def import_file(self, provider_id, body, filename, fmt, options, correlation_id):
        self.provider(provider_id)
        settings = get_settings()
        if not body or len(body) > settings.ingestion_max_upload_bytes:
            raise InvalidOperation('Import is empty or exceeds upload size limit')
        if '\\' in filename or '/' in filename or '\x00' in filename or len(filename) > 255:
            raise InvalidOperation('Filename must be a plain name of at most 255 characters')
        if PurePath(filename).suffix.lower() != '.' + fmt:
            raise InvalidOperation(f'Expected .{fmt} filename')
        parser = csv_rows if fmt == 'csv' else json_rows
        # Check initial structure before accepting. Remaining rows are validated independently by worker.
        next(parser(body, options, settings.ingestion_max_batch_rows))
        self.capacity(import_job=True)
        job = self.job(provider_id, fmt, correlation_id)
        source = m.ImportJob(tenant_id=job.tenant_id, job_id=job.id, provider_id=provider_id,
            original_filename=filename, file_checksum=sha256(body).hexdigest(), source_bytes=body,
            format=fmt, options=options)
        self.db.add(source)
        self.outbox(job)
        self.db.flush()
        return job
