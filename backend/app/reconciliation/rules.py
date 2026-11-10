"""Independent exact/composite/temporal rules and hard financial constraints."""
from datetime import datetime
from app.reconciliation.contracts import Policy, Record

RULE_VERSION='1'

def reference_comparisons(left:Record,right:Record,policy:Policy):
    comparisons=[]
    if left.canonical_payment_id and right.canonical_payment_id:
        comparisons.append({'field':'canonical_payment_id','namespace':'explicit_payment_anchor','source':left.canonical_payment_id,
            'target':right.canonical_payment_id,'equal':left.canonical_payment_id==right.canonical_payment_id,'batch':False})
    if left.provider_id==right.provider_id:
        for name in ['provider_transaction_id','provider_event_id','payment_reference','internal_ledger_reference']:
            if name in left.references and name in right.references:
                comparisons.append({'field':name,'namespace':left.provider_id+':'+name,'source':left.references[name],
                    'target':right.references[name],'equal':left.references[name]==right.references[name],'batch':False})
    for bridge in policy.bridges:
        if str(bridge.source_provider_id)==left.provider_id and str(bridge.target_provider_id)==right.provider_id:
            a,b=left.references.get(bridge.source_field),right.references.get(bridge.target_field)
            if a is not None and b is not None:
                comparisons.append({'field':bridge.source_field+'='+bridge.target_field,'namespace':bridge.namespace,
                    'source':a,'target':b,'equal':a==b,'batch':bridge.batch_identity})
    return comparisons

def exact_reference(left,right,policy):
    return [r for r in reference_comparisons(left,right,policy) if r['equal']]

def composite(left,right,policy):
    fields=policy.composite_fields
    return bool(fields) and all(left.references.get(f) is not None and left.references.get(f)==right.references.get(f) for f in fields)

def temporal(left,right):
    try:
        a,b=datetime.fromisoformat(left.occurred_at),datetime.fromisoformat(right.occurred_at)
        if a.utcoffset() is None or b.utcoffset() is None:
            return None
        delta=abs(a-b)
        return delta.days*86400000000+delta.seconds*1000000+delta.microseconds
    except (ValueError,TypeError):
        return None

def constraints(left,right,policy,*,group=False):
    allowed=(left.event_type==right.event_type or (left.event_type,right.event_type) in policy.allowed_event_pairs)
    delta=temporal(left,right)
    parents=[left.references.get('parent_transaction_reference'),right.references.get('parent_transaction_reference')]
    comparisons=reference_comparisons(left,right,policy)
    # A shared batch key cannot erase conflicting transaction identity for ordinary pair matching.
    strong_conflict=any(not r['equal'] and not r['batch'] for r in comparisons)
    relation_bridge=any(r['equal'] and 'parent_transaction_reference' in r['field'] for r in comparisons)
    reversal_safe=not (left.event_type!=right.event_type and ('reversal' in left.event_type or 'reversal' in right.event_type)) or relation_bridge
    checks={
        'tenant':left.tenant_id==right.tenant_id,
        'currency':left.currency==right.currency and left.exponent==right.exponent and left.exponent is not None,
        'event_type':allowed and reversal_safe,
        'sign':left.amount_minor is not None and right.amount_minor is not None and (left.amount_minor<0)==(right.amount_minor<0),
        'validation':left.validation_status=='valid' and right.validation_status=='valid',
        'lifecycle':left.lifecycle_status not in ['failed','cancelled','unknown','pending','processing','recorded'] and right.lifecycle_status not in ['failed','cancelled','unknown','pending','processing','recorded'],
        'available':left.available_minor>0 and right.available_minor>0,
        'timestamp':delta is not None and delta<=policy.time_window_seconds*1000000,
        'parent_reference':not all(parents) or parents[0]==parents[1],
        'reference':not strong_conflict or group,
        'provider_pair':not policy.provider_pairs or (left.provider_id,right.provider_id) in [(str(a),str(b)) for a,b in policy.provider_pairs],
    }
    return checks

def evaluate(left,right,policy):
    refs=reference_comparisons(left,right,policy)
    equal=[r for r in refs if r['equal']]
    is_composite=composite(left,right,policy)
    checks=constraints(left,right,policy,group=policy.allow_batch and any(r["batch"] for r in equal))
    difference=left.available_minor-right.available_minor
    checks['amount']=abs(difference)<=policy.amount_tolerance_minor or (policy.allow_partial and bool(equal)) or (policy.allow_batch and any(r['batch'] for r in equal))
    delta=temporal(left,right)
    strategy='exact_reference' if equal else 'composite'
    if equal and delta is not None and delta>policy.exact_window_seconds*1000000:
        strategy='temporal'
    eligible=all(checks.values())
    auto=eligible and (bool(equal) or (is_composite and policy.composite_auto_accept))
    relation_bridge=any(r['equal'] and 'parent_transaction_reference' in r['field'] for r in refs)
    if any((row.event_type in ['refund','chargeback'] or 'reversal' in row.event_type) and not row.references.get('parent_transaction_reference') for row in [left,right]) and not relation_bridge:
        auto=False
    matched=[k for k,v in checks.items() if v]
    evidence={'strategy':strategy,'rule_id':'match.'+strategy,'rule_version':RULE_VERSION,
        'source_ids':[left.id],'target_ids':[right.id],'matched_attributes':matched,
        'unmatched_attributes':[k for k,v in checks.items() if not v],
        'amount_difference_minor':difference,'timestamp_difference_microseconds':delta,
        'reference_comparison':refs,'constraints':checks,'score':100 if equal else 60,
        'composite_comparison':{field:{'source':left.references.get(field),'target':right.references.get(field),
            'equal':left.references.get(field) is not None and left.references.get(field)==right.references.get(field)} for field in policy.composite_fields},
        'amounts':{'source_original_minor':left.amount_minor,'target_original_minor':right.amount_minor,
            'source_available_minor':left.available_minor,'target_available_minor':right.available_minor,
            'source_currency':left.currency,'target_currency':right.currency,'source_exponent':left.exponent,'target_exponent':right.exponent,
            'configured_tolerance_minor':policy.amount_tolerance_minor},
        'lifecycle_references':{'source_parent':left.references.get('parent_transaction_reference'),'target_parent':right.references.get('parent_transaction_reference')},
        'source_time':{'occurred_at':left.occurred_at,'original':left.original_timestamp,'timezone':left.source_timezone,'semantics':left.timestamp_semantics},
        'target_time':{'occurred_at':right.occurred_at,'original':right.original_timestamp,'timezone':right.source_timezone,'semantics':right.timestamp_semantics},
        'decision':'eligible' if eligible else 'conflict',
        'explanation':'Required constraints passed; uniqueness still required.' if eligible else 'Hard constraint failure; no score may override it.'}
    return {'left':[left.id],'right':[right.id],'evidence':evidence,'eligible':eligible,'automatic':auto,
        'batch_keys':[(r['namespace'],r['source']) for r in equal if r['batch']]}
