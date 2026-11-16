from app.connectors.base import ProviderRegistry, UnavailableAdapter, FileAdapter
from app.connectors.paypal import PayPalAdapter

registry = ProviderRegistry()
registry.register('paypal', PayPalAdapter)
registry.register('visa', UnavailableAdapter)
for name in ('csv', 'json', 'internal_ledger'):
    registry.register(name, FileAdapter)
