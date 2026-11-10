"""Pure financial checks over a pinned evidence snapshot; no source writes or AI calls."""
from collections import defaultdict,Counter
from dataclasses import dataclass,field,asdict
from datetime import datetime,timedelta
from decimal import Decimal,localcontext
from app.financial_integrity.contracts import COMPONENTS,COMPONENT_EVENTS,VerificationPolicy,RULE_VERSION
from app.financial_integrity.money import currency,minor,exact,MoneyError
from app.financial_integrity.fees import calculate_fee

RULES=[
 ('currency.precision','CURRENCY_INTEGRITY','Pinned currency metadata and exact minor-unit/original amount agreement'),
 ('reconciliation.coverage','ALLOCATION_INTEGRITY','Completed matching and scope coverage, distinct from financial truth'),
 ('allocation.conservation','ALLOCATION_INTEGRITY','Global endpoint capacity, group conservation, dimensions and unique effects'),
 ('settlement.source','SETTLEMENT_INTEGRITY','Original statement reference and completed settlement status'),
 ('settlement.equation','SETTLEMENT_INTEGRITY','Explicit signed gross-to-net component equation'),
 ('settlement.components','AMOUNT_INTEGRITY','Observed components equal compatible allocated source observations'),
 ('settlement.period','SETTLEMENT_INTEGRITY','Gross source event times belong to the declared settlement period'),
 ('fee.schedule','FEE_INTEGRITY','Effective provider/type/currency fee schedule and exact observed pricing'),
 ('tax.schedule','TAX_INTEGRITY','Effective fee-tax rule with explicit taxable parent fee'),
 ('reserve.schedule','RESERVE_INTEGRITY','Fixed/percentage reserve creation rule against its declared base'),
 ('lifecycle.parent','LIFECYCLE_INTEGRITY','Explicit provider-scoped parent type, reference and event-time ordering'),
 ('lifecycle.capacity','REFUND_INTEGRITY','Cumulative capture/refund/reversal/chargeback capacity without conflating types'),
 ('lifecycle.duplicates','REVERSAL_INTEGRITY','Duplicated stable refund/reversal transaction identities'),
 ('reserve.balance','RESERVE_INTEGRITY','Creation plus signed adjustments minus cumulative releases'),
 ('payout.amount','PAYOUT_INTEGRITY','Observed payout equals settlement allocations plus documented payout adjustment'),
 ('payout.coverage','PAYOUT_INTEGRITY','Payout/settlement allocations, outstanding balances and missing payouts'),
 ('payout.source','PAYOUT_INTEGRITY','Statement-backed payout reference, currency, status and dates; no bank-arrival inference'),
 ('payout.reversal','REVERSAL_INTEGRITY','Explicit original payout and bounded source-backed reversal'),
 ('ledger.balance','LEDGER_INTEGRITY','Completed double-entry journal debit/credit equality'),
 ('ledger.accounts','LEDGER_INTEGRITY','Accounts are present in the pinned documented account registry'),
 ('ledger.source','LEDGER_INTEGRITY','Each line retains a source document or canonical event reference'),
 ('ledger.reversal','REVERSAL_INTEGRITY','Reversal journals mirror original account movements and preserve references'),
 ('ledger.duplicate_posting','LEDGER_INTEGRITY','Identical source-backed journal postings under different posting identities'),
 ('evidence.coverage','AMOUNT_INTEGRITY','Missing or ambiguous required financial evidence cannot pass verification'),
]

def catalogue():
    return [{'rule_id':i,'name':i.replace('.',' ').replace('_',' ').title(),'category':c,'description':d,'version':RULE_VERSION,
        'severity':'high','enabled':True,'applicable_event_types':[],'applicable_providers':[],'applicable_currencies':[],
        'effective_from':None,'effective_to':None} for i,c,d in RULES]

@dataclass
class Check:
    rule_id:str
    category:str
    status:str
    code:str
    explanation:str
    event_ids:list[str]=field(default_factory=list)
    settlement_id:str|None=None
    payout_id:str|None=None
    journal_id:str|None=None
    expected_minor:str|None=None
    observed_minor:str|None=None
    difference_minor:str|None=None
    currency:str|None=None
    exponent:int|None=None
    evidence:dict=field(default_factory=dict)
    required:bool=True
    severity:str='high'
    rule_version:str=RULE_VERSION

