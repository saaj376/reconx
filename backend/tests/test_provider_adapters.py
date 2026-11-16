"""Isolated HTTP contract tests. These fixtures are NOT live PayPal evidence."""
from datetime import datetime, timezone, timedelta
import httpx
import pytest
from app.connectors.base import ProviderRegistry, ProviderError, Capability
from app.connectors.paypal import PayPalAdapter
from app.normalization import adapters
from app.normalization.engine import normalize
from app.normalization.registry import registry

START=datetime(2026,1,1,tzinfo=timezone.utc)
END=START+timedelta(days=1)


def adapter(handler,clock=lambda:0):
    return PayPalAdapter('unit-client','unit-secret',transport=httpx.MockTransport(handler),clock=clock)


def token():return httpx.Response(200,json={'access_token':'unit-token','expires_in':300})


def test_registry_and_capabilities():
    from app.connectors.registry import registry as providers
    assert Capability.CAPTURE in PayPalAdapter.capabilities
    assert Capability.SETTLEMENT not in PayPalAdapter.capabilities
    assert not providers.resolve('visa').capabilities
    with pytest.raises(ProviderError):providers.resolve('visa').authenticate()
    with pytest.raises(ProviderError):providers.resolve('unknown')
    r=ProviderRegistry();r.register('a',lambda:None)
    with pytest.raises(ValueError):r.register('a',lambda:None)


def test_oauth_cache_expiry_and_secret_absent_from_errors():
    calls=[];clock=[0]
    def handler(request):
        calls.append(request)
        assert request.url.path=='/v1/oauth2/token'
        assert request.content==b'grant_type=client_credentials'
        return token()
    a=adapter(handler,lambda:clock[0]);a.authenticate();a.authenticate();assert len(calls)==1
    clock[0]=301;a.authenticate();assert len(calls)==2;a.close()
    a=adapter(lambda r:httpx.Response(401,json={'secret':'unit-secret'}))
    with pytest.raises(ProviderError,match='provider_authentication_failed') as error:a.authenticate()
    assert 'unit-secret' not in str(error.value)


def test_pagination_and_parameters():
    def handler(request):
        if request.url.path.endswith('/token'):return token()
        assert request.method=='GET';assert request.url.params['fields']=='all'
        page=int(request.url.params['page'])
        return httpx.Response(200,json={'page':page,'total_pages':2,'transaction_details':[{'transaction_info':{'transaction_id':str(page)}}]})
    a=adapter(handler)
    assert a.transactions(START,END).total_pages==2
    assert a.transactions(START,END,2).records[0]['transaction_info']['transaction_id']=='2'
    with pytest.raises(ProviderError):a.transactions(START,START+timedelta(days=32))
    with pytest.raises(ProviderError):a.transactions(START,END,page_size=501)


@pytest.mark.parametrize('status,code,retryable',[(429,'provider_rate_limited',True),(503,'provider_unavailable',True),(403,'provider_permission_denied',False),(404,'provider_resource_unavailable',False)])
def test_error_classification(status,code,retryable):
    a=adapter(lambda r:token() if r.url.path.endswith('/token') else httpx.Response(status,headers={'Retry-After':'8'}))
    with pytest.raises(ProviderError) as e:a.transactions(START,END)
    assert e.value.code==code and e.value.retryable==retryable


def test_timeout_and_401_refresh():
    calls=[0]
    def handler(r):
        if r.url.path.endswith('/token'):calls[0]+=1;return token()
        return httpx.Response(401)
    a=adapter(handler)
    with pytest.raises(ProviderError):a.balances()
    assert calls[0]==2
    def timeout(r):raise httpx.ReadTimeout('private response',request=r)
    with pytest.raises(ProviderError,match='provider_timeout'):adapter(timeout).authenticate()


@pytest.mark.parametrize('kind,path',[('order','/v2/checkout/orders/ID'),('capture','/v2/payments/captures/ID'),('refund','/v2/payments/refunds/ID'),('authorization','/v2/payments/authorizations/ID')])
def test_readonly_lifecycle(kind,path):
    def handler(r):
        if r.url.path.endswith('/token'):return token()
        assert r.method=='GET' and r.url.path==path
        return httpx.Response(200,json={'id':'ID'})
    a=adapter(handler);assert a.retrieve(kind,'ID').records==[{'id':'ID'}]
    with pytest.raises(ProviderError):a.retrieve(kind,'../../refund')


