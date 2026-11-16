"""Official Sandbox REST acquisition. No money movement or provider-link following."""
import re
import threading
import time
from datetime import timezone, timedelta
import httpx
from app.connectors.base import ProviderAdapter, Capability, ProviderError, Page
from app.ingestion.payloads import parse_json
from app.services.persistence import InvalidOperation

SANDBOX = 'https://api-m.sandbox.paypal.com'


class TokenState:
    """Process-local cache shared by clients for one server credential slot."""
    def __init__(self):
        self.token, self.expires = None, 0
        self.lock = threading.Lock()



class PayPalAdapter(ProviderAdapter):
    capabilities = frozenset({Capability.TRANSACTION_SEARCH, Capability.ORDER,
        Capability.AUTHORIZATION, Capability.CAPTURE, Capability.REFUND,
        Capability.BALANCE, Capability.WEBHOOK})

    def __init__(self, client_id, client_secret, base_url=SANDBOX, *, transport=None, clock=time.monotonic, token_state=None):
        if base_url != SANDBOX:
            raise ProviderError('sandbox_origin_required')
        if not client_id or not client_secret:
            raise ProviderError('credentials_not_configured')
        self._id, self._secret = client_id, client_secret
        self._client = httpx.Client(base_url=SANDBOX, timeout=httpx.Timeout(20, connect=5),
            follow_redirects=False, transport=transport)
        self._state = token_state or TokenState()
        self._clock = clock

    def close(self):
        self._client.close()

    def _send(self, method, path, **kwargs):
        try:
            # Bounded responses avoid unbounded memory consumption from upstream.
            with self._client.stream(method, path, **kwargs) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 20 * 1024 * 1024:
                        raise ProviderError('provider_response_too_large')
                return response.status_code, response.headers, bytes(body)
        except httpx.TimeoutException:
            raise ProviderError('provider_timeout', retryable=True) from None
        except httpx.HTTPError:
            raise ProviderError('provider_transport_error', retryable=True) from None

    @staticmethod
    def _check(status, headers):
        if 200 <= status < 300:
            return
        if status == 429:
            value = headers.get('retry-after', '30')
            delay = int(value) if value.isdigit() else 30
            raise ProviderError('provider_rate_limited', retryable=True, retry_after=delay)
        if status >= 500:
            raise ProviderError('provider_unavailable', retryable=True)
        code = {401:'provider_authentication_failed', 403:'provider_permission_denied',
                404:'provider_resource_unavailable'}.get(status, 'provider_request_rejected')
        raise ProviderError(code)

    @staticmethod
    def _decode(body):
        try:
            payload = parse_json(body)
        except InvalidOperation:
            raise ProviderError('provider_invalid_json') from None
        if not isinstance(payload, dict):
            raise ProviderError('provider_invalid_schema')
        return payload

    def authenticate(self):
        with self._state.lock:
            if self._state.token and self._clock() < self._state.expires:
                return
            status, headers, body = self._send('POST', '/v1/oauth2/token',
                auth=(self._id, self._secret), data={'grant_type':'client_credentials'},
                headers={'Accept':'application/json'})
            self._check(status, headers)
            data = self._decode(body)
            token, expires = data.get('access_token'), data.get('expires_in')
            if not isinstance(token, str) or not token or isinstance(expires, bool) or not isinstance(expires, int) or expires <= 0:
                raise ProviderError('provider_invalid_token_response')
            self._state.token = token
            self._state.expires = self._clock() + max(1, expires - min(60, expires // 10))

    def _request(self, method, path, **kwargs):
        for attempt in range(2):
            self.authenticate()
            status, headers, body = self._send(method, path,
                headers={'Authorization':'Bearer '+self._state.token, 'Accept':'application/json',
                         'Content-Type':'application/json'}, **kwargs)
            if status == 401 and attempt == 0:
                with self._state.lock:
                    self._state.token, self._state.expires = None, 0
                continue
            self._check(status, headers)
            return self._decode(body), body.decode('utf-8')
        raise ProviderError('provider_authentication_failed')

    def transactions(self, start, end, page=1, page_size=100, status=None):
        if not start.tzinfo or not end.tzinfo or not start < end or end-start > timedelta(days=31):
            raise ProviderError('invalid_reporting_window')
        if not 1 <= page <= 1000 or not 1 <= page_size <= 500 or status not in (None,'D','P','S','V'):
            raise ProviderError('invalid_reporting_parameters')
        stamp = lambda t: t.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
        params = {'start_date':stamp(start), 'end_date':stamp(end), 'fields':'all',
            'page':page, 'page_size':page_size, 'balance_affecting_records_only':'N'}
        if status:
            params['transaction_status'] = status
        path = '/v1/reporting/transactions'
        data, body = self._request('GET', path, params=params)
        records, pages = data.get('transaction_details'), data.get('total_pages')
        if not isinstance(records,list) or any(not isinstance(r,dict) for r in records) or not isinstance(pages,int) or isinstance(pages,bool) or not 0 <= pages <= 1000:
            raise ProviderError('provider_invalid_pagination')
        if data.get('page',page) != page or len(records)>page_size or (pages == 0 and records):
            raise ProviderError('provider_invalid_pagination')
        return Page(data,body,path,records,page,max(1,pages))

    def retrieve(self, kind, identifier):
        endpoints = {'order':(Capability.ORDER,'/v2/checkout/orders/'),
            'authorization':(Capability.AUTHORIZATION,'/v2/payments/authorizations/'),
            'capture':(Capability.CAPTURE,'/v2/payments/captures/'),
            'refund':(Capability.REFUND,'/v2/payments/refunds/')}
        if kind not in endpoints or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',identifier):
            raise ProviderError('invalid_resource_reference')
        capability, prefix = endpoints[kind]
        self.require(capability)
        data, body = self._request('GET', prefix+identifier)
        return Page(data,body,prefix+identifier,[data],1,1)

    def balances(self):
        path = '/v1/reporting/balances'
        data, body = self._request('GET',path)
        return Page(data,body,path,[data],1,1)

    def verify_webhook(self, payload, headers, webhook_id):
        names = {'auth_algo':'paypal-auth-algo', 'cert_url':'paypal-cert-url',
            'transmission_id':'paypal-transmission-id', 'transmission_sig':'paypal-transmission-sig',
            'transmission_time':'paypal-transmission-time'}
        if not webhook_id or any(not headers.get(name) or len(headers[name])>4096 for name in names.values()):
            raise ProviderError('webhook_verification_metadata_missing')
        request = {field:headers[name] for field,name in names.items()}
        request.update(webhook_id=webhook_id, webhook_event=payload)
        data, _ = self._verify_request(request)
        return data.get('verification_status') == 'SUCCESS'

    def _verify_request(self, request):
        from app.ingestion.payloads import canonical
        return self._request('POST','/v1/notifications/verify-webhook-signature',content=canonical(request).encode())