class Evaluation:
    def __init__(self,snapshot,policy):
        self.snapshot=snapshot; self.policy=policy; self.checks=[]
        self.events={e['id']:e for e in snapshot.get('events',[])}
        self.zero_declarations=defaultdict(set)
        for statement in snapshot.get('settlements',[]):
            if statement.get('raw_event_id'):
                covered={a['event_id'] for a in statement.get('allocations',[])}
                for component,value in statement.get('components',{}).items():
                    if value==0: self.zero_declarations[component].update(covered)
        self.index=defaultdict(list)
        for e in self.events.values():
            for ref in set([e.get('source_reference'),e.get('references',{}).get('provider_transaction_id'),e.get('references',{}).get('provider_event_id')])-{None,''}:
                self.index[(e['provider_id'],ref)].append(e)
    def emit(self,rule,status,code,explanation,**kwargs):
        for name in ['expected_minor','observed_minor','difference_minor']:
            if kwargs.get(name)=='None': kwargs[name]=None
        if not kwargs.get('evidence'):
            kwargs['evidence']={'scope':self.snapshot.get('scope','reconciliation'),'reconciliation_run_id':self.snapshot.get('reconciliation_run_id'),'source_counts':{key:len(self.snapshot.get(key,[])) for key in ['events','settlements','payouts','journals']}}
        category=next(category for key,category,_ in RULES if key==rule)
        self.checks.append(Check(rule,category,status,code,explanation,**kwargs))
    def compare(self,rule,expected,observed,code,explanation,tolerance=0,**kwargs):
        if expected is None or observed is None:
            self.emit(rule,'NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Required value is absent; no zero was substituted.',evidence={'expected':str(expected),'observed':str(observed),**kwargs.pop('evidence',{})},**kwargs); return
        with localcontext() as ctx:
            ctx.prec=250; a,b=exact(expected),exact(observed); difference=b-a
            status='VERIFIED' if difference==0 else 'VERIFIED_WITH_WARNINGS' if abs(difference)<=tolerance else 'FAILED'
        self.emit(rule,status,code if status=='FAILED' else 'TOLERANCE_APPLIED' if status.endswith('WARNINGS') else 'CHECK_PASSED',explanation,
            expected_minor=str(a),observed_minor=str(b),difference_minor=str(difference),**kwargs)
    def parent(self,event,types,emit=True):
        direct=event.get('parent_event_id'); ref=event.get('references',{}).get('parent_transaction_reference')
        candidates=[self.events[direct]] if direct in self.events else self.index.get((event['provider_id'],ref),[]) if ref else []
        candidates=[p for p in candidates if p['provider_id']==event['provider_id']]
        compatible=[p for p in candidates if p['event_type'] in types and p['id']!=event['id']]
        parent=compatible[0] if len(compatible)==1 else None
        if emit:
            kwargs={'event_ids':[event['id']]+([parent['id']] if parent else []),'evidence':{'parent_reference':ref,'parent_event_id':direct,'candidate_ids':[p['id'] for p in candidates],'required_types':list(types)}}
            if len(compatible)>1: self.emit('lifecycle.parent','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Parent reference identifies multiple observations; no parent was guessed.',**kwargs)
            elif parent is None: self.emit('lifecycle.parent','FAILED' if candidates else 'NOT_VERIFIABLE','INVALID_LIFECYCLE' if candidates else 'INCOMPLETE_FINANCIAL_EVIDENCE','Original parent type/reference is incompatible.' if candidates else 'Original parent evidence is absent, possibly due to out-of-order arrival.',**kwargs)
            elif parent['currency']!=event['currency'] or parent['exponent']!=event['exponent']:
                self.emit('lifecycle.parent','FAILED','CURRENCY_INTEGRITY_FAILURE','Lifecycle links cannot mix currencies or exponents.',**kwargs); parent=None
            elif datetime.fromisoformat(event['occurred_at'])+timedelta(seconds=self.policy.lifecycle_clock_skew_seconds)<datetime.fromisoformat(parent['occurred_at']):
                self.emit('lifecycle.parent','FAILED','INVALID_LIFECYCLE','Child event time precedes original event time beyond the configured clock allowance.',**kwargs); parent=None
            else: self.emit('lifecycle.parent','VERIFIED','CHECK_PASSED','Parent relationship and event-time chronology are established; ingestion order was ignored.',**kwargs)
        return parent


def verify_currency(v):
    objects=[(e,e.get('amount_minor')) for e in v.events.values()]
    objects += [(s,s.get('components',{}).get('net')) for s in v.snapshot.get('settlements',[])]
    objects += [(p,p.get('amount_minor')) for p in v.snapshot.get('payouts',[])]
    objects += [(j,None) for j in v.snapshot.get('journals',[])]
    for obj,value in objects:
        if obj['id'] in v.events:
            usable=obj.get('validation_status')=='valid' and obj.get('lifecycle_status') not in [None,'recorded','unknown','pending','processing','failed','cancelled']
            v.emit('evidence.coverage','VERIFIED' if usable else 'NOT_VERIFIABLE','CHECK_PASSED' if usable else 'INCOMPLETE_FINANCIAL_EVIDENCE',
                'Financial observations require validated, final lifecycle evidence; unfinished or failed observations cannot establish completed financial effects.',
                event_ids=[obj['id']],evidence={'validation_status':obj.get('validation_status'),'lifecycle_status':obj.get('lifecycle_status')})
        try:
            metadata=currency(obj['currency'],obj['exponent'])
            if value is not None: minor(value)
            if obj['id'] in v.events:
                if obj.get('tenant_id')!=v.snapshot['tenant_id']: raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Financial source belongs to a different tenant')
                if value is not None and value<0 and obj.get('event_type')!='adjustment': raise MoneyError('CURRENCY_INTEGRITY_FAILURE','This financial model requires nonnegative event magnitudes; adjustments carry explicit signs')
            if obj.get('original_amount') is not None:
                with localcontext() as ctx:
                    ctx.prec=250
                    if exact(obj['original_amount'])*(Decimal(10)**obj['exponent'])!=value: raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Original amount and canonical minor amount differ')
            elif obj['id'] in v.events: raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Original monetary representation is unavailable')
            v.emit('currency.precision','VERIFIED','CHECK_PASSED','Pinned currency/exponent and exact source representation are compatible.',event_ids=[obj['id']] if obj['id'] in v.events else [],evidence={'object_id':obj['id'],'metadata':metadata,'original_amount':obj.get('original_amount'),'observed_minor':value})
        except (MoneyError,KeyError) as exc:
            v.emit('currency.precision','NOT_VERIFIABLE' if value is None else 'FAILED',getattr(exc,'code','CURRENCY_INTEGRITY_FAILURE'),str(exc),evidence={'object_id':obj.get('id'),'original_currency':obj.get('currency'),'exponent':obj.get('exponent'),'observed_minor':str(value)})


