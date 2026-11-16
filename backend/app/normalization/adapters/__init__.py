"""Built-in contracts; branded schemas are explicitly synthetic and never live API schemas."""
from app.models.enums import EventType
from app.normalization.base_adapter import DeclarativeAdapter
from app.normalization.registry import registry
from app.normalization.types import STATUSES

EVENTS = tuple((spelling, item.value) for item in EventType for spelling in [item.value, item.name]) + (('FEE_TAX','tax_on_fee'), ('fee_tax','tax_on_fee'))
STATUSES_MAP = tuple((spelling, value) for value in STATUSES for spelling in [value, value.upper()])
FIELDS = {'event_type':'event_type', 'amount':'amount', 'currency':'currency', 'timestamp':'occurred_at',
          'status':'status', 'provider_event_id':'event_id', 'provider_transaction_id':'transaction_id',
          'merchant_order_id':'order_id', 'payment_reference':'payment_reference',
          'parent_transaction_reference':'parent_transaction_id', 'settlement_batch_reference':'settlement_batch_id',
          'payout_reference':'payout_id', 'internal_ledger_reference':'ledger_reference'}

for version in ['v1', 'v2']:
    registry.register(DeclarativeAdapter('generic', version, 'generic-v1', tuple(FIELDS.items()),
        EVENTS + ((('SALE','capture'),) if version == 'v2' else ()), STATUSES_MAP, schema_required=False,
        timestamp_semantics_by_event=(('authorization','authorization_time'),('capture','capture_time'),
            ('refund','refund_time'),('settlement','settlement_time'),('payout','payout_time'))))

for name, schema, prefix, signed, illustrative, semantics in [
    ('paypal', 'paypal-synthetic-v1', 'synthetic_event.', False, True, 'provider_event_creation_time'),
    ('visa', 'visa-synthetic-v1', 'synthetic_record.', False, True, 'provider_event_creation_time'),
    ('internal_ledger', 'ledger-v1', 'entry.', True, False, 'ledger_posting_time')]:
    registry.register(DeclarativeAdapter(name, 'v1', schema, tuple((key, prefix+value) for key,value in FIELDS.items()),
        EVENTS, STATUSES_MAP, signed=signed, illustrative=illustrative, timestamp_semantics=semantics))

# Native acquisition schemas are separate from all synthetic fixture schemas.
from app.connectors.mappings import register_mappings
register_mappings()
