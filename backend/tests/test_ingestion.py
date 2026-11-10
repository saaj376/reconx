"""Stage 3 tests exercise real PostgreSQL locking, durable queue state, Redis and API boundaries."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from hmac import new
import os
from pathlib import Path
import threading
import time
from uuid import uuid4
import pytest
import redis
import simplejson
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from app import models as m
from app.core.config import get_settings, Settings
from app.database.session import get_db
from app.main import create_app
from app.ingestion.payloads import parse_json, csv_rows, json_rows, fingerprint
from app.ingestion.service import Ingestion, now, CapacityExceeded
from app.ingestion.worker import dispatch, claim, process, recover, replay, backoff, redis_client
from app.services.persistence import TenantContext, InvalidOperation, RecordNotFound

@pytest.fixture(scope='module')
def engine():
    if os.getenv('RUN_DB_TESTS') != '1':
        pytest.skip('Requires PostgreSQL: RUN_DB_TESTS=1')
    root = create_engine(get_settings().database_url)
    schema = 'ingestion_test_' + uuid4().hex
    with root.begin() as db:
        db.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(get_settings().database_url, connect_args={'options': f'-csearch_path={schema}'},
        json_serializer=lambda v: simplejson.dumps(v, use_decimal=True),
        json_deserializer=lambda v: simplejson.loads(v, use_decimal=True))
    try:
        with engine.begin() as db:
            cfg = Config(str(Path(__file__).resolve().parents[1] / 'alembic.ini'))
            cfg.attributes['connection'] = db
            command.upgrade(cfg, 'head')
        yield engine
    finally:
        engine.dispose()
        with root.begin() as db:
            db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        root.dispose()

@pytest.fixture
def world(engine):
    tenant_id, other_id, provider_id = uuid4(), uuid4(), uuid4()
    with Session(engine) as db, db.begin():
        db.add_all([m.Tenant(id=tenant_id, display_name='Ingestion', slug='t-'+tenant_id.hex),
                    m.Tenant(id=other_id, display_name='Other', slug='t-'+other_id.hex)])
        db.flush()
        db.add(m.Provider(id=provider_id, tenant_id=tenant_id, name='generic', provider_type='test', adapter_type='generic'))
    yield TenantContext(tenant_id, 'test-operator'), other_id, provider_id
    # Keep immutable evidence; terminate unfinished work so subsequent tests have isolated queue state.
    with Session(engine) as db, db.begin():
        db.execute(update(m.IngestionJob).where(m.IngestionJob.tenant_id == tenant_id).values(status='completed'))
        db.execute(update(m.OutboxEvent).where(m.OutboxEvent.tenant_id == tenant_id).values(status='consumed'))

def accept(engine, ctx, provider, payload=None, **kwargs):
    payload = payload or {'amount': '001.2300', 'currency': 'USD'}
    with Session(engine) as db, db.begin():
        event, outcome = Ingestion(db, ctx).accept(provider, payload, simplejson.dumps(payload, use_decimal=True),
            'webhook', uuid4(), **kwargs)
        return event.id, event.job_id, outcome

def submit(engine, ctx, provider, body, fmt='csv', options=None):
    with Session(engine) as db, db.begin():
        return Ingestion(db, ctx).import_file(provider, body, 'source.'+fmt, fmt, options or {}, uuid4()).id

def drain(engine):
    for _ in range(1000):
        dispatch(engine)
        token = claim(engine)
        if token is None:
            return
        process(engine, token)
    pytest.fail('Queue did not drain')

def counts(engine, ctx):
    with Session(engine) as db:
        return {model.__name__: db.scalar(select(func.count()).select_from(model).where(model.tenant_id == ctx.tenant_id))
            for model in [m.RawEvent, m.EventRegistry, m.IngestionDelivery, m.FinancialEvent]}

@pytest.mark.parametrize('body', [b'{', b'NaN', b'{"a":1,"a":2}', b'\xff'])
def test_invalid_json(body):
    with pytest.raises(InvalidOperation):
        parse_json(body)

def test_decimal_fingerprints_and_structure():
    value = parse_json(b'{"n":0.12345678901234567890123456789,"a":"001.20"}')
    assert value['n'] == Decimal('0.12345678901234567890123456789')
    assert value['a'] == '001.20'
    assert fingerprint(value) == fingerprint(dict(reversed(list(value.items()))))
    assert len(list(json_rows(b'{"records":[{"id":"1"}]}', {'records_key':'records'}, 5))) == 1
    assert list(json_rows(b'[{},2,{"id":"ok"}]', {}, 5))[1][3]

@pytest.mark.parametrize('body,options', [(b'', {}), (b'a,a\n1,2', {}), (b',b\n1,2', {}),
    (b'a,b\n1,2', {'required_columns':['c']}), (b'a,b\n1,2', {'allowed_columns':['a']})])
def test_bad_csv_headers(body, options):
    with pytest.raises(InvalidOperation):
        list(csv_rows(body, options, 10))

def test_bom_malformed_csv_and_values():
    rows = list(csv_rows(b'\xef\xbb\xbfamount,currency\n001.2300,usd\n1\n"unterminated', {}, 20))
    assert rows[0][1] == {'amount':'001.2300', 'currency':'usd'}
    assert rows[1][3] and rows[2][3]

def test_backoff_bounded():
    for n in range(1,30):
        assert 0 < backoff(n) <= get_settings().ingestion_retry_cap_seconds

def test_three_deliveries_and_identity_conflict(engine, world):
    ctx, _, provider = world
    results = [accept(engine, ctx, provider, external_id='stable') for _ in range(3)]
    assert [r[2] for r in results] == ['accepted', 'duplicate', 'duplicate']
    assert len({r[0] for r in results}) == 1
    conflict = accept(engine, ctx, provider, {'amount':'999'}, external_id='stable')
    assert conflict[2] == 'conflict'
    assert counts(engine, ctx) == dict(RawEvent=1, EventRegistry=1, IngestionDelivery=4, FinancialEvent=0)
    with Session(engine) as db:
        e = db.get(m.EventRegistry, results[0][0])
        assert e.delivery_count == 4
        assert db.get(m.RawEvent, e.raw_event_id).payload['amount'] == '001.2300'

def test_concurrent_deliveries(engine, world):
    ctx, _, provider = world
    barrier = threading.Barrier(8)
    def delivery(_):
        barrier.wait()
        return accept(engine, ctx, provider, external_id='concurrent')
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(delivery, range(8)))
    assert sum(r[2] == 'accepted' for r in results) == 1
    assert counts(engine, ctx)['RawEvent'] == 1
    assert counts(engine, ctx)['IngestionDelivery'] == 8

def test_missing_identity_keeps_identical_events(engine, world):
    ctx, _, provider = world
    assert accept(engine, ctx, provider)[0] != accept(engine, ctx, provider)[0]
    assert accept(engine, ctx, provider, business_id='business')[0] == accept(engine, ctx, provider, business_id='business')[0]
    assert accept(engine, ctx, provider, fingerprint_identity=True)[0] == accept(engine, ctx, provider, fingerprint_identity=True)[0]

@pytest.mark.parametrize('fmt,body,accepted,rejected', [
    ('csv', b'amount,currency\n1.00,USD\n1.00,USD\nbad\n2.00,EUR\n', 3, 1),
    ('json', b'[{"amount":1.2345678901234567890123456789},{},42,{"id":"b"}]', 2, 2),
    ('json', b'{"amount":"001.2300"}', 1, 0)])
def test_import_partial_and_repeat(engine, world, fmt, body, accepted, rejected):
    ctx, _, provider = world
    first = submit(engine, ctx, provider, body, fmt)
    drain(engine)
    second = submit(engine, ctx, provider, body, fmt)
    drain(engine)
    with Session(engine) as db:
        sources = [db.scalar(select(m.ImportJob).where(m.ImportJob.job_id == id)) for id in [first, second]]
        assert sources[0].accepted_rows == accepted and sources[0].rejected_rows == rejected
        assert sources[1].accepted_rows == 0 and sources[1].duplicate_rows == accepted
        assert sources[1].source_bytes == body
        assert db.get(m.IngestionJob, first).status == 'completed'
    assert counts(engine, ctx)['RawEvent'] == accepted
    assert counts(engine, ctx)['FinancialEvent'] == 0

@pytest.mark.parametrize('fmt', ['csv', 'json'])
def test_large_import_checkpoints(engine, world, monkeypatch, fmt):
    ctx, _, provider = world
    monkeypatch.setattr(get_settings(), 'ingestion_chunk_rows', 7)
    body = ('amount,currency\n' + ''.join(f'{i}.00,USD\n' for i in range(210))).encode()
    if fmt == 'json':
        body = simplejson.dumps([{'amount':f'{i}.00', 'currency':'USD'} for i in range(210)]).encode()
    job_id = submit(engine, ctx, provider, body, fmt)
    dispatch(engine)
    token = claim(engine)
    chunks = []
    def crash(job):
        chunks.append(job.checkpoint)
        if job.checkpoint >= 14:
            raise ConnectionError('injected')
    process(engine, token, hook=crash)
    with Session(engine) as db, db.begin():
        job = db.get(m.IngestionJob, job_id)
        assert job.checkpoint == 14 and job.status == 'retry_pending'
        db.execute(update(m.OutboxEvent).where(m.OutboxEvent.job_id == job_id,
            m.OutboxEvent.status == 'pending').values(available_at=now()))
    drain(engine)
    assert counts(engine, ctx)['RawEvent'] == 210
    with Session(engine) as db:
        assert db.scalar(select(m.ImportJob).where(m.ImportJob.job_id == job_id)).total_rows == 210

def test_immutable_sources_and_tenant_fks(engine, world):
    ctx, other, provider = world
    event_id, job_id, _ = accept(engine, ctx, provider, external_id='immutability')
    import_id = submit(engine, ctx, provider, b'a,b\n1,2')
    with Session(engine) as db:
        raw_id = db.get(m.EventRegistry, event_id).raw_event_id
        for model, clause, changes in [(m.RawEvent, m.RawEvent.id == raw_id, {'original_body':'changed'}),
            (m.IngestionDelivery, m.IngestionDelivery.event_id == event_id, {'original_body':'changed'}),
            (m.ImportJob, m.ImportJob.job_id == import_id, {'source_bytes':b'changed'})]:
            with pytest.raises(IntegrityError):
                with db.begin_nested():
                    db.execute(update(model).where(clause).values(**changes))
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.add(m.OutboxEvent(tenant_id=other, job_id=job_id))
                db.flush()
        with pytest.raises(RecordNotFound):
            Ingestion(db, TenantContext(other, 'test')).provider(provider)

def test_atomic_acceptance_rollback(engine, world):
    ctx, _, provider = world
    with Session(engine) as db:
        Ingestion(db, ctx).accept(provider, {'a':1}, '{"a":1}', 'webhook', uuid4(), external_id='rollback')
        db.rollback()
    assert counts(engine, ctx)['RawEvent'] == 0

def test_worker_crash_lease_recovery_and_idempotent_completion(engine, world):
    ctx, _, provider = world
    event_id, job_id, _ = accept(engine, ctx, provider, external_id='crash')
    dispatch(engine)
    token = claim(engine)  # Simulate death immediately after durable claim.
    with Session(engine) as db, db.begin():
        db.get(m.IngestionJob, job_id).lease_until = now() - timedelta(seconds=1)
    assert recover(engine) == 1
    assert recover(engine) == 0
    with Session(engine) as db, db.begin():
        db.execute(update(m.OutboxEvent).where(m.OutboxEvent.job_id == job_id, m.OutboxEvent.status == 'pending').values(available_at=now()))
    drain(engine)
    process(engine, token)  # Stale attempt cannot run after recovery.
    assert counts(engine, ctx)['RawEvent'] == 1
    with Session(engine) as db:
        assert db.get(m.EventRegistry, event_id).status == 'completed'
        assert db.get(m.IngestionJob, job_id).attempt_count == 2

def test_retry_exhaustion_and_controlled_replay(engine, world, monkeypatch):
    ctx, _, provider = world
    monkeypatch.setattr(get_settings(), 'ingestion_max_attempts', 2)
    event_id, job_id, _ = accept(engine, ctx, provider, external_id='retry')
    def transient(job):
        raise ConnectionError('injected credentials must not be recorded')
    for n in range(2):
        dispatch(engine)
        process(engine, claim(engine), hook=transient)
        with Session(engine) as db, db.begin():
            db.execute(update(m.OutboxEvent).where(m.OutboxEvent.job_id == job_id, m.OutboxEvent.status == 'pending').values(available_at=now()))
    with Session(engine) as db, db.begin():
        assert db.get(m.IngestionJob, job_id).status == 'dead_letter'
        key = uuid4()
        first = replay(db, ctx, job_id, key, 'Dependency restored')
        assert replay(db, ctx, job_id, key, 'Dependency restored').id == first.id
        assert 'credentials' not in str(db.scalars(select(m.IngestionError.message).where(m.IngestionError.job_id == job_id)).all())
    drain(engine)
    with Session(engine) as db:
        assert db.get(m.IngestionJob, job_id).status == 'completed'
        assert db.scalar(select(func.count()).select_from(m.ReplayRecord).where(m.ReplayRecord.job_id == job_id)) == 1
    assert counts(engine, ctx)['RawEvent'] == 1 and counts(engine, ctx)['FinancialEvent'] == 0

def test_permanent_failure_is_not_retried(engine, world):
    ctx, _, provider = world
    _, job_id, _ = accept(engine, ctx, provider, external_id='invalid')
    dispatch(engine)
    def permanent(job):
        raise InvalidOperation('Permanent source structure error')
    process(engine, claim(engine), hook=permanent)
    with Session(engine) as db:
        assert db.get(m.IngestionJob, job_id).status == 'dead_letter'
        assert db.get(m.IngestionJob, job_id).attempt_count == 1

def test_redis_interruption_and_dispatch_crash(engine, world):
    ctx, _, provider = world
    _, job_id, _ = accept(engine, ctx, provider, external_id='redis')
    def unavailable():
        raise redis.ConnectionError('injected Redis outage')
    assert dispatch(engine, notifier=unavailable) == 1
    # Dispatcher can die after publication commit; next dispatch must not lose/recreate the queue entry.
    assert dispatch(engine) == 0
    token = claim(engine)
    assert token[0] == job_id
    process(engine, token)
    with Session(engine) as db:
        assert db.get(m.IngestionJob, job_id).status == 'completed'
    assert redis_client().ping()

def test_database_disconnect_at_claimed_processing(engine, world):
    ctx, _, provider = world
    _, job_id, _ = accept(engine, ctx, provider, external_id='database')
    dispatch(engine)
    def disconnect(job):
        raise OperationalError('injected database disconnect', {}, Exception('disconnected'))
    process(engine, claim(engine), hook=disconnect)
    with Session(engine) as db:
        assert db.get(m.IngestionJob, job_id).status == 'retry_pending'

def test_queue_capacity_and_file_safety(engine, world, monkeypatch):
    ctx, _, provider = world
    monkeypatch.setattr(get_settings(), 'ingestion_max_pending', 1)
    accept(engine, ctx, provider, external_id='full')
    with pytest.raises(CapacityExceeded):
        accept(engine, ctx, provider, external_id='overflow')
    assert accept(engine, ctx, provider, external_id='full')[2] == 'duplicate'
    with Session(engine) as db:
        for filename in ['../evil.csv', 'C:\\evil.csv', 'evil.exe']:
            with pytest.raises(InvalidOperation):
                Ingestion(db, ctx).import_file(provider, b'a,b\n1,2', filename, 'csv', {}, uuid4())

@pytest.fixture
def client(engine, world, monkeypatch):
    ctx, other, provider = world
    settings = get_settings()
    monkeypatch.setattr(settings, 'dev_api_enabled', True)
    from pydantic import SecretStr
    monkeypatch.setattr(settings, 'dev_api_token', SecretStr('t' * 32))
    monkeypatch.setattr(settings, 'dev_tenant_id', ctx.tenant_id)
    monkeypatch.setattr(settings, 'webhook_policies', {str(provider): {'mandatory':True, 'verifier':'reconx_hmac_sha256',
        'secret_env':'RECONX_TEST_WEBHOOK_SECRET', 'event_id_field':'event_id'}})
    monkeypatch.setenv('RECONX_TEST_WEBHOOK_SECRET', 's'*32)
    app = create_app()
    def session():
        with Session(engine) as db:
            yield db
    app.dependency_overrides[get_db] = session
    with TestClient(app) as c:
        c.headers['Authorization'] = 'Bearer ' + 't'*32
        yield c

def signed(body, timestamp=None):
    ts = str(timestamp or int(time.time()))
    signature = new(('s'*32).encode(), ts.encode()+b'.'+body, sha256).hexdigest()
    return {'X-ReconX-Timestamp':ts, 'X-ReconX-Signature':signature, 'Content-Type':'application/json'}

def test_webhook_ack_auth_replay_and_scope(client, engine, world):
    ctx, other, provider = world
    url = f'/api/v1/webhooks/{provider}'
    body = simplejson.dumps({'event_id':'api', 'tenant_id':str(other), 'amount':'001.2300'}).encode()
    assert client.post(url, content=body).status_code == 401
    assert client.post(url, content=body, headers=signed(body, int(time.time())-1000)).status_code == 401
    result = client.post(url, content=body, headers=signed(body))
    assert result.status_code == 202, result.text
    assert client.post(url, content=body, headers=signed(body)).status_code == 200
    event_id = result.json()['event_id']
    with Session(engine) as db:
        event = db.get(m.EventRegistry, event_id)
        assert event.tenant_id == ctx.tenant_id and event.delivery_count == 2
        assert db.get(m.RawEvent, event.raw_event_id).original_body.encode() == body
        assert db.scalar(select(func.count()).select_from(m.OutboxEvent).where(m.OutboxEvent.job_id == event.job_id)) == 1
    assert client.post(url, content=b'{', headers=signed(b'{')).status_code == 422
    assert client.post(url, content=body, headers=signed(body) | {'X-Tenant-ID':str(other)}).status_code == 400
    headers = {'Authorization':'Bearer invalid'}
    assert client.get('/api/v1/ingestion/metrics', headers=headers).status_code == 401
    assert client.get(f'/api/v1/ingestion/events/{uuid4()}').status_code == 404
    assert client.get(f'/api/v1/ingestion/events/{event_id}/deliveries').json()['total'] == 2
    assert client.get('/api/v1/ingestion/metrics').json()['duplicates'] == 1
    assert client.get('/api/v1/ingestion/queue-status').status_code == 200

def test_unsigned_webhook_fails_closed(client, world, monkeypatch):
    _, _, provider = world
    monkeypatch.setattr(get_settings(), 'webhook_policies', {})
    assert client.post(f'/api/v1/webhooks/{provider}', json={'id':1}).status_code == 503

def test_api_import_monitoring_replay_and_pagination(client, engine, world):
    ctx, _, provider = world
    result = client.post('/api/v1/ingestion/csv', data={'provider_id':str(provider)}, files={'file':('rows.csv', b'a,b\n1,2\nbad', 'text/csv')})
    assert result.status_code == 202, result.text
    job_id = result.json()['id']
    result = client.post(f'/api/v1/ingestion/json?provider_id={provider}&records_key=records', json={'records':[{'id':1}, 42]})
    assert result.status_code == 202, result.text
    result = client.post(f'/api/v1/ingestion/json?provider_id={provider}', files={'file':('rows.json', b'[{"id":2}]', 'application/json')})
    assert result.status_code == 202, result.text
    drain(engine)
    assert client.get(f'/api/v1/ingestion/jobs/{job_id}').json()['import_job']['rejected_rows'] == 1
    assert client.get(f'/api/v1/ingestion/jobs/{job_id}/errors').json()['total'] == 1
    assert client.get(f'/api/v1/ingestion/jobs/{job_id}/events').json()['total'] == 1
    assert client.get(f'/api/v1/ingestion/jobs/{job_id}/attempts').json()['total'] == 1
    assert len(client.get('/api/v1/ingestion/events?limit=1').json()['items']) == 1
    assert client.get('/api/v1/ingestion/events?limit=101').status_code == 422
    key = str(uuid4())
    data = {'request_key':key, 'reason':'Audit replay'}
    first = client.post(f'/api/v1/ingestion/jobs/{job_id}/replay', json=data)
    second = client.post(f'/api/v1/ingestion/jobs/{job_id}/replay', json=data)
    assert first.status_code == 202 and first.json()['id'] == second.json()['id']
    drain(engine)
    assert counts(engine, ctx)['FinancialEvent'] == 0

def test_upload_limits(client, world, monkeypatch):
    _, _, provider = world
    monkeypatch.setattr(get_settings(), 'ingestion_max_upload_bytes', 10)
    result = client.post(f'/api/v1/ingestion/json?provider_id={provider}', content=b'{"too":"large"}')
    assert result.status_code == 413


def test_full_import_budget_does_not_starve_child_events(engine, world, monkeypatch):
    ctx, _, provider = world
    monkeypatch.setattr(get_settings(), 'ingestion_max_pending', 1)
    monkeypatch.setattr(get_settings(), 'ingestion_max_attempts', 1)
    job_id = submit(engine, ctx, provider, b'value\n1\n2\n3\n')
    for _ in range(12):
        with Session(engine) as db, db.begin():
            db.execute(update(m.OutboxEvent).where(m.OutboxEvent.tenant_id == ctx.tenant_id,
                m.OutboxEvent.status == 'pending').values(available_at=now()))
        drain(engine)
        with Session(engine) as db:
            if db.get(m.IngestionJob, job_id).status == 'completed':
                source = db.scalar(select(m.ImportJob).where(m.ImportJob.job_id == job_id))
                assert source.accepted_rows == 3 and source.rejected_rows == 0
                break
    else:
        pytest.fail('Import did not recover from queue backpressure')
    assert counts(engine, ctx)['RawEvent'] == 3


def test_dispatch_transaction_failure_is_recoverable(engine, world):
    from sqlalchemy import event
    ctx, _, provider = world
    _, job_id, _ = accept(engine, ctx, provider, external_id='dispatch-rollback')
    def crash_before_commit(session):
        if session.scalar(select(m.OutboxEvent.id).where(m.OutboxEvent.job_id == job_id,
            m.OutboxEvent.status == 'published')) is not None:
            raise ConnectionError('Injected dispatcher crash before publication commit')
    event.listen(Session, 'before_commit', crash_before_commit)
    try:
        with pytest.raises(ConnectionError):
            dispatch(engine)
    finally:
        event.remove(Session, 'before_commit', crash_before_commit)
    with Session(engine) as db:
        assert db.get(m.IngestionJob, job_id).status == 'persisted'
        assert db.scalar(select(m.OutboxEvent.status).where(m.OutboxEvent.job_id == job_id)) == 'pending'
    drain(engine)
    with Session(engine) as db:
        assert db.get(m.IngestionJob, job_id).status == 'completed'


def test_webhook_commit_failure_never_acknowledged(client, engine, world, monkeypatch):
    ctx, _, provider = world
    body = b'{"event_id":"failed-commit","amount":"1.00"}'
    with monkeypatch.context() as patch:
        def unavailable(session):
            raise OperationalError('injected commit outage', {}, Exception('private dependency detail'))
        patch.setattr(Session, 'commit', unavailable)
        response = client.post(f'/api/v1/webhooks/{provider}', content=body, headers=signed(body))
    assert response.status_code == 503
    assert 'private' not in response.text
    assert counts(engine, ctx)['RawEvent'] == 0
    assert client.post(f'/api/v1/webhooks/{provider}', content=body, headers=signed(body)).status_code == 202
    assert counts(engine, ctx)['RawEvent'] == 1


def test_operator_cannot_read_or_replay_other_tenant_events(client, engine, world):
    ctx, other, _ = world
    with Session(engine) as db, db.begin():
        provider = m.Provider(id=uuid4(), tenant_id=other, name='other', provider_type='test', adapter_type='generic')
        db.add(provider)
        db.flush()
        event, _ = Ingestion(db, TenantContext(other, 'other-operator')).accept(provider.id,
            {'id':'other'}, '{"id":"other"}', 'webhook', uuid4(), external_id='other')
        event_id, job_id = event.id, event.job_id
    try:
        assert client.get(f'/api/v1/ingestion/events/{event_id}').status_code == 404
        assert client.get(f'/api/v1/ingestion/jobs/{job_id}').status_code == 404
        data = {'request_key':str(uuid4()), 'reason':'Forbidden replay'}
        assert client.post(f'/api/v1/ingestion/events/{event_id}/replay', json=data).status_code == 404
        assert all(e['tenant_id'] == str(ctx.tenant_id) for e in client.get('/api/v1/ingestion/events').json()['items'])
    finally:
        with Session(engine) as db, db.begin():
            db.execute(update(m.IngestionJob).where(m.IngestionJob.id == job_id).values(status='completed'))
            db.execute(update(m.OutboxEvent).where(m.OutboxEvent.job_id == job_id).values(status='consumed'))