def verify_allocations(v):
    rows=v.snapshot.get('match_allocations',[]); members=v.snapshot.get('group_members',[])
    totals=defaultdict(int); group_totals=defaultdict(int); effects=set()
    for a in rows:
        left,right=v.events.get(a['source_event_id']),v.events.get(a['target_event_id'])
        dims=left and right and left['tenant_id']==right['tenant_id']==v.snapshot['tenant_id'] and left['currency']==right['currency']==a['currency'] and left['exponent']==right['exponent']==a['exponent']
        quantity=a['amount_minor']; key=(a['candidate_id'],a['source_event_id'],a['target_event_id'])
        ok=dims and type(quantity) is int and quantity>0 and key not in effects
        v.emit('allocation.conservation','VERIFIED' if ok else 'NOT_VERIFIABLE' if left is None or right is None else 'FAILED','CHECK_PASSED' if ok else 'INCOMPLETE_FINANCIAL_EVIDENCE' if left is None or right is None else 'CURRENCY_INTEGRITY_FAILURE' if not dims else 'ALLOCATION_OVERFLOW',
            'Explicit pair dimensions, direction and duplicate-effect checks.',event_ids=[a['source_event_id'],a['target_event_id']],evidence={'allocation':a,'dimensions_compatible':bool(dims),'unique_effect':key not in effects})
        effects.add(key)
        if not ok: continue
        for identifier,side in [(a['source_event_id'],'left'),(a['target_event_id'],'right')]:
            totals[identifier]+=quantity; group_totals[(a['match_group_id'],identifier,side)]+=quantity
    for identifier,total in totals.items():
        event=v.events[identifier]; capacity=abs(event['amount_minor']) if event.get('amount_minor') is not None else None
        v.emit('allocation.conservation','VERIFIED' if capacity is not None and total<=capacity else 'FAILED','CHECK_PASSED' if capacity is not None and total<=capacity else 'ALLOCATION_OVERFLOW',
            'Global allocated magnitude must not exceed the canonical eligible magnitude.',event_ids=[identifier],expected_minor=str(capacity) if capacity is not None else None,observed_minor=str(total),
            difference_minor=str(total-capacity) if capacity is not None else None,currency=event['currency'],exponent=event['exponent'],evidence={'remaining_minor':capacity-total if capacity is not None else None})
    for m in members:
        v.compare('allocation.conservation',m['amount_minor'],group_totals[(m['match_group_id'],m['event_id'],m['side'])],'ALLOCATION_OVERFLOW','Group member and pairwise allocations must conserve exactly.',event_ids=[m['event_id']],currency=m['currency'],exponent=m['exponent'],evidence={'member':m})
    if not rows and not members: v.emit('allocation.conservation','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','No Stage 5 pairwise matching allocation evidence was supplied.')


def verify_lifecycle(v):
    parent_types={'authorization_reversal':['authorization'],'capture_reversal':['capture'],'refund':['capture'],'refund_reversal':['refund'],
        'chargeback':['capture'],'chargeback_reversal':['chargeback'],'payout_reversal':['payout']}
    children=defaultdict(lambda:defaultdict(list)); stable=defaultdict(list)
    for event in v.events.values():
        kind=event['event_type']; reference=event.get('references',{}).get('provider_transaction_id') or event.get('references',{}).get('provider_event_id')
        if reference and kind in parent_types: stable[(event['provider_id'],kind,reference)].append(event['id'])
        types=parent_types.get(kind)
        if kind=='capture' and (v.policy.capture_requires_authorization or event.get('parent_event_id') or event.get('references',{}).get('parent_transaction_reference')): types=['authorization']
        if types:
            parent=v.parent(event,types)
            if parent:
                children[parent['id']][kind].append(event)
                used=abs(event['amount_minor']) if event.get('amount_minor') is not None else None
                limit=abs(parent['amount_minor']) if parent.get('amount_minor') is not None else None
                v.emit('lifecycle.capacity','VERIFIED' if used is not None and limit is not None and used<=limit else 'FAILED','CHECK_PASSED' if used is not None and limit is not None and used<=limit else 'OVER_REFUND' if kind=='refund' else 'INVALID_REVERSAL',
                    'Each lifecycle movement is bounded by its original observation.',event_ids=[parent['id'],event['id']],expected_minor=str(limit),observed_minor=str(used),currency=event['currency'],exponent=event['exponent'],evidence={'event_type':kind})
    for key,ids in stable.items():
        if len(ids)>1: v.emit('lifecycle.duplicates','FAILED','DUPLICATE_REFUND' if key[1]=='refund' else 'INVALID_REVERSAL','Stable provider lifecycle identity was recorded more than once.',event_ids=ids,evidence={'provider_id':key[0],'event_type':key[1],'reference':key[2]})
    for parent_id,kinds in children.items():
        parent=v.events[parent_id]
        if parent.get('amount_minor') is None: continue
        capacity=abs(parent['amount_minor']); used={kind:sum(abs(e['amount_minor']) for e in values if e.get('amount_minor') is not None) for kind,values in kinds.items()}
        if parent['event_type']=='capture':
            refunded=used.get('refund',0)-sum(abs(r['amount_minor']) for refund in kinds.get('refund',[]) for r in children.get(refund['id'],{}).get('refund_reversal',[]))
            charged=used.get('chargeback',0)-sum(abs(r['amount_minor']) for charge in kinds.get('chargeback',[]) for r in children.get(charge['id'],{}).get('chargeback_reversal',[]))
            total=used.get('capture_reversal',0)+refunded+charged
        elif parent['event_type']=='authorization': total=used.get('capture',0)+used.get('authorization_reversal',0)
        else: total=sum(used.values())
        ok=0<=total<=capacity
        v.emit('lifecycle.capacity','VERIFIED' if ok else 'FAILED','CHECK_PASSED' if ok else 'OVER_REFUND' if kinds.get('refund') else 'INVALID_REVERSAL',
            'Distinct cumulative lifecycle movements, net of their explicitly linked reversals, must remain within original capacity.',event_ids=[parent_id]+[e['id'] for values in kinds.values() for e in values],
            expected_minor=str(capacity),observed_minor=str(total),difference_minor=str(total-capacity),currency=parent['currency'],exponent=parent['exponent'],evidence={'movements_by_type':used,'remaining_minor':capacity-total,'refund_extent':'full' if total==capacity else 'partial'})
    if not any(e['event_type'] in parent_types for e in v.events.values()):
        v.emit('lifecycle.parent','VERIFIED','CHECK_PASSED','No dependent refund/reversal/chargeback observations occur in this pinned scope; no future absence is asserted.')