@pytest.mark.parametrize('result,expected',[('SUCCESS',True),('FAILURE',False)])
def test_official_signature_verification(result,expected):
    import json
    def handler(r):
        if r.url.path.endswith('/token'):return token()
        assert r.url.path=='/v1/notifications/verify-webhook-signature'
        data=json.loads(r.content)
        assert data['webhook_id']=='configured-id' and data['webhook_event']['id']=='WH-ID'
        assert data['transmission_id']=='transmission'
        return httpx.Response(200,json={'verification_status':result})
    headers={name:'transmission' for name in ('paypal-auth-algo','paypal-cert-url','paypal-transmission-id','paypal-transmission-sig','paypal-transmission-time')}
    a=adapter(handler);assert a.verify_webhook({'id':'WH-ID'},headers,'configured-id')==expected
    with pytest.raises(ProviderError):a.verify_webhook({}, {},'configured-id')


def test_production_and_missing_credentials_rejected():
    with pytest.raises(ProviderError):PayPalAdapter('id','secret','https://api-m.paypal.com')
    with pytest.raises(ProviderError):PayPalAdapter('','')


def capture():
    return {'schema_version':'paypal-webhook-v1','event_type':'PAYMENT.CAPTURE.COMPLETED','id':'WH-ID',
        'create_time':'2026-01-01T00:00:00Z','resource':{'id':'CAP-ID','status':'COMPLETED',
        'amount':{'value':'12.30','currency_code':'USD'},'supplementary_data':{'related_ids':{'order_id':'ORDER-ID'}}}}


def test_native_mapping_and_lifecycle_precision():
    payload=capture();definition=registry.resolve('paypal','paypal-webhook-v1').definition()
    result=normalize(payload,definition)
    assert result.output['amount_minor']==1230
    assert result.output['identifiers']['provider_transaction_id']=='CAP-ID'
    assert result.output['original_amount']=='12.30'
    payload['event_type']='PAYMENT.CAPTURE.REFUNDED';payload['resource']['status']='COMPLETED'
    result=normalize(payload,definition);assert result.output['event_type']=='refund'
    payload['resource']['amount']['value']=12.3
    assert normalize(payload,definition).output is None


def test_missing_fields_and_disputes_not_fabricated_chargebacks():
    payload=capture();definition=registry.resolve('paypal','paypal-webhook-v1').definition()
    payload['event_type']='CUSTOMER.DISPUTE.CREATED'
    assert normalize(payload,definition).output is None
    payload=capture();del payload['resource']['amount'];assert normalize(payload,definition).output is None


def test_reporting_signed_amount_and_unsupported_codes():
    definition=registry.resolve('paypal','paypal-reporting-v1').definition()
    payload={'schema_version':'paypal-reporting-v1','transaction_info':{'transaction_id':'TX-ID','transaction_event_code':'T1107',
        'transaction_status':'S','transaction_amount':{'value':'-12.30','currency_code':'USD'},'transaction_initiation_date':'2026-01-01T00:00:00Z'}}
    result=normalize(payload,definition);assert result.output['amount_minor']==-1230
    assert result.output['event_type']=='refund'
    payload['transaction_info']['transaction_event_code']='UNKNOWN';assert normalize(payload,definition).output is None


def test_fee_mapping_requires_actual_reported_fee():
    from app.connectors.mappings import fee_observation
    payload=capture()
    assert fee_observation(payload) is None
    payload['resource']['create_time']='2026-01-01T00:00:00Z'
    payload['resource']['seller_receivable_breakdown']={'paypal_fee':{'value':'0.65','currency_code':'USD'}}
    fee=fee_observation(payload)
    result=normalize(fee,registry.resolve('paypal','paypal-resource-fee-v2').definition())
    assert result.output['event_type']=='processing_fee' and result.output['amount_minor']==65
    assert payload['schema_version']=='paypal-webhook-v1'


def test_token_cache_shared_across_page_clients():
    from app.connectors.paypal import TokenState
    calls=[]
    def handler(request):calls.append(request);return token()
    state=TokenState()
    a=PayPalAdapter('id','secret',transport=httpx.MockTransport(handler),clock=lambda:0,token_state=state)
    a.authenticate();a.close()
    b=PayPalAdapter('id','secret',transport=httpx.MockTransport(handler),clock=lambda:0,token_state=state)
    b.authenticate();b.close()
    assert len(calls)==1
