"""Pure, deterministic graph matching and bounded batch-pool allocation. No financial inference."""
from collections import defaultdict
from app.reconciliation.contracts import Record, Policy
from app.reconciliation.candidates import generate
from app.reconciliation.rules import evaluate, constraints, RULE_VERSION


def allocate(left,right,records):
    """Stable waterfall represents a declared batch pool, not inferred individual transactions."""
    available={identifier:records[identifier].available_minor for identifier in left+right}
    rows=[]
    for source in sorted(left):
        for target in sorted(right):
            amount=min(available[source],available[target])
            if amount:
                rows.append({'source_id':source,'target_id':target,'amount_minor':amount})
                available[source]-=amount; available[target]-=amount
    return rows


def reconcile(inputs,policy):
    policy=Policy.model_validate(policy) if isinstance(policy,dict) else policy
    rows=[Record.model_validate(r) if isinstance(r,dict) else r for r in inputs]
    records={r.id:r for r in rows}
    if len(records)!=len(rows): raise ValueError('Duplicate snapshot record ID')
    states={r.id:{'classification':'excluded' if r.exclusion else 'unmatched','reason':r.exclusion or 'no_candidate',
        'allocated_minor':0,'remaining_minor':r.available_minor} for r in rows}
    if len(rows)>policy.max_records:
        return {'candidates':[],'results':{k:v|{'classification':'pending_review','reason':'record_budget_exhausted'} for k,v in sorted(states.items())},'budget_exhausted':True}
    pairs,budget=generate(rows,policy)
    if budget:
        for state in states.values():
            if state['classification']!='excluded': state.update(classification='pending_review',reason=budget)
        return {'candidates':[],'results':dict(sorted(states.items())),'budget_exhausted':True}
    edges=[evaluate(records[a],records[b],policy) for a,b in pairs]
    graph=defaultdict(set)
    for index,edge in enumerate(edges):
        if edge['eligible']:
            for identifier in edge['left']+edge['right']: graph[identifier].add(index)
    # Duplicated stable transaction IDs within a dataset remain ambiguous even in a batch.
    duplicates=set(); identity=defaultdict(list)
    for row in rows:
        for field in ['provider_event_id','provider_transaction_id']:
            if row.references.get(field): identity[(row.side,row.provider_id,field,row.references[field],row.event_type)].append(row.id)
    for ids in identity.values():
        if len(ids)>1: duplicates.update(ids)
    visited=set(); proposals=[]
    for identifier in sorted(graph):
        if identifier in visited: continue
        pending=[identifier]; component=set(); edge_ids=set()
        while pending:
            item=pending.pop()
            if item in component: continue
            component.add(item); visited.add(item)
            for index in graph[item]:
                edge_ids.add(index)
                pending.extend(edges[index]['left']+edges[index]['right'])
        left=sorted(i for i in component if records[i].side=='left'); right=sorted(component-set(left))
        component_edges=[edges[i] for i in sorted(edge_ids)]
        batch_keys=set(component_edges[0]['batch_keys'])
        for e in component_edges[1:]: batch_keys.intersection_update(e['batch_keys'])
        batch=policy.allow_batch and batch_keys and len(component)<=policy.max_batch_records and not duplicates.intersection(component)
        # A pool must permit every distribution edge; checking only existing graph edges is insufficient.
        batch=bool(batch) and len(left)*len(right)<=policy.max_candidates and all(all(constraints(records[a],records[b],policy,group=True).values()) for a in left for b in right)
        unique=len(left)==len(right)==1 and not duplicates.intersection(component)
        if batch:
            evidence={'strategy':'batch','rule_id':'match.batch','rule_version':RULE_VERSION,'source_ids':left,'target_ids':right,
                'matched_attributes':['declared_batch_identity','currency','event_type','timestamp','conservation'],
                'unmatched_attributes':[],'amount_difference_minor':sum(records[i].available_minor for i in left)-sum(records[i].available_minor for i in right),
                'timestamp_difference_microseconds':max(e['evidence']['timestamp_difference_microseconds'] for e in component_edges),
                'reference_comparison':sorted(batch_keys),'constraints':{'all_distribution_edges':True},
                'score':100,'decision':'eligible','explanation':'Explicit shared batch identity; bounded pool distribution, no subset guessing.',
                'pair_evidence':[e['evidence'] for e in component_edges]}
            balanced=evidence['amount_difference_minor']==0
            auto=(balanced or policy.allow_partial)
            proposals.append({'left':left,'right':right,'evidence':evidence,'eligible':True,'automatic':auto,
                'allocations':allocate(left,right,records),'decision':'accepted' if auto else 'pending_review'})
        elif unique:
            edge=component_edges[0]
            edge['allocations']=allocate(left,right,records)
            edge['decision']='accepted' if edge['automatic'] else 'pending_review'
            proposals.append(edge)
        else:
            for edge in component_edges:
                edge['allocations']=allocate(edge['left'],edge['right'],records)
                edge['decision']='ambiguous'
                edge['automatic']=False
                edge['evidence']['duplicate_stable_identity']=bool(duplicates.intersection(component))
                edge['evidence']['explanation']='Multiple plausible or duplicate candidates; no arbitrary tie-breaking.'
                proposals.append(edge)
    for edge in edges:
        if not edge['eligible']:
            proposals.append(edge|{'decision':'conflict','allocations':[]})
    contested={identifier for edge in edges if not edge['eligible'] and any(r['equal'] for r in edge['evidence']['reference_comparison']) for identifier in edge['left']+edge['right']}
    for proposal in proposals:
        if proposal['decision']=='accepted' and contested.intersection(proposal['left']+proposal['right']):
            proposal['decision']='pending_review'
            proposal['evidence']['explanation']='A shared identity also has conflicting candidates; review is required.'
        proposal.pop('batch_keys',None)
        proposal['evidence']['decision']=proposal['decision']
        proposal['evidence']['allocation_information']=proposal['allocations']
        for identifier in proposal['left']+proposal['right']:
            state=states[identifier]
            if state['classification']=='excluded': continue
            if proposal['decision']=='accepted':
                used=sum(a['amount_minor'] for a in proposal['allocations'] if identifier in [a['source_id'],a['target_id']])
                state.update(allocated_minor=used,remaining_minor=records[identifier].available_minor-used,
                    classification='matched' if used==records[identifier].available_minor else 'partially_matched',reason=proposal['evidence']['rule_id'])
            elif state['classification'] not in ['matched','partially_matched']:
                kind={'ambiguous':'ambiguous','conflict':'conflict','pending_review':'pending_review'}[proposal['decision']]
                if {'unmatched':0,'pending_review':1,'conflict':2,'ambiguous':3}.get(state['classification'],0) > {'pending_review':1,'conflict':2,'ambiguous':3}[kind]: continue
                state.update(classification=kind,reason=proposal['evidence']['rule_id'])
    proposals.sort(key=lambda p:(p['left'],p['right'],p['evidence']['rule_id']))
    return {'candidates':proposals,'results':dict(sorted(states.items())),'budget_exhausted':False}