def verify_reserves(v):
    roots=[e for e in v.events.values() if e['event_type']=='reserve']; moves=defaultdict(list)
    for event in v.events.values():
        if event['event_type']=='reserve_release':
            parent=v.parent(event,['reserve'])
            if parent: moves[parent['id']].append(event)
        elif event['event_type']=='adjustment' and (event.get('parent_event_id') or event.get('references',{}).get('parent_transaction_reference')):
            parent=v.parent(event,['reserve'],emit=False)
            if parent: moves[parent['id']].append(event)
    for root in roots:
        balance=root.get('amount_minor'); history=[]
        if balance is None:
            v.emit('reserve.balance','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Reserve creation amount is unknown.',event_ids=[root['id']]); continue
        ok=balance>=0
        for event in sorted(moves[root['id']],key=lambda e:(e['occurred_at'],e['id'])):
            if event['currency']!=root['currency'] or event['exponent']!=root['exponent'] or event.get('amount_minor') is None: ok=False; continue
            delta=-event['amount_minor'] if event['event_type']=='reserve_release' else event['amount_minor']
            balance=balance+delta
            if balance<0 or event['event_type']=='reserve_release' and event['amount_minor']<0: ok=False
            history.append({'event_id':event['id'],'kind':event['event_type'],'movement_minor':delta,'outstanding_minor':balance})
        v.emit('reserve.balance','VERIFIED' if ok else 'FAILED','CHECK_PASSED' if ok else 'RESERVE_RELEASE_MISMATCH','Outstanding reserve equals explicit creation plus adjustments minus releases; event time, not arrival order, determines movements.',
            event_ids=[root['id']]+[e['id'] for e in moves[root['id']]],expected_minor='0',observed_minor=str(balance),currency=root['currency'],exponent=root['exponent'],evidence={'creation_minor':root.get('amount_minor'),'movements':history,'remaining_minor':balance})
    if not roots:
        statements=v.snapshot.get('settlements',[])
        declared=bool(statements) and all(all(s.get('components',{}).get(c)==0 for c in ['reserve','reserve_release','reserve_adjustment']) for s in statements)
        v.emit('reserve.balance','VERIFIED' if declared else 'NOT_VERIFIABLE','CHECK_PASSED' if declared else 'INCOMPLETE_FINANCIAL_EVIDENCE',
            'Statements explicitly declare no reserve activity.' if declared else 'No source-backed reserve balance or explicit zero declaration is available.')


