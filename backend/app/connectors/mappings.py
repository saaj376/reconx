"""Native PayPal schema manifests; unknown codes are quarantined by the existing engine."""
from app.normalization.base_adapter import DeclarativeAdapter
from app.normalization.registry import registry

COMMON = {'provider_transaction_id':'resource.id', 'merchant_order_id':'resource.supplementary_data.related_ids.order_id',
    'amount':'resource.amount.value', 'currency':'resource.amount.currency_code',
    'timestamp':'resource.create_time', 'status':'resource.status'}
STATUS = (('COMPLETED','completed'), ('PENDING','pending'), ('DENIED','failed'),
    ('DECLINED','failed'), ('CREATED','authorized'), ('VOIDED','cancelled'),
    ('PARTIALLY_REFUNDED','partially_refunded'), ('REFUNDED','refunded'), ('FAILED','failed'))
WEBHOOK_EVENTS = (('PAYMENT.CAPTURE.COMPLETED','capture'), ('PAYMENT.CAPTURE.DENIED','capture'),
    ('PAYMENT.CAPTURE.PENDING','capture'), ('PAYMENT.CAPTURE.DECLINED','capture'), ('PAYMENT.CAPTURE.REFUNDED','refund'),
    ('PAYMENT.AUTHORIZATION.CREATED','authorization'), ('PAYMENT.AUTHORIZATION.VOIDED','authorization_reversal'))
SUPPORTED_WEBHOOKS = frozenset(key for key,_ in WEBHOOK_EVENTS) | {'CUSTOMER.DISPUTE.CREATED','CUSTOMER.DISPUTE.UPDATED'}


def register_mappings():
    definitions = [DeclarativeAdapter('paypal','v1','paypal-webhook-v1',tuple({**COMMON,
        'event_type':'event_type','provider_event_id':'id',
        'timestamp':'create_time', 'parent_transaction_reference':'resource.supplementary_data.related_ids.capture_id'}.items()),
        WEBHOOK_EVENTS,STATUS,resource_identity=True)]
    for kind in ('capture','authorization','refund'):
        definitions.append(DeclarativeAdapter('paypal','v1','paypal-'+kind+'-v2',tuple({**COMMON,
            'event_type':'resource_kind', 'parent_transaction_reference':'resource.supplementary_data.related_ids.capture_id'}.items()),
            ((kind,kind),),STATUS,resource_identity=True))
    definitions.append(DeclarativeAdapter('paypal','v1','paypal-reporting-v1',tuple({
        'event_type':'transaction_info.transaction_event_code',
        'amount':'transaction_info.transaction_amount.value', 'currency':'transaction_info.transaction_amount.currency_code',
        'timestamp':'transaction_info.transaction_initiation_date', 'status':'transaction_info.transaction_status',
        'provider_transaction_id':'transaction_info.transaction_id',
        'parent_transaction_reference':'transaction_info.paypal_reference_id',
        'merchant_order_id':'transaction_info.invoice_id'}.items()),
        # Explicit narrow set. Do not classify all T00xx as captures or disputes as chargebacks.
        (('T0006','capture'), ('T0007','capture'), ('T1107','refund')),
        (('S','completed'),('P','pending'),('D','failed'),('V','reversed')),signed=True,resource_identity=True))
    definitions.extend([
        DeclarativeAdapter('paypal','v1','paypal-reporting-fee-v1',tuple({
            'event_type':'component_type','amount':'transaction_info.fee_amount.value',
            'currency':'transaction_info.fee_amount.currency_code',
            'timestamp':'transaction_info.transaction_initiation_date','status':'transaction_info.transaction_status',
            'provider_transaction_id':'transaction_info.transaction_id'}.items()),
            (('reported_fee','processing_fee'),),(('S','completed'),('P','pending'),('D','failed'),('V','reversed')),
            signed=True,resource_identity=True),
        DeclarativeAdapter('paypal','v1','paypal-resource-fee-v2',tuple({
            'event_type':'component_type','amount':'resource.seller_receivable_breakdown.paypal_fee.value',
            'currency':'resource.seller_receivable_breakdown.paypal_fee.currency_code',
            'timestamp':'resource.create_time','status':'resource.status',
            'provider_transaction_id':'resource.id'}.items()),
            (('reported_fee','processing_fee'),),STATUS,signed=True,resource_identity=True),
    ])
    for definition in definitions:
        registry.register(definition)


def fee_observation(payload):
    """A derived observation of an actually reported component, never a computed fee."""
    from app.normalization.base_adapter import field
    reporting = payload.get('schema_version') == 'paypal-reporting-v1'
    path = 'transaction_info.fee_amount' if reporting else 'resource.seller_receivable_breakdown.paypal_fee'
    fee = field(payload,path)
    if not isinstance(fee,dict) or not isinstance(fee.get('value'),str) or not isinstance(fee.get('currency_code'),str):
        return None
    return {**payload,'component_type':'reported_fee',
        'schema_version':'paypal-reporting-fee-v1' if reporting else 'paypal-resource-fee-v2'}
