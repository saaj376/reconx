"""Opt-in actual Sandbox calls. No mock transport; no payment creation or money movement."""
import os
from datetime import datetime, timezone, timedelta
import pytest
from app.core.config import get_settings
from app.connectors.paypal import PayPalAdapter

pytestmark=pytest.mark.skipif(os.getenv('RUN_PAYPAL_LIVE')!='1',reason='Live Sandbox requires RUN_PAYPAL_LIVE=1 and configured credentials')


@pytest.fixture
def paypal():
    settings=get_settings()
    if not settings.paypal_client_id or not settings.paypal_client_secret:
        pytest.fail('Sandbox credentials not configured')
    client=PayPalAdapter(settings.paypal_client_id.get_secret_value(),settings.paypal_client_secret.get_secret_value(),settings.paypal_base_url)
    yield client
    client.close()


def test_live_oauth(paypal):
    assert paypal.validate_connection()['authenticated']


def test_live_transaction_search(paypal):
    end=datetime.fromisoformat(os.environ['PAYPAL_TEST_END']) if os.getenv('PAYPAL_TEST_END') else datetime.now(timezone.utc)-timedelta(hours=3)
    start=datetime.fromisoformat(os.environ['PAYPAL_TEST_START']) if os.getenv('PAYPAL_TEST_START') else end-timedelta(days=1)
    page=paypal.transactions(start,end,page_size=1)
    # An empty successful response proves API access only, not actual record acceptance.
    assert isinstance(page.records,list)
    if os.getenv('PAYPAL_REQUIRE_RECORDS')=='1':
        assert page.records, 'No actual Sandbox transactions returned; create activity externally and wait for reporting'
    if page.total_pages>1:
        second=paypal.transactions(start,end,page=2,page_size=1)
        assert second.page==2


def test_live_balances(paypal):
    assert isinstance(paypal.balances().payload,dict)


@pytest.mark.parametrize('kind', ['order','authorization','capture','refund'])
def test_live_lifecycle(paypal,kind):
    identifier=os.getenv('PAYPAL_TEST_'+kind.upper()+'_ID')
    if not identifier:pytest.skip('No existing Sandbox '+kind+' ID configured')
    assert paypal.retrieve(kind,identifier).payload.get('id')==identifier


def test_live_complete_financial_pipeline(paypal):
    connection=os.getenv('PAYPAL_TEST_CONNECTION_ID')
    if not connection:pytest.skip('PAYPAL_TEST_CONNECTION_ID not configured for database pipeline smoke')
    if os.getenv('RUN_DB_TESTS')!='1':pytest.skip('Live pipeline also requires RUN_DB_TESTS=1')
    from uuid import UUID
    from app.connectors.live_smoke import run
    end=datetime.fromisoformat(os.environ['PAYPAL_TEST_END']) if os.getenv('PAYPAL_TEST_END') else datetime.now(timezone.utc)-timedelta(hours=3)
    start=datetime.fromisoformat(os.environ['PAYPAL_TEST_START']) if os.getenv('PAYPAL_TEST_START') else end-timedelta(days=1)
    result=run(UUID(connection),start,end)
    assert result['source']=='actual_paypal_api' and result['retrieved']>0
    assert result['canonical_records']>0 and result['trust_status']=='completed'


def test_live_official_signature_verification(paypal):
    path=os.getenv('PAYPAL_TEST_SIGNED_WEBHOOK_FILE')
    if not path:pytest.skip('Requires a private file containing a real signed Sandbox delivery')
    from pathlib import Path
    from app.ingestion.payloads import parse_json
    fixture=parse_json(Path(path).read_bytes())
    settings=get_settings()
    assert settings.paypal_webhook_id,'Configure webhook ID for the actual registered Sandbox listener'
    assert paypal.verify_webhook(fixture['event'],fixture['headers'],settings.paypal_webhook_id.get_secret_value())