def verify_fees(v):
    kinds={'processing_fee':('fee.schedule','FEE_MISMATCH'),'tax_on_fee':('tax.schedule','FEE_TAX_MISMATCH'),'reserve':('reserve.schedule','RESERVE_MISMATCH')}
    grouped=defaultdict(list); eligible_providers={str(i) for i in v.policy.fee_provider_ids}
    for event in v.events.values():
        if event['event_type'] not in kinds or eligible_providers and event['provider_id'] not in eligible_providers: continue
        types=['processing_fee'] if event['event_type']=='tax_on_fee' else ['capture','refund','payout','settlement']
        parent=v.parent(event,types)
        if parent: grouped[(parent['id'],event['event_type'])].append(event)
    bases=[(e,'processing_fee') for e in v.events.values() if e['event_type']=='capture' and (not eligible_providers or e['provider_id'] in eligible_providers)]
    bases += [(e,'tax_on_fee') for e in v.events.values() if e['event_type']=='processing_fee' and (not eligible_providers or e['provider_id'] in eligible_providers)]
    configured_types={(p['provider_id'],kind,event_type) for p in v.snapshot.get('fee_policies',[]) if p['configuration_status']=='active' for event_type in p['event_types'] for kind in [{'processing_fee':'processing_fee','fee_tax':'tax_on_fee','reserve':'reserve'}[p['kind']]]}
    base_keys={(base['id'],kind) for base,kind in bases}
    bases += [(e,kind) for e in v.events.values() for kind in ['processing_fee','tax_on_fee','reserve'] if (not eligible_providers or e['provider_id'] in eligible_providers) and (e['provider_id'],kind,e['event_type']) in configured_types and (e['id'],kind) not in base_keys]

    known={(e['id'],kind) for e,kind in bases}
    bases += [(v.events[parent],kind) for parent,kind in grouped if (parent,kind) not in known]
    if not bases: v.emit('fee.schedule','NOT_VERIFIABLE','UNSUPPORTED_FEE_POLICY','No applicable transaction fee pricing evidence or explicitly supported fee base is available.'); return
    for base,kind in bases:
        observed_events=grouped.get((base['id'],kind),[]); observed=None
        if observed_events and all(e.get('amount_minor') is not None for e in observed_events): observed=sum(e['amount_minor'] for e in observed_events)
        component={'processing_fee':'fee','tax_on_fee':'tax','reserve':'reserve'}[kind]
        if not observed_events:
            if base['id'] in v.zero_declarations[component]: observed=0
        rule_id,code=kinds[kind]
        date=datetime.fromisoformat(base['occurred_at']); policy_kind={'tax_on_fee':'fee_tax'}.get(kind,kind)
        policies=[p for p in v.snapshot.get('fee_policies',[]) if p['provider_id']==base['provider_id'] and p['kind']==policy_kind and p['currency']==base['currency'] and p['exponent']==base['exponent'] and base['event_type'] in p['event_types'] and p['configuration_status']=='active'
            and datetime.fromisoformat(p['effective_from'])<=date and (not p.get('effective_to') or date<datetime.fromisoformat(p['effective_to']))]
        ids=[base['id']]+[e['id'] for e in observed_events]
        if len(policies)!=1:
            v.emit(rule_id,'NOT_VERIFIABLE','UNSUPPORTED_FEE_POLICY','Exactly one effective documented/synthetic fee rule must apply; none or ambiguous schedules cannot pass.',event_ids=ids,evidence={'applicable_rule_versions':[(p['rule_id'],p['version']) for p in policies]}); continue
        try:
            if base.get('amount_minor') is None: raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Fee base precision is unavailable')
            expected,evidence=calculate_fee(abs(base['amount_minor']),policies[0])
            v.compare(rule_id,expected,observed,code,'Expected configured fee compared with separately observed financial fee events or an explicit statement zero.',
                event_ids=ids,currency=base['currency'],exponent=base['exponent'],evidence=evidence,tolerance=v.policy.tolerance_minor)
        except MoneyError as exc:
            v.emit(rule_id,'NOT_VERIFIABLE' if exc.code=='UNSUPPORTED_FEE_POLICY' else 'FAILED',exc.code,str(exc),event_ids=ids,evidence={'rule':policies[0]})


