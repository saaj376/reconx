"""Keep source identifier namespaces intact; never invent payment or lifecycle identities."""
from app.normalization.types import Finding
IDENTIFIERS = ['provider_event_id','provider_transaction_id','merchant_order_id','payment_reference',
               'parent_transaction_reference','settlement_batch_reference','payout_reference','internal_ledger_reference']

def extract_identifiers(values,event_type):
    identifiers, findings = {}, []
    def add(code,severity,name,message):
        findings.append(Finding('semantic.identifiers',code,severity,name,message))
    for name in IDENTIFIERS:
        value=values.get(name)
        if value is not None:
            if not isinstance(value,str) or not value or len(value)>255:
                add('invalid_identifier','error',name,'Identifiers must be nonempty original strings of at most 255 characters.')
            else:
                identifiers[name]=value
    reference=next((identifiers[k] for k in ['provider_transaction_id','provider_event_id','payment_reference','internal_ledger_reference'] if k in identifiers),None)
    if reference is None:
        add('missing_source_reference','error','source_reference','At least one explicit source event, transaction, payment or ledger reference is required.')
    if 'merchant_order_id' not in identifiers:
        add('missing_order_reference','warning','merchant_order_id','Merchant order reference is absent; no payment identity is inferred.')
    if event_type and (event_type.endswith('_reversal') or event_type in ['refund','chargeback']) and 'parent_transaction_reference' not in identifiers:
        add('missing_parent_reference','warning','parent_transaction_reference','Lifecycle parent reference is absent; lifecycle links will not be guessed.')
    return identifiers,reference,tuple(findings)
