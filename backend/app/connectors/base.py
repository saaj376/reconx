"""Read-only provider acquisition contracts; financial interpretation stays in Stage 4."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Capability(StrEnum):
    TRANSACTION_SEARCH = 'transaction_search'
    ORDER = 'order_retrieval'
    AUTHORIZATION = 'authorization_retrieval'
    CAPTURE = 'capture_retrieval'
    REFUND = 'refund_retrieval'
    BALANCE = 'balance_reporting'
    WEBHOOK = 'webhook_support'
    SETTLEMENT = 'settlement_reporting'
    PAYOUT = 'payout_retrieval'
    FILE_IMPORT = 'file_import'


class ProviderError(Exception):
    """Only fixed safe codes cross the adapter boundary, never provider response text."""
    def __init__(self, code: str, *, retryable=False, retry_after=0):
        self.code, self.retryable = code, retryable
        self.retry_after = min(3600, max(0, retry_after))
        super().__init__(code)


@dataclass(frozen=True)
class Page:
    payload: dict[str, Any]
    original_body: str
    endpoint: str
    records: list[dict]
    page: int
    total_pages: int


class ProviderAdapter(ABC):
    capabilities: frozenset[Capability] = frozenset()
    version = '1.0.0'

    def require(self, capability):
        if capability not in self.capabilities:
            raise ProviderError('unsupported_capability')

    @abstractmethod
    def authenticate(self): ...

    def validate_connection(self):
        self.authenticate()
        return {'authenticated': True, 'capabilities': sorted(self.capabilities)}

    def transactions(self, start, end, page=1, page_size=100, status=None):
        raise ProviderError('unsupported_capability')

    def retrieve(self, kind, identifier):
        raise ProviderError('unsupported_capability')

    def balances(self):
        raise ProviderError('unsupported_capability')

    def verify_webhook(self, payload, headers, webhook_id):
        raise ProviderError('unsupported_capability')


class ProviderRegistry:
    def __init__(self):
        self._factories = {}

    def register(self, name, factory):
        if name in self._factories:
            raise ValueError('Provider adapter already registered')
        self._factories[name] = factory

    def resolve(self, name, **kwargs):
        if name not in self._factories:
            raise ProviderError('adapter_unavailable')
        return self._factories[name](**kwargs)


class UnavailableAdapter(ProviderAdapter):
    """Visa foundation: no product selected; no financial capability claimed."""
    def authenticate(self):
        raise ProviderError('provider_product_not_configured')


class FileAdapter(ProviderAdapter):
    capabilities = frozenset({Capability.FILE_IMPORT})

    def authenticate(self):
        raise ProviderError('use_existing_authorized_ingestion')