def verify_settlements(v):
    rows=v.snapshot.get('settlements',[])
    if not rows: v.emit('settlement.source','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','No settlement statement was supplied.'); return
    for settlement in rows:
        sid=settlement['id']; dims={'settlement_id':sid,'currency':settlement['currency'],'exponent':settlement['exponent']}
        source_ok=bool(settlement.get('raw_event_id')) and settlement.get('status')=='completed'
        v.emit('settlement.source','VERIFIED' if source_ok else 'NOT_VERIFIABLE','CHECK_PASSED' if source_ok else 'INCOMPLETE_FINANCIAL_EVIDENCE','Settlement requires its original statement reference and completed source status.',settlement_id=sid,evidence={'raw_event_id':settlement.get('raw_event_id'),'status':settlement.get('status'),'reference':settlement.get('reference')})
        components=settlement.get('components',{}); missing=[name for name in v.policy.equation if components.get(name) is None]
        if missing: v.emit('settlement.equation','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Required settlement components are unknown; none were treated as zero.',settlement_id=sid,evidence={'missing_components':missing,'observed_components':components})
        else:
            try:
                values={name:minor(components[name]) for name in v.policy.equation}
                expected=sum(values[name]*sign for name,sign in v.policy.equation.items())
                v.compare('settlement.equation',expected,components.get('net'),'NET_SETTLEMENT_MISMATCH','Observed net compared with the pinned explicit component equation, not a universal provider formula.',**dims,evidence={'components':values,'coefficients':v.policy.equation,'policy_source':v.policy.source,'rounding_method':'EXACT_MINOR_UNITS'},tolerance=v.policy.tolerance_minor)
            except MoneyError as exc: v.emit('settlement.equation','FAILED',exc.code,str(exc),settlement_id=sid,evidence={'components':components})
        allocated=defaultdict(int); adjustments=defaultdict(int)
        for allocation in settlement.get('allocations',[]):
            event=v.events.get(allocation['event_id']); component=allocation['component']
            ok=event is not None and event['provider_id']==settlement['provider_id'] and event['currency']==settlement['currency']==allocation['currency'] and event['exponent']==settlement['exponent']==allocation['exponent'] and event['event_type']==COMPONENT_EVENTS.get(component) and event.get('validation_status')=='valid'
            v.emit('settlement.components','VERIFIED' if ok else 'FAILED','CHECK_PASSED' if ok else 'CURRENCY_INTEGRITY_FAILURE' if event and event['currency']!=settlement['currency'] else 'GROSS_AMOUNT_MISMATCH','Allocated component must have compatible canonical type/provider/dimensions and valid source.',settlement_id=sid,event_ids=[allocation['event_id']],evidence={'allocation':allocation})
            if not ok: continue
            quantity=allocation['amount_minor']
            allocated[component]+= -quantity if event['amount_minor']<0 else quantity
            adjustments[event['id']]+=quantity
            if component=='gross':
                inside=datetime.fromisoformat(settlement['period_start'])<=datetime.fromisoformat(event['occurred_at'])<=datetime.fromisoformat(settlement['period_end'])
                v.emit('settlement.period','VERIFIED' if inside else 'FAILED','CHECK_PASSED' if inside else 'GROSS_AMOUNT_MISMATCH','Gross event UTC time must belong to the declared settlement period.',settlement_id=sid,event_ids=[event['id']],evidence={'occurred_at':event['occurred_at'],'period_start':settlement['period_start'],'period_end':settlement['period_end']})
        for component,observed in components.items():
            if component=='net' or observed is None: continue
            if observed and (component not in allocated or 0<=abs(allocated[component])<abs(observed)):
                v.emit('settlement.components','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Positive statement component is not fully covered by known source allocations; missing source amounts were not substituted with zero.',
                    **dims,expected_minor=str(observed),observed_minor=str(allocated[component]) if component in allocated else None,
                    evidence={'component':component,'known_allocated_minor':allocated.get(component),'statement_component_minor':observed})
                continue
            v.compare('settlement.components',observed,allocated[component],'GROSS_AMOUNT_MISMATCH' if component=='gross' else 'FEE_MISMATCH' if component=='fee' else 'FEE_TAX_MISMATCH' if component=='tax' else 'REFUND_MISMATCH' if 'refund' in component else 'RESERVE_MISMATCH' if 'reserve' in component else 'NET_SETTLEMENT_MISMATCH',
                'Statement component compared with its explicit canonical allocations; an explicit zero needs no positive allocation.',**dims,evidence={'component':component,'observed_component_minor':observed,'allocated_component_minor':allocated[component]})
        for identifier,total in adjustments.items():
            capacity=abs(v.events[identifier]['amount_minor']); ok=total<=capacity
            v.emit('allocation.conservation','VERIFIED' if ok else 'FAILED','CHECK_PASSED' if ok else 'ALLOCATION_OVERFLOW','Settlement source-event allocations cannot exceed eligible magnitude.',settlement_id=sid,event_ids=[identifier],evidence={'eligible_minor':capacity,'allocated_minor':total,'remaining_minor':capacity-total})

    all_allocated=defaultdict(int)
    for settlement in rows:
        for allocation in settlement.get('allocations',[]):
            all_allocated[allocation['event_id']]+=allocation['amount_minor']
    for identifier,total in all_allocated.items():
        event=v.events.get(identifier)
        if event is None or event.get('amount_minor') is None: continue
        capacity=abs(event['amount_minor'])
        status='FAILED' if total>capacity else 'NOT_VERIFIABLE' if total<capacity else 'VERIFIED'
        v.emit('allocation.conservation',status,'ALLOCATION_OVERFLOW' if status=='FAILED' else 'INCOMPLETE_FINANCIAL_EVIDENCE' if status=='NOT_VERIFIABLE' else 'CHECK_PASSED',
            'Global settlement source allocations retain any unsettled event balance; partial settlement is not a complete financial verification.',event_ids=[identifier],
            expected_minor=str(capacity),observed_minor=str(total),difference_minor=str(total-capacity),currency=event['currency'],exponent=event['exponent'],evidence={'remaining_unsettled_minor':capacity-total})


