"""Reference/composite blocking; budgets fail closed instead of picking a truncated winner."""
from collections import defaultdict
from app.reconciliation.contracts import Policy

def generate(records,policy:Policy):
    left=sorted([r for r in records if r.side=='left' and not r.exclusion],key=lambda r:r.id)
    right=sorted([r for r in records if r.side=='right' and not r.exclusion],key=lambda r:r.id)
    index=defaultdict(set)
    for r in right:
        for key,value in r.references.items(): index[('ref',r.provider_id,key,value)].add(r.id)
        if r.canonical_payment_id: index[('payment',r.canonical_payment_id)].add(r.id)
        if policy.composite_fields and all(r.references.get(f) is not None for f in policy.composite_fields):
            index[('composite',tuple(r.references[f] for f in policy.composite_fields))].add(r.id)
    pairs=[]
    for l in left:
        ids=set()
        for key in ['provider_transaction_id','provider_event_id','payment_reference','internal_ledger_reference']:
            if key in l.references: ids.update(index[('ref',l.provider_id,key,l.references[key])])
        if l.canonical_payment_id: ids.update(index[('payment',l.canonical_payment_id)])
        for bridge in policy.bridges:
            if str(bridge.source_provider_id)==l.provider_id and bridge.source_field in l.references:
                ids.update(index[('ref',str(bridge.target_provider_id),bridge.target_field,l.references[bridge.source_field])])
        if policy.composite_fields and all(l.references.get(f) is not None for f in policy.composite_fields):
            ids.update(index[('composite',tuple(l.references[f] for f in policy.composite_fields))])
        if len(ids)>policy.max_candidates_per_record or len(pairs)+len(ids)>policy.max_candidates:
            return [],'candidate_budget_exhausted'
        pairs.extend((l.id,rid) for rid in sorted(ids))
    return pairs,None
