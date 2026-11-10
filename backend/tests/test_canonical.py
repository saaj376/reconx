"""Real PostgreSQL tests; each test gets a rollback transaction in an isolated migrated schema."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import os
import threading
from uuid import UUID, uuid4
import pytest
from alembic import command
from alembic.config import Config
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from pydantic import ValidationError
from sqlalchemy import (
    BigInteger,
    Float,
    create_engine,
    inspect,
    select,
    text,
    update,
    delete,
)
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, configure_mappers
from fastapi.testclient import TestClient
from app import models as m
from app.core.config import Settings, get_settings
from app.database.base import Base
from app.database.session import get_db, get_engine
from app.main import create_app
from app.models.enums import EventType, DiscrepancyCategory
from app.schemas.financial_event import FinancialEventCreate
from app.schemas.ledger import LedgerJournalCreate
from app.schemas.provider import ProviderCreate, ProviderPatch
from app.schemas.raw_event import RawEventCreate
from app.schemas.tenant import TenantCreate
from app.schemas.settlement import SettlementCreate, SettlementAllocationCreate
from app.schemas.payout import PayoutCreate, PayoutAllocationCreate
from app.schemas.payment_reference import (
    CanonicalPaymentCreate,
    PaymentReferenceCreate,
    EventPaymentReferenceCreate,
)
from app.schemas.reconciliation_run import ReconciliationRunCreate
from app.schemas.match_group import MatchGroupCreate
from app.schemas.discrepancy import DiscrepancyCreate, DiscrepancyPatch
from app.services.persistence import (
    Persistence,
    TenantContext,
    provision_tenant,
    RecordNotFound,
)

NOW = datetime.now(timezone.utc)
DB = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS") != "1", reason="Requires PostgreSQL: RUN_DB_TESTS=1"
)


def migration_config(connection):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["connection"] = connection
    return config


@pytest.fixture(scope="module")
def pg_engine():
    if os.getenv("RUN_DB_TESTS") != "1":
        pytest.skip("Requires PostgreSQL: RUN_DB_TESTS=1")
    root = get_engine()
    schema = "reconx_test_" + uuid4().hex
    with root.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        get_settings().database_url, connect_args={"options": f"-csearch_path={schema}"}
    )
    try:
        with engine.begin() as connection:
            command.upgrade(migration_config(connection), "head")
        yield engine
    finally:
        engine.dispose()
        with root.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


@pytest.fixture
def db(pg_engine):
    with pg_engine.connect() as connection:
        transaction = connection.begin()
        session = Session(bind=connection)
        try:
            yield session
        finally:
            session.close()
            if transaction.is_active:
                transaction.rollback()


@pytest.fixture
def world(db):
    tenant = provision_tenant(
        db, TenantCreate(display_name="Merchant A", slug="merchant-a"), "test-operator"
    )
    other = provision_tenant(
        db, TenantCreate(display_name="Merchant B", slug="merchant-b"), "test-operator"
    )
    service = Persistence(db, TenantContext(tenant.id, "test-operator"))
    provider = service.create(
        m.Provider,
        ProviderCreate(name="paypal", provider_type="payments", adapter_type="paypal"),
    )
    return service, tenant, other, provider


def event(
    service,
    provider,
    amount=1000,
    currency="USD",
    exponent=2,
    payment=None,
    parent=None,
    event_type="capture",
):
    raw = service.create(
        m.RawEvent,
        RawEventCreate(
            provider_id=provider.id,
            provider_event_id=uuid4().hex,
            payload={"amount": str(amount)},
            source_endpoint="manual-fixture",
            schema_version="1",
        ),
    )
    decimal = (
        Decimal(amount).scaleb(-exponent)
        if exponent is not None
        else Decimal("0.12345678901234567890123456789")
    )
    return service.create(
        m.FinancialEvent,
        FinancialEventCreate(
            provider_id=provider.id,
            raw_event_id=raw.id,
            event_type=event_type,
            amount_minor=amount if exponent is not None else None,
            amount_decimal=decimal,
            original_amount=str(decimal),
            currency=currency,
            currency_exponent=exponent,
            occurred_at=NOW,
            source_reference=uuid4().hex,
            schema_version="1",
            canonical_payment_id=payment,
            parent_event_id=parent,
        ),
    )


def batch(service, provider, amount=1000, currency="USD", exponent=2):
    return service.create(
        m.SettlementBatch,
        SettlementCreate(
            provider_id=provider.id,
            external_batch_reference=uuid4().hex,
            settlement_period_start=NOW,
            settlement_period_end=NOW,
            gross_amount_minor=amount,
            fee_amount_minor=100,
            tax_amount_minor=10,
            refund_amount_minor=200,
            adjustment_amount_minor=-20,
            net_amount_minor=amount,
            currency=currency,
            currency_exponent=exponent,
        ),
    )


def payout(service, provider, amount=1000, currency="USD", exponent=2):
    return service.create(
        m.Payout,
        PayoutCreate(
            provider_id=provider.id,
            external_payout_reference=uuid4().hex,
            destination_reference="masked-bank-1234",
            amount_minor=amount,
            currency=currency,
            currency_exponent=exponent,
            initiated_at=NOW,
        ),
    )


def run(service, events):
    return service.create(
        m.ReconciliationRun,
        ReconciliationRunCreate(
            run_reference=uuid4().hex,
            input_snapshot={"source": "explicit_fixture"},
            input_event_ids=[e.id for e in events],
            engine_version="test-1",
            policy_version="policy-1",
        ),
    )


def group(service, execution, events, amount=100):
    return service.create(
        m.MatchGroup,
        MatchGroupCreate(
            reconciliation_run_id=execution.id,
            match_status="provisional",
            matching_policy_version="policy-1",
            confidence=Decimal("0.9"),
            evidence={"source": "manual"},
            members=[
                {
                    "financial_event_id": e.id,
                    "side": "left" if i % 2 == 0 else "right",
                    "allocated_amount_minor": amount,
                    "currency": e.currency,
                    "currency_exponent": e.currency_exponent,
                }
                for i, e in enumerate(events)
            ],
        ),
    )


def test_mapping_metadata():
    configure_mappers()
    assert len(Base.metadata.tables) == 46
    for table in Base.metadata.tables.values():
        assert table.c.id.type.python_type is UUID
        assert not any(isinstance(c.type, Float) for c in table.c)
        if table.name not in ("tenants", "currency_metadata"):
            assert "tenant_id" in table.c
            assert table.c.tenant_id.nullable == (table.name == "audit_events")
        for column in table.c:
            if column.name.endswith("_minor"):
                assert isinstance(column.type, BigInteger)
            if getattr(column.type, "timezone", None) is not None:
                assert column.type.timezone
    assert len(EventType) == 16
    assert len(DiscrepancyCategory) == 8


@pytest.mark.parametrize(
    "amount,exponent,minor",
    [
        ("12", 0, 12),
        ("1.234", 3, 1234),
        ("1.23", 2, 123),
        ("0.123456789012345678901", None, None),
    ],
)
def test_precision_contract(amount, exponent, minor):
    value = FinancialEventCreate(
        provider_id=uuid4(),
        raw_event_id=uuid4(),
        event_type="capture",
        amount_minor=minor,
        amount_decimal=amount,
        original_amount=amount,
        currency="JPY" if exponent == 0 else "USD",
        currency_exponent=exponent,
        occurred_at=NOW,
        source_reference="reference",
        schema_version="1",
    )
    assert value.amount_decimal == Decimal(amount)


@pytest.mark.parametrize(
    "changes",
    [
        {"amount_decimal": 1.23},
        {"amount_minor": 1.0},
        {"amount_minor": True},
        {"currency": "usd"},
        {"currency": None},
        {"currency_exponent": -1},
        {"currency_exponent": 2, "amount_minor": 124},
        {"original_amount": "1.24"},
        {"occurred_at": "2026-01-01T00:00:00"},
        {"amount_decimal": "NaN"},
        {"tenant_id": str(uuid4())},
    ],
)
def test_invalid_money_contract(changes):
    values = dict(
        provider_id=uuid4(),
        raw_event_id=uuid4(),
        event_type="capture",
        amount_minor=123,
        amount_decimal="1.23",
        original_amount="1.23",
        currency="USD",
        currency_exponent=2,
        occurred_at=NOW,
        source_reference="reference",
        schema_version="1",
    )
    with pytest.raises(ValidationError):
        FinancialEventCreate(**(values | changes))


@DB
@pytest.mark.parametrize("event_type", list(EventType))
def test_all_event_types_and_uuid(world, event_type):
    service, tenant, _, provider = world
    e = event(service, provider, event_type=event_type)
    assert isinstance(e.id, UUID)
    assert e.tenant_id == tenant.id
    assert e.raw_event.provider_id == provider.id
    assert e.created_at.tzinfo is not None


@DB
def test_lifecycle_references_and_audit(world, db):
    service, tenant, _, provider = world
    payment = service.create(
        m.CanonicalPayment,
        CanonicalPaymentCreate(description="explicit source identity"),
    )
    authorization = event(
        service, provider, payment=payment.id, event_type="authorization"
    )
    capture = event(service, provider, payment=payment.id, parent=authorization.id)
    refund = event(
        service, provider, payment=payment.id, parent=capture.id, event_type="refund"
    )
    references = []
    for typ in ["order", "capture"]:
        ref = service.create(
            m.PaymentReference,
            PaymentReferenceCreate(
                canonical_payment_id=payment.id,
                provider_id=provider.id,
                provider_reference=typ + "-123",
                reference_type=typ,
            ),
        )
        service.create(
            m.EventPaymentReference,
            EventPaymentReferenceCreate(
                financial_event_id=capture.id,
                payment_reference_id=ref.id,
                canonical_payment_id=payment.id,
            ),
        )
        references.append(ref)
    db.expire_all()
    assert len(payment.events) == 3 and len(payment.references) == 2
    assert capture.parent.id == authorization.id and refund.parent.id == capture.id
    assert len(capture.payment_references) == 2
    assert capture.audit_history[0].actor_id == "test-operator"
    assert "payload" not in str(capture.audit_history[0].after_state)


@DB
def test_bigint_and_arbitrary_decimal(world, db):
    service, _, _, provider = world
    large = event(service, provider, amount=2**63 - 1, exponent=0)
    arbitrary = event(service, provider, exponent=None)
    db.expire_all()
    assert large.amount_minor == 2**63 - 1
    assert arbitrary.amount_decimal == Decimal("0.12345678901234567890123456789")


@DB
def test_partial_many_to_many_allocations(world, db):
    service, _, _, provider = world
    events = [event(service, provider), event(service, provider)]
    batches = [batch(service, provider), batch(service, provider)]
    transfers = [payout(service, provider), payout(service, provider)]
    for e in events:
        for b in batches:
            service.create(
                m.SettlementEventAllocation,
                SettlementAllocationCreate(
                    settlement_batch_id=b.id,
                    financial_event_id=e.id,
                    component="gross",
                    allocated_amount_minor=200,
                    currency="USD",
                    currency_exponent=2,
                ),
            )
    for p in transfers:
        for b in batches:
            service.create(
                m.PayoutAllocation,
                PayoutAllocationCreate(
                    payout_id=p.id,
                    settlement_batch_id=b.id,
                    allocated_amount_minor=200,
                    currency="USD",
                    currency_exponent=2,
                ),
            )
    db.expire_all()
    assert len(batches[0].events) == 2
    assert len(transfers[0].allocations) == 2
    assert service.residual(m.Payout, transfers[0].id) == 600
    assert service.residual(m.SettlementBatch, batches[0].id) == 600


@DB
@pytest.mark.parametrize(
    "violation",
    [
        "negative",
        "zero",
        "duplicate",
        "payout_total",
        "batch_total",
        "currency",
        "exponent",
        "tenant",
        "provider",
    ],
)
def test_invalid_payout_allocations(world, db, violation):
    service, tenant, other, provider = world
    p = payout(service, provider)
    b = batch(service, provider)
    values = dict(
        tenant_id=tenant.id,
        payout_id=p.id,
        settlement_batch_id=b.id,
        allocated_amount_minor=600,
        currency="USD",
        currency_exponent=2,
    )
    if violation in ["duplicate", "payout_total", "batch_total"]:
        db.add(m.PayoutAllocation(**values))
        db.flush()
    if violation == "negative":
        values["allocated_amount_minor"] = -1
    if violation == "zero":
        values["allocated_amount_minor"] = 0
    if violation == "payout_total":
        values["settlement_batch_id"] = batch(service, provider).id
    if violation == "batch_total":
        values["payout_id"] = payout(service, provider).id
    if violation == "currency":
        values["currency"] = "EUR"
    if violation == "exponent":
        values["currency_exponent"] = 3
    if violation == "tenant":
        values["tenant_id"] = other.id
    if violation == "provider":
        provider2 = service.create(
            m.Provider,
            ProviderCreate(name="visa", provider_type="payments", adapter_type="visa"),
        )
        values["settlement_batch_id"] = batch(service, provider2).id
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(m.PayoutAllocation(**values))
            db.flush()


@DB
@pytest.mark.parametrize(
    "violation",
    ["event_total", "component_total", "unknown_precision", "duplicate", "currency"],
)
def test_invalid_settlement_allocations(world, db, violation):
    service, tenant, _, provider = world
    e = event(
        service, provider, exponent=None if violation == "unknown_precision" else 2
    )
    b = batch(service, provider)
    values = dict(
        tenant_id=tenant.id,
        settlement_batch_id=b.id,
        financial_event_id=e.id,
        component="gross",
        allocated_amount_minor=600,
        currency="USD",
        currency_exponent=2,
    )
    if violation in ["event_total", "component_total", "duplicate"]:
        db.add(m.SettlementEventAllocation(**values))
        db.flush()
    if violation == "event_total":
        values["settlement_batch_id"] = batch(service, provider).id
    if violation == "component_total":
        values["financial_event_id"] = event(service, provider).id
    if violation == "currency":
        values["currency"] = "EUR"
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(m.SettlementEventAllocation(**values))
            db.flush()


@DB
def test_match_runs_and_discrepancy_history(world, db):
    service, _, _, provider = world
    events = [event(service, provider) for _ in range(3)]
    execution = run(service, events)
    matched = group(service, execution, events)
    issue = service.create(
        m.Discrepancy,
        DiscrepancyCreate(
            reconciliation_run_id=execution.id,
            match_group_id=matched.id,
            category="amount_mismatch",
            severity="high",
            amount_delta_minor=10,
            currency="USD",
            currency_exponent=2,
            description="Manually recorded fixture",
        ),
    )
    service.update(m.Discrepancy, issue.id, DiscrepancyPatch(status="resolved"))
    db.expire_all()
    assert len(matched.members) == 3 and len(execution.inputs) == 3
    assert matched.discrepancies[0].resolved_at is not None
    assert len(service.list(m.AuditEvent, filters={"target_id": issue.id})[0]) == 2
    # Historical runs may independently allocate the same event again.
    second = run(service, events)
    assert len(group(service, second, events, amount=1000).members) == 3


@DB
def test_match_overallocation_and_missing_input(world, db):
    service, tenant, _, provider = world
    e = event(service, provider)
    execution = run(service, [e])
    group(service, execution, [e], amount=600)
    # Parent rows for a new immutable group and children share a savepoint xid; direct test avoids savepoint here.
    with pytest.raises(IntegrityError):
        group(service, execution, [e], amount=600)


@DB
def test_scoped_reads_and_cross_tenant_fk(world, db):
    service, tenant, other, provider = world
    e = event(service, provider)
    outsider = Persistence(db, TenantContext(other.id, "other-actor"))
    assert outsider.list(m.FinancialEvent)[0] == []
    with pytest.raises(RecordNotFound):
        outsider.get(m.FinancialEvent, e.id)
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(
                m.RawEvent(
                    tenant_id=other.id,
                    provider_id=provider.id,
                    payload={},
                    payload_hash="0" * 64,
                    source_endpoint="manual",
                    schema_version="1",
                )
            )
            db.flush()


@DB
@pytest.mark.parametrize(
    "table,field",
    [
        (m.Provider, "name"),
        (m.RawEvent, "payload"),
        (m.FinancialEvent, "amount_minor"),
        (m.AuditEvent, "action"),
        (m.Payout, "amount_minor"),
        (m.SettlementBatch, "net_amount_minor"),
    ],
)
def test_immutable_evidence(world, db, table, field):
    service, _, _, provider = world
    e = event(service, provider)
    rows = {
        m.Provider: provider,
        m.RawEvent: e.raw_event,
        m.FinancialEvent: e,
        m.Payout: payout(service, provider),
        m.SettlementBatch: batch(service, provider),
        m.AuditEvent: e.audit_history[0],
    }
    value = (
        {} if field == "payload" else "changed" if field in ["name", "action"] else 999
    )
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.execute(
                update(table).where(table.id == rows[table].id).values(**{field: value})
            )
    if table is not m.Provider:
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.execute(delete(table).where(table.id == rows[table].id))


@DB
def test_raw_payload_and_duplicates(world, db):
    service, _, _, provider = world
    body = '{"amount": "1.2300", "id": "event1"}'
    data = RawEventCreate(
        provider_id=provider.id,
        provider_event_id="event1",
        payload={"amount": "1.2300", "id": "event1"},
        original_body=body,
        source_endpoint="manual",
        schema_version="v1",
    )
    raw = service.create(m.RawEvent, data)
    from hashlib import sha256

    assert (
        raw.original_body == body
        and raw.payload_hash == sha256(body.encode()).hexdigest()
    )
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            service.create(m.RawEvent, data)


@DB
def test_ledger_atomic_balanced_journal(world, db):
    service, _, _, _ = world
    journal = service.create(
        m.LedgerJournal,
        LedgerJournalCreate(
            transaction_reference="journal1",
            currency="JPY",
            currency_exponent=0,
            entries=[
                dict(
                    account_reference="cash",
                    debit_minor=123,
                    credit_minor=0,
                    description="debit",
                    occurred_at=NOW,
                ),
                dict(
                    account_reference="clearing",
                    debit_minor=0,
                    credit_minor=123,
                    description="credit",
                    occurred_at=NOW,
                ),
            ],
        ),
    )
    db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    assert len(journal.entries) == 2


@DB
def test_ledger_database_rejects_unbalanced_journal(world, db):
    service, tenant, _, _ = world
    journal = m.LedgerJournal(
        tenant_id=tenant.id,
        transaction_reference="unbalanced",
        currency="USD",
        currency_exponent=2,
    )
    db.add(journal)
    db.flush()
    db.add(
        m.LedgerEntry(
            tenant_id=tenant.id,
            journal_id=journal.id,
            transaction_reference="unbalanced",
            account_reference="cash",
            debit_minor=100,
            credit_minor=0,
            currency="USD",
            currency_exponent=2,
            description="line",
            occurred_at=NOW,
        )
    )
    db.flush()
    with pytest.raises(IntegrityError):
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))


@DB
@pytest.mark.parametrize(
    "changes",
    [
        {"debit_minor": 0, "credit_minor": 0},
        {"debit_minor": 1, "credit_minor": 1},
        {"debit_minor": -1, "credit_minor": 0},
    ],
)
def test_invalid_ledger_line_contract(changes):
    from app.schemas.ledger import LedgerLine

    with pytest.raises(ValidationError):
        LedgerLine(
            account_reference="cash", description="line", occurred_at=NOW, **changes
        )


@DB
def test_audit_secret_keys_and_system_scope(world, db):
    _, tenant, _, _ = world
    values = dict(
        tenant_id=tenant.id,
        actor_id="test",
        actor_type="service",
        action="manual",
        target_type="tenant",
        target_id=tenant.id,
    )
    for override in [
        {"event_metadata": {"nested": [{"access_token": "do-not-store"}]}},
        {"tenant_id": None},
        {"before_state": {"password": "no"}},
    ]:
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.add(m.AuditEvent(**(values | override)))
                db.flush()
    audit = m.AuditEvent(
        tenant_id=None,
        actor_id="server",
        actor_type="system",
        action="system.startup",
        target_type="system",
        target_id=uuid4(),
    )
    db.add(audit)
    db.flush()


@DB
def test_model_schema_synchronization(pg_engine):
    with pg_engine.connect() as connection:
        assert (
            compare_metadata(MigrationContext.configure(connection), Base.metadata)
            == []
        )
        inspector = inspect(connection)
        for table in Base.metadata.tables.values():
            assert inspector.get_pk_constraint(table.name)["constrained_columns"] == [
                "id"
            ]
            assert len(inspector.get_foreign_keys(table.name)) == len(
                table.foreign_key_constraints
            )
            assert len(inspector.get_indexes(table.name)) >= len(table.indexes)


@DB
def test_fresh_upgrade_and_rollback(pg_engine):
    schema = "reconx_migration_" + uuid4().hex
    with pg_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        get_settings().database_url, connect_args={"options": f"-csearch_path={schema}"}
    )
    try:
        with engine.begin() as connection:
            config = migration_config(connection)
            command.upgrade(config, "head")
            assert len(inspect(connection).get_table_names()) == 47
            command.downgrade(config, "0001_foundation")
            assert inspect(connection).get_table_names() == ["alembic_version"]
            command.upgrade(config, "head")
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
    finally:
        engine.dispose()
        with pg_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


@pytest.fixture
def api_client(pg_engine, monkeypatch):
    with Session(pg_engine) as session:
        tenant = provision_tenant(
            session,
            TenantCreate(display_name="API tenant", slug="api-" + uuid4().hex),
            "operator",
        )
        other = provision_tenant(
            session,
            TenantCreate(display_name="Other tenant", slug="api-" + uuid4().hex),
            "operator",
        )
        tenant_id, other_id = tenant.id, other.id
        session.commit()
    monkeypatch.setenv("DEV_API_ENABLED", "true")
    monkeypatch.setenv("DEV_API_TOKEN", "t" * 40)
    monkeypatch.setenv("DEV_TENANT_ID", str(tenant_id))
    get_settings.cache_clear()
    app = create_app()

    def sessions():
        with Session(pg_engine) as session:
            yield session

    app.dependency_overrides[get_db] = sessions
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            client.headers["Authorization"] = "Bearer " + "t" * 40
            yield client, tenant_id, other_id
    finally:
        get_settings.cache_clear()


@DB
def test_api_roundtrip_pagination_and_scoping(api_client):
    client, tenant, other = api_client
    response = client.post(
        "/api/v1/providers",
        json={"name": "paypal", "provider_type": "payments", "adapter_type": "paypal"},
    )
    assert response.status_code == 201, response.text
    provider_id = response.json()["id"]
    assert response.json()["tenant_id"] == str(tenant)
    assert client.get("/api/v1/providers?limit=1&offset=0").json()["total"] == 1
    assert client.get("/api/v1/providers/" + provider_id).status_code == 200
    assert (
        client.patch(
            "/api/v1/providers/" + provider_id, json={"status": "disabled"}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/tenants").json()["total"] == 1
    assert client.get("/api/v1/tenants/" + str(other)).status_code == 404
    assert (
        client.post(
            "/api/v1/tenants", json={"display_name": "hijack", "slug": "hijack"}
        ).status_code
        == 405
    )
    assert client.get("/api/v1/providers?tenant_id=" + str(other)).status_code == 422
    assert (
        client.get("/api/v1/providers", headers={"X-Tenant-ID": str(other)}).status_code
        == 400
    )
    assert client.get("/api/v1/providers?limit=101").status_code == 422
    assert (
        client.get("/api/v1/providers/" + str(uuid4())).json()["error"]["code"]
        == "not_found"
    )
    assert client.get("/api/v1/audit-events").json()["total"] >= 3
    assert client.post("/api/v1/audit-events", json={}).status_code == 405


@DB
@pytest.mark.parametrize(
    "change,expected",
    [
        ({"tenant_id": str(uuid4())}, 422),
        ({"name": "PAYPAL"}, 422),
        ({"configuration_version": 0}, 422),
    ],
)
def test_api_input_rejection(api_client, change, expected):
    client, _, _ = api_client
    values = {
        "name": "paypal",
        "provider_type": "payments",
        "adapter_type": "paypal",
    } | change
    assert client.post("/api/v1/providers", json=values).status_code == expected


@DB
def test_api_conflict_rolls_back_and_recovers(api_client):
    client, _, _ = api_client
    values = {"name": "paypal", "provider_type": "payments", "adapter_type": "paypal"}
    assert client.post("/api/v1/providers", json=values).status_code == 201
    response = client.post("/api/v1/providers", json=values)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "integrity_conflict"
    assert "INSERT" not in response.text
    assert client.get("/api/v1/providers").json()["total"] == 1


@DB
def test_api_missing_token_and_disabled(api_client, monkeypatch):
    client, _, _ = api_client
    del client.headers["Authorization"]
    assert client.get("/api/v1/providers").status_code == 401
    monkeypatch.setenv("DEV_API_ENABLED", "false")
    get_settings.cache_clear()
    assert client.get("/api/v1/providers").status_code == 404
    assert client.get("/health").status_code == 200


def test_production_entity_api_cannot_be_enabled():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            postgres_password="test",
            environment="production",
            dev_api_enabled=True,
            dev_api_token="x" * 40,
            dev_tenant_id=uuid4(),
        )


@DB
def test_api_financial_lifecycle_ledger_and_runs(api_client):
    client, _, _ = api_client

    def post(path, payload):
        response = client.post("/api/v1/" + path, json=payload)
        assert response.status_code == 201, response.text
        identifier = response.json()["id"]
        assert client.get("/api/v1/" + path + "/" + identifier).status_code == 200
        return response.json()

    provider = post(
        "providers",
        {"name": "paypal", "provider_type": "payments", "adapter_type": "paypal"},
    )
    raw = post(
        "raw-events",
        {
            "provider_id": provider["id"],
            "provider_event_id": "raw1",
            "payload": {"amount": "10.00"},
            "source_endpoint": "manual",
            "schema_version": "1",
        },
    )
    payment = post("canonical-payments", {"description": "Explicit known identity"})
    reference = post(
        "payment-references",
        {
            "provider_id": provider["id"],
            "canonical_payment_id": payment["id"],
            "provider_reference": "capture1",
            "reference_type": "capture",
        },
    )
    financial = post(
        "financial-events",
        {
            "provider_id": provider["id"],
            "raw_event_id": raw["id"],
            "canonical_payment_id": payment["id"],
            "event_type": "capture",
            "amount_minor": 1000,
            "amount_decimal": "10.00",
            "original_amount": "10.00",
            "currency": "USD",
            "currency_exponent": 2,
            "occurred_at": NOW.isoformat(),
            "source_reference": "capture1",
            "schema_version": "1",
        },
    )
    assert financial["amount_decimal"] == "10.00"
    post(
        "event-payment-references",
        {
            "financial_event_id": financial["id"],
            "payment_reference_id": reference["id"],
            "canonical_payment_id": payment["id"],
        },
    )
    settlement = post(
        "settlements",
        {
            "provider_id": provider["id"],
            "external_batch_reference": "batch1",
            "settlement_period_start": NOW.isoformat(),
            "settlement_period_end": NOW.isoformat(),
            "gross_amount_minor": 1000,
            "fee_amount_minor": 0,
            "tax_amount_minor": 0,
            "refund_amount_minor": 0,
            "adjustment_amount_minor": 0,
            "net_amount_minor": 1000,
            "currency": "USD",
            "currency_exponent": 2,
        },
    )
    post(
        "settlement-allocations",
        {
            "settlement_batch_id": settlement["id"],
            "financial_event_id": financial["id"],
            "component": "gross",
            "allocated_amount_minor": 500,
            "currency": "USD",
            "currency_exponent": 2,
        },
    )
    transfer = post(
        "payouts",
        {
            "provider_id": provider["id"],
            "external_payout_reference": "pay1",
            "destination_reference": "masked-bank",
            "amount_minor": 1000,
            "currency": "USD",
            "currency_exponent": 2,
            "initiated_at": NOW.isoformat(),
        },
    )
    post(
        "payout-allocations",
        {
            "payout_id": transfer["id"],
            "settlement_batch_id": settlement["id"],
            "allocated_amount_minor": 500,
            "currency": "USD",
            "currency_exponent": 2,
        },
    )
    journal = post(
        "ledger-journals",
        {
            "transaction_reference": "journal1",
            "currency": "USD",
            "currency_exponent": 2,
            "entries": [
                {
                    "raw_event_id": raw["id"],
                    "account_reference": "cash",
                    "debit_minor": 1000,
                    "credit_minor": 0,
                    "description": "debit",
                    "occurred_at": NOW.isoformat(),
                },
                {
                    "account_reference": "clearing",
                    "debit_minor": 0,
                    "credit_minor": 1000,
                    "description": "credit",
                    "occurred_at": NOW.isoformat(),
                },
            ],
        },
    )
    assert len(journal["entries"]) == 2
    assert client.get("/api/v1/ledger").json()["total"] == 2
    execution = post(
        "reconciliation-runs",
        {
            "run_reference": "run1",
            "input_snapshot": {"manifest": "manual"},
            "input_event_ids": [financial["id"]],
            "engine_version": "v1",
            "policy_version": "policy1",
        },
    )
    match = post(
        "match-groups",
        {
            "reconciliation_run_id": execution["id"],
            "match_status": "provisional",
            "matching_policy_version": "policy1",
            "confidence": "0.5",
            "evidence": {"reason": "manual observation"},
            "members": [
                {
                    "financial_event_id": financial["id"],
                    "side": "left",
                    "allocated_amount_minor": 500,
                    "currency": "USD",
                    "currency_exponent": 2,
                }
            ],
        },
    )
    issue = post(
        "discrepancies",
        {
            "reconciliation_run_id": execution["id"],
            "match_group_id": match["id"],
            "category": "unmatched_record",
            "severity": "medium",
            "description": "Manual observation",
        },
    )
    assert (
        client.patch(
            "/api/v1/discrepancies/" + issue["id"], json={"status": "resolved"}
        ).status_code
        == 200
    )
    assert (
        client.get("/api/v1/financial-events?raw_event_id=" + raw["id"]).json()["total"]
        == 1
    )
    assert client.get("/api/v1/financial-events?provider_id=invalid").status_code == 422
    for path in [
        "financial-events",
        "raw-events",
        "payouts",
        "settlements",
        "match-groups",
        "reconciliation-runs",
    ]:
        assert (
            client.patch("/api/v1/" + path + "/" + financial["id"], json={}).status_code
            == 405
        )


@DB
def test_concurrent_allocations_cannot_overspend(pg_engine):
    with Session(pg_engine) as session:
        tenant = provision_tenant(
            session,
            TenantCreate(display_name="Concurrent", slug="concurrent-" + uuid4().hex),
            "test",
        )
        service = Persistence(session, TenantContext(tenant.id, "concurrent-test"))
        provider = service.create(
            m.Provider,
            ProviderCreate(
                name="paypal", provider_type="payments", adapter_type="paypal"
            ),
        )
        b = batch(service, provider)
        transfers = [payout(service, provider) for _ in range(2)]
        ids = (tenant.id, b.id, [p.id for p in transfers])
        session.commit()
    barrier = threading.Barrier(2)

    def allocate(identifier):
        with Session(pg_engine) as session:
            session.execute(text("SET LOCAL lock_timeout = '5s'"))
            barrier.wait(timeout=5)
            try:
                Persistence(session, TenantContext(ids[0], "concurrent-test")).create(
                    m.PayoutAllocation,
                    PayoutAllocationCreate(
                        payout_id=identifier,
                        settlement_batch_id=ids[1],
                        allocated_amount_minor=700,
                        currency="USD",
                        currency_exponent=2,
                    ),
                )
                session.commit()
                return "committed"
            except IntegrityError:
                session.rollback()
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(allocate, ids[2]))
    assert sorted(outcomes) == ["committed", "rejected"]


@DB
def test_snapshot_memberships_frozen_after_commit(pg_engine):
    with Session(pg_engine) as session:
        tenant = provision_tenant(
            session,
            TenantCreate(display_name="Snapshot", slug="snapshot-" + uuid4().hex),
            "test",
        )
        service = Persistence(session, TenantContext(tenant.id, "test"))
        provider = service.create(
            m.Provider,
            ProviderCreate(
                name="paypal", provider_type="payments", adapter_type="paypal"
            ),
        )
        e = event(service, provider)
        execution = run(service, [e])
        other = event(service, provider)
        ids = tenant.id, execution.id, other.id
        session.commit()
    with Session(pg_engine) as session:
        session.add(
            m.RunInputEvent(
                tenant_id=ids[0],
                reconciliation_run_id=ids[1],
                financial_event_id=ids[2],
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


@DB
def test_ordinary_role_cannot_rewrite_audit(world, db, pg_engine):
    service, tenant, _, provider = world
    e = event(service, provider)
    audit = e.audit_history[0]
    role = "reconx_role_" + uuid4().hex
    schema = pg_engine.dialect.default_schema_name
    db.execute(text(f'CREATE ROLE "{role}" NOLOGIN'))
    db.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO "{role}"'))
    db.execute(
        text(
            f'GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA "{schema}" TO "{role}"'
        )
    )
    db.execute(text(f'SET LOCAL ROLE "{role}"'))
    try:
        for statement in [
            update(m.AuditEvent)
            .where(m.AuditEvent.id == audit.id)
            .values(action="rewritten"),
            delete(m.AuditEvent).where(m.AuditEvent.id == audit.id),
            text("TRUNCATE audit_events"),
        ]:
            with pytest.raises(IntegrityError):
                with db.begin_nested():
                    db.execute(statement)
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
    finally:
        db.execute(text("RESET ROLE"))


@DB
@pytest.mark.parametrize(
    "relation",
    [
        "raw_provider",
        "event_raw",
        "event_parent",
        "payment_reference",
        "settlement_event",
        "payout_batch",
        "ledger_journal",
        "match_run",
        "discrepancy_group",
        "audit_event",
    ],
)
def test_cross_tenant_relations_rejected(world, db, relation):
    service, tenant, other, provider = world
    e = event(service, provider)
    execution = run(service, [e])
    matched = group(service, execution, [e])
    payment = service.create(m.CanonicalPayment, CanonicalPaymentCreate())
    b = batch(service, provider)
    p = payout(service, provider)
    # Assigning the other tenant to rows referencing this tenant's parents must fail in SQL.
    objects = {
        "raw_provider": m.RawEvent(
            tenant_id=other.id,
            provider_id=provider.id,
            payload={},
            payload_hash="0" * 64,
            source_endpoint="manual",
            schema_version="1",
        ),
        "event_raw": m.FinancialEvent(
            tenant_id=other.id,
            provider_id=provider.id,
            raw_event_id=e.raw_event_id,
            event_type="capture",
            amount_minor=100,
            amount_decimal=Decimal("1"),
            original_amount="1",
            currency="USD",
            currency_exponent=2,
            occurred_at=NOW,
            source_reference="x",
            schema_version="1",
        ),
        "event_parent": m.FinancialEvent(
            tenant_id=other.id,
            provider_id=provider.id,
            raw_event_id=e.raw_event_id,
            parent_event_id=e.id,
            event_type="capture",
            amount_minor=100,
            amount_decimal=Decimal("1"),
            original_amount="1",
            currency="USD",
            currency_exponent=2,
            occurred_at=NOW,
            source_reference="x",
            schema_version="1",
        ),
        "payment_reference": m.PaymentReference(
            tenant_id=other.id,
            provider_id=provider.id,
            canonical_payment_id=payment.id,
            provider_reference="ref",
            reference_type="capture",
        ),
        "settlement_event": m.SettlementEventAllocation(
            tenant_id=other.id,
            settlement_batch_id=b.id,
            financial_event_id=e.id,
            component="gross",
            allocated_amount_minor=1,
            currency="USD",
            currency_exponent=2,
        ),
        "payout_batch": m.PayoutAllocation(
            tenant_id=other.id,
            payout_id=p.id,
            settlement_batch_id=b.id,
            allocated_amount_minor=1,
            currency="USD",
            currency_exponent=2,
        ),
        "ledger_journal": m.LedgerEntry(
            tenant_id=other.id,
            journal_id=uuid4(),
            account_reference="a",
            transaction_reference="t",
            debit_minor=1,
            credit_minor=0,
            currency="USD",
            currency_exponent=2,
            description="x",
            occurred_at=NOW,
        ),
        "match_run": m.MatchGroup(
            tenant_id=other.id,
            reconciliation_run_id=execution.id,
            match_status="unmatched",
            matching_policy_version="1",
            evidence={},
        ),
        "discrepancy_group": m.Discrepancy(
            tenant_id=other.id,
            reconciliation_run_id=execution.id,
            match_group_id=matched.id,
            category="unmatched_record",
            severity="low",
            description="x",
        ),
        "audit_event": m.AuditEvent(
            tenant_id=other.id,
            financial_event_id=e.id,
            actor_id="x",
            actor_type="service",
            action="x",
            target_type="financial_events",
            target_id=e.id,
        ),
    }
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(objects[relation])
            db.flush()


@DB
@pytest.mark.parametrize("table", list(Base.metadata.tables))
def test_required_fields_enforced_by_database(db, table):
    # Every entity has required provenance or financial fields beyond an identifier.
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.execute(Base.metadata.tables[table].insert().values(id=uuid4()))


@DB
def test_internal_audit_append_service(world):
    from app.schemas.audit_event import AuditEventCreate

    service, tenant, _, provider = world
    audit = service.append_audit(
        AuditEventCreate(
            action="review.recorded",
            target_type="providers",
            target_id=provider.id,
            metadata={"review_reference": "safe-reference"},
        )
    )
    assert audit.tenant_id == tenant.id
    assert audit.actor_id == "test-operator"


@DB
def test_match_currency_and_run_inputs_enforced(world, db):
    service, _, _, provider = world
    usd = event(service, provider)
    eur = event(service, provider, currency="EUR")
    execution = run(service, [usd, eur])
    with pytest.raises(IntegrityError):
        group(service, execution, [usd, eur])


@DB
@pytest.mark.parametrize("kind", ["run", "match"])
def test_incomplete_snapshots_cannot_commit(world, db, kind):
    service, tenant, _, provider = world
    if kind == "run":
        row = m.ReconciliationRun(
            tenant_id=tenant.id,
            run_reference="empty",
            input_snapshot={},
            engine_version="1",
            policy_version="1",
        )
    else:
        e = event(service, provider)
        execution = run(service, [e])
        row = m.MatchGroup(
            tenant_id=tenant.id,
            reconciliation_run_id=execution.id,
            match_status="unmatched",
            matching_policy_version="policy-1",
            evidence={},
        )
    db.add(row)
    db.flush()
    with pytest.raises(IntegrityError):
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))


@DB
def test_allocations_reject_stale_repeatable_read_snapshots(pg_engine):
    with pg_engine.connect().execution_options(
        isolation_level="REPEATABLE READ"
    ) as connection:
        with Session(connection) as session:
            # The isolation trigger runs before parent lookup and denies a stale-snapshot write.
            session.add(
                m.PayoutAllocation(
                    tenant_id=uuid4(),
                    payout_id=uuid4(),
                    settlement_batch_id=uuid4(),
                    allocated_amount_minor=1,
                    currency="USD",
                    currency_exponent=2,
                )
            )
            with pytest.raises(IntegrityError, match="READ COMMITTED"):
                session.flush()


def test_original_amount_spelling_preserved():
    original = ' 001.2300 '
    value = FinancialEventCreate(provider_id=uuid4(), raw_event_id=uuid4(), event_type='capture',
        amount_minor=123, amount_decimal='1.2300', original_amount=original, currency='USD', currency_exponent=2,
        occurred_at=NOW, source_reference='reference', schema_version='1')
    assert value.original_amount == original