def verify_payouts(v):
    payouts=v.snapshot.get('payouts',[]); settlements={s['id']:s for s in v.snapshot.get('settlements',[])}
    if not payouts: v.emit('payout.coverage','NOT_VERIFIABLE','MISSING_PAYOUT','No payout source record was supplied; settlement net does not imply bank payment.')
    stable=defaultdict(list); distributed=defaultdict(int)
    for payout in payouts:
        pid=payout['id']; dims={'payout_id':pid,'currency':payout['currency'],'exponent':payout['exponent']}
        stable[(payout['provider_id'],payout.get('reference'))].append(pid)
        source_ok=bool(payout.get('raw_event_id') and payout.get('reference') and payout.get('destination_reference') and payout.get('initiated_at')) and payout.get('status')=='completed' and payout.get('completed_at') is not None
        if payout.get('completed_at') and payout.get('initiated_at') and datetime.fromisoformat(payout['completed_at'])<datetime.fromisoformat(payout['initiated_at']): source_ok=False
        v.emit('payout.source','VERIFIED' if source_ok else 'NOT_VERIFIABLE','CHECK_PASSED' if source_ok else 'INCOMPLETE_FINANCIAL_EVIDENCE','Source payout completion is checked; this is not evidence of bank receipt.',payout_id=pid,evidence={'raw_event_id':payout.get('raw_event_id'),'source_status':payout.get('status'),'initiated_at':payout.get('initiated_at'),'completed_at':payout.get('completed_at'),'bank_receipt_asserted':False})
        amount=0
        for allocation in payout.get('allocations',[]):
            settlement=settlements.get(allocation['settlement_id']); quantity=allocation['amount_minor']
            ok=settlement and settlement['provider_id']==payout['provider_id'] and settlement['currency']==payout['currency']==allocation['currency'] and settlement['exponent']==payout['exponent']==allocation['exponent'] and type(quantity) is int and quantity>0
            v.emit('payout.coverage','VERIFIED' if ok else 'FAILED','CHECK_PASSED' if ok else 'CURRENCY_INTEGRITY_FAILURE','Payout allocations must name compatible source settlements, without assuming gross or bank amounts.',payout_id=pid,settlement_id=allocation['settlement_id'],evidence={'allocation':allocation})
            if ok: amount+=quantity; distributed[settlement['id']]+=quantity
        adjustment=payout.get('adjustment_minor')
        if adjustment is None or adjustment and not payout.get('adjustment_reason'):
            v.emit('payout.amount','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Payout-level adjustment is unknown or undocumented; it was not assumed zero.',payout_id=pid,evidence={'allocated_settlement_minor':amount,'adjustment_minor':adjustment})
        else: v.compare('payout.amount',amount+minor(adjustment),payout.get('amount_minor'),'PAYOUT_MISMATCH','Observed payout compared with allocated settlement amounts plus explicit payout-level adjustment.',**dims,evidence={'allocated_settlement_minor':amount,'adjustment_minor':adjustment,'adjustment_reason':payout.get('adjustment_reason'),'rounding_method':'EXACT_MINOR_UNITS'},tolerance=v.policy.tolerance_minor)
        original=payout.get('reversal_of_id')
        if payout.get('status')=='reversed' or original:
            parent=next((p for p in payouts if p['id']==original),None)
            ok=parent and parent['currency']==payout['currency'] and parent['exponent']==payout['exponent'] and parent['provider_id']==payout['provider_id'] and payout['amount_minor']<=parent['amount_minor']
            v.emit('payout.reversal','VERIFIED' if ok else 'NOT_VERIFIABLE','CHECK_PASSED' if ok else 'INCOMPLETE_FINANCIAL_EVIDENCE','Payout reversal requires an explicit original payout and compatible source evidence.',payout_id=pid,evidence={'original_payout_id':original})
    for ids in stable.values():
        if len(ids)>1: v.emit('payout.source','FAILED','DUPLICATE_PAYOUT','Duplicate provider payout reference occurs in financial evidence.',evidence={'payout_ids':ids})
    for sid,settlement in settlements.items():
        net=settlement.get('components',{}).get('net'); total=distributed[sid]
        if net is None: v.emit('payout.coverage','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Settlement net is unavailable for payout coverage.',settlement_id=sid)
        elif total>net: v.emit('payout.coverage','FAILED','PAYOUT_MISMATCH','Payout allocations exceed the eligible settlement net.',settlement_id=sid,expected_minor=str(net),observed_minor=str(total),difference_minor=str(total-net),currency=settlement['currency'],exponent=settlement['exponent'])
        elif total<net: v.emit('payout.coverage','NOT_VERIFIABLE','MISSING_PAYOUT','Settlement is only partially paid or has no payout; outstanding balance remains explicit.',settlement_id=sid,expected_minor=str(net),observed_minor=str(total),difference_minor=str(total-net),currency=settlement['currency'],exponent=settlement['exponent'],evidence={'outstanding_minor':net-total})
        else: v.emit('payout.coverage','VERIFIED','CHECK_PASSED','Settlement-to-payout allocations cover the stated net exactly.',settlement_id=sid,evidence={'net_minor':net,'allocated_minor':total,'outstanding_minor':0})


def verify_ledger(v):
    journals=v.snapshot.get('journals',[]); by_id={j['id']:j for j in journals}; fingerprints=defaultdict(list)
    if not journals: v.emit('ledger.balance','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','No internal double-entry journal evidence was supplied; provider records are not assumed to be a ledger.'); return
    for journal in journals:
        jid=journal['id']; lines=journal.get('lines',[]); complete=journal.get('posting_status')=='completed' and len(lines)>=2
        if not complete: v.emit('ledger.balance','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Journal posting is not complete or line coverage is insufficient.',journal_id=jid)
        else:
            debit=sum(minor(line['debit_minor'],True) for line in lines); credit=sum(minor(line['credit_minor'],True) for line in lines)
            v.compare('ledger.balance',debit,credit,'LEDGER_UNBALANCED','Completed journal debits and credits balance within the declared currency.',journal_id=jid,currency=journal['currency'],exponent=journal['exponent'],evidence={'debits_minor':debit,'credits_minor':credit,'line_ids':[line['id'] for line in lines]})
        for line in lines:
            compatible=line['currency']==journal['currency'] and line['exponent']==journal['exponent'] and line.get('tenant_id',v.snapshot['tenant_id'])==v.snapshot['tenant_id']
            proper=(line['debit_minor']>0 and line['credit_minor']==0) or (line['credit_minor']>0 and line['debit_minor']==0)
            account=line.get('account_reference')
            valid=bool(account and account.strip()) and compatible and proper
            registry=bool(v.policy.valid_account_references and v.policy.account_registry_source)
            v.emit('ledger.accounts','FAILED' if not valid or registry and account not in v.policy.valid_account_references else 'VERIFIED' if registry else 'NOT_VERIFIABLE',
                'CURRENCY_INTEGRITY_FAILURE' if not compatible else 'INVALID_LEDGER_ACCOUNT' if not valid or registry and account not in v.policy.valid_account_references else 'CHECK_PASSED' if registry else 'INCOMPLETE_FINANCIAL_EVIDENCE',
                'Line/account/dimension validation against the pinned account registry.',journal_id=jid,evidence={'line_id':line['id'],'account_reference':account,'registry_source':v.policy.account_registry_source})
            trace=bool(line.get('raw_event_id') or line.get('financial_event_id')) and bool(line.get('transaction_reference'))
            v.emit('ledger.source','VERIFIED' if trace else 'NOT_VERIFIABLE','CHECK_PASSED' if trace else 'INCOMPLETE_FINANCIAL_EVIDENCE','Every internal line requires traceable original source evidence.',journal_id=jid,event_ids=[line['financial_event_id']] if line.get('financial_event_id') else [],evidence={'line_id':line['id'],'raw_event_id':line.get('raw_event_id'),'transaction_reference':line.get('transaction_reference')})
        signature=tuple(sorted((line.get('financial_event_id') or line.get('raw_event_id') or '',line.get('account_reference'),line['debit_minor'],line['credit_minor'],line['currency'],line['exponent']) for line in lines))
        if all(line.get('raw_event_id') or line.get('financial_event_id') for line in lines): fingerprints[signature].append(jid)
        if journal.get('reversal_of_id'):
            original=by_id.get(journal['reversal_of_id'])
            if original:
                def movement(rows,reverse=False): return sorted((l['account_reference'],l['credit_minor'] if reverse else l['debit_minor'],l['debit_minor'] if reverse else l['credit_minor']) for l in rows)
                ok=original['currency']==journal['currency'] and original['exponent']==journal['exponent'] and movement(original['lines'],True)==movement(lines)
                v.emit('ledger.reversal','VERIFIED' if ok else 'FAILED','CHECK_PASSED' if ok else 'INVALID_REVERSAL','Reversal account movements must exactly mirror the original journal without fabricated balancing lines.',journal_id=jid,evidence={'original_journal_id':original['id']})
            else: v.emit('ledger.reversal','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Original reversal journal is absent from evidence.',journal_id=jid)
    for ids in fingerprints.values():
        if len(ids)>1: v.emit('ledger.duplicate_posting','FAILED','DUPLICATE_LEDGER_POSTING','The same source-backed account movements occur in multiple journals.',evidence={'journal_ids':ids})


def overall(checks):
    required=[c for c in checks if c.required and c.status!='SKIPPED']
    if any(c.status=='FAILED' for c in required): return 'FAILED'
    passed=any(c.status in ['VERIFIED','VERIFIED_WITH_WARNINGS'] for c in required)
    if any(c.status in ['NOT_VERIFIABLE','PENDING'] for c in required): return 'PARTIALLY_VERIFIED' if passed else 'NOT_VERIFIABLE'
    if not passed: return 'NOT_VERIFIABLE'
    return 'VERIFIED_WITH_WARNINGS' if any(c.status=='VERIFIED_WITH_WARNINGS' for c in checks) else 'VERIFIED'


def evaluate(snapshot,policy=None,scope='reconciliation'):
    policy=VerificationPolicy.model_validate(policy or snapshot.get('policy',{})); v=Evaluation(snapshot,policy)
    count=len(v.events)+len(snapshot.get('settlements',[]))+len(snapshot.get('payouts',[]))+len(snapshot.get('journals',[]))
    if count>policy.max_records or snapshot.get('truncated'):
        v.emit('evidence.coverage','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE','Verification record budget exceeded; no partial/truncated pass is permitted.',evidence={'records':count,'limit':policy.max_records})
        return {'status':overall(v.checks),'checks':[asdict(c) for c in v.checks],'records_examined':count}
    for problem in snapshot.get('coverage_problems',[]): v.emit('evidence.coverage','NOT_VERIFIABLE','INCOMPLETE_FINANCIAL_EVIDENCE',problem)
    ready=snapshot.get('reconciliation',{}).get('status')=='completed'
    states=snapshot.get('reconciliation',{}).get('classifications',[])
    covered=ready and (scope!='reconciliation' or bool(states) and all(s=='matched' for s in states))
    v.emit('reconciliation.coverage','VERIFIED' if covered else 'NOT_VERIFIABLE','CHECK_PASSED' if covered else 'INCOMPLETE_FINANCIAL_EVIDENCE',
        'Matching coverage prerequisite; relationship matches alone never establish financial verification.',evidence={'execution_status':snapshot.get('reconciliation',{}).get('status'),'classifications':states})
    calls=[verify_currency,verify_allocations]
    if scope!='ledger': calls += [verify_lifecycle,verify_reserves,verify_fees,verify_settlements]
    if scope in ['reconciliation','payout']: calls.append(verify_payouts)
    if scope in ['reconciliation','ledger']: calls.append(verify_ledger)
    for call in calls:
        try: call(v)
        except (MoneyError,TypeError,ValueError,KeyError) as exc:
            v.emit('evidence.coverage','FAILED',getattr(exc,'code','INCOMPLETE_FINANCIAL_EVIDENCE'),'Malformed or incompatible financial evidence prevents this domain from passing.',evidence={'domain':call.__name__,'error_type':type(exc).__name__})
    checks=[asdict(c) for c in v.checks]
    return {'status':overall(v.checks),'checks':checks,'records_examined':count,'statistics':dict(Counter(c.status for c in v.checks))}
