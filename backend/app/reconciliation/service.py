"""Transactional snapshot creation, immutable results and scoped allocation/review operations."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID,uuid4
from sqlalchemy import select,func,text,or_,union_all
from app import models as m
from app.ingestion.payloads import fingerprint
from app.ingestion.service import CapacityExceeded
from app.core.config import get_settings
from app.normalization.service import scoped
from app.reconciliation.contracts import Record,Policy,RunRequest,ENGINE_VERSION
from app.reconciliation.engine import reconcile
from app.services.persistence import TenantContext,InvalidOperation,RecordNotFound,set_actor


def lock_tenant(db,tenant):
    db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:tenant,73915005))'),{'tenant':str(tenant)})

def consumed(db,tenant,scope,event_ids=None):
    # Scope labels describe purpose; they never reset the global financial-event capacity.
    predicates=[m.MatchAllocation.tenant_id==tenant]
    ids=[UUID(str(value)) for value in event_ids] if event_ids is not None else None
    source=select(m.MatchAllocation.source_event_id.label('id'),m.MatchAllocation.allocated_amount_minor.label('amount')).where(*predicates)
    target=select(m.MatchAllocation.target_event_id.label('id'),m.MatchAllocation.allocated_amount_minor.label('amount')).where(*predicates)
    if ids is not None:
        source=source.where(m.MatchAllocation.source_event_id.in_(ids))
        target=target.where(m.MatchAllocation.target_event_id.in_(ids))
    combined=union_all(source,target).subquery()
    return defaultdict(int,{str(identifier):int(amount) for identifier,amount in db.execute(select(combined.c.id,func.sum(combined.c.amount)).group_by(combined.c.id))})


def audit(db,ctx,action,kind,identifier,state):
    db.add(m.AuditEvent(tenant_id=ctx.tenant_id,actor_id=ctx.actor_id,actor_type='user' if 'worker' not in ctx.actor_id else 'service',
        action=action,target_type=kind,target_id=identifier,after_state=state,event_metadata={}))


def create_run(db,ctx,request:RunRequest):
    lock_tenant(db,ctx.tenant_id); set_actor(db,ctx.actor_id)
    material=request.model_dump(mode='json',exclude={'request_key'})
    for name in ['source_event_ids','target_event_ids','provider_ids','currencies']: material[name]=sorted(material[name])
    request_hash=fingerprint(material)
    old=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.tenant_id==ctx.tenant_id,
        m.ReconciliationExecution.request_key==request.request_key))
    if old:
        if old.request_hash!=request_hash: raise InvalidOperation('Request key was already used with different run parameters')
        return old
    old=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.tenant_id==ctx.tenant_id,m.ReconciliationExecution.request_hash==request_hash))
    if old: return old
    if db.scalar(select(func.count()).select_from(m.ReconciliationExecution).where(m.ReconciliationExecution.status.in_(['recorded','queued'])))>=get_settings().reconciliation_max_pending:
        raise CapacityExceeded()
    policy_json=request.policy.model_dump(mode='json'); policy_hash=fingerprint(policy_json)
    policy=db.scalar(select(m.MatchingPolicyVersion).where(m.MatchingPolicyVersion.tenant_id==ctx.tenant_id,
        m.MatchingPolicyVersion.name==request.policy.name,m.MatchingPolicyVersion.version==request.policy.version))
    if policy and policy.definition_hash!=policy_hash: raise InvalidOperation('Matching policy changed without a new version')
    if policy is None:
        policy=m.MatchingPolicyVersion(id=uuid4(),tenant_id=ctx.tenant_id,name=request.policy.name,version=request.policy.version,
            allocation_scope=request.policy.allocation_scope,definition=policy_json,definition_hash=policy_hash)
        db.add(policy); db.flush()
    ids=sorted(request.source_event_ids+request.target_event_ids)
    events=db.scalars(select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==ctx.tenant_id,m.FinancialEvent.id.in_(ids)).order_by(m.FinancialEvent.id).with_for_update()).all()
    if len(events)!=len(ids): raise RecordNotFound()
    attempts=db.scalars(select(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==ctx.tenant_id,
        m.NormalizationAttempt.canonical_event_id.in_(ids)).order_by(m.NormalizationAttempt.attempt_number)).all()
    normalized={a.canonical_event_id:a for a in attempts}
    used=consumed(db,ctx.tenant_id,request.policy.allocation_scope,ids)
    raw_counts=Counter(e.raw_event_id for e in events)
    records=[]
    for event in events:
        attempt=normalized.get(event.id); output=attempt.output if attempt else {}
        eligible=abs(event.amount_minor) if event.amount_minor is not None else 0
        exclusion=None
        if not attempt: exclusion='not_stage4_normalized'
        elif event.validation_status!='valid': exclusion='invalid_financial_event'
        elif event.amount_minor is None or event.currency_exponent is None: exclusion='unknown_precision'
        elif eligible>2**63-1: exclusion='unsupported_magnitude'
        elif raw_counts[event.raw_event_id]>1: exclusion='multiple_normalized_revisions'
        elif used[str(event.id)]>=eligible: exclusion='fully_allocated'
        if request.start_at and event.occurred_at<request.start_at or request.end_at and event.occurred_at>request.end_at: exclusion='outside_date_range'
        if request.provider_ids and event.provider_id not in request.provider_ids: exclusion='provider_filter'
        if request.currencies and event.currency not in request.currencies: exclusion='currency_filter'
        records.append(Record(id=str(event.id),tenant_id=str(ctx.tenant_id),provider_id=str(event.provider_id),
            side='left' if event.id in request.source_event_ids else 'right',event_type=event.event_type,
            amount_minor=event.amount_minor,currency=event.currency,exponent=event.currency_exponent,
            occurred_at=event.occurred_at.isoformat(),lifecycle_status=event.lifecycle_status,validation_status=event.validation_status,
            references=output.get('identifiers',{}),canonical_payment_id=str(event.canonical_payment_id) if event.canonical_payment_id else None,
            original_timestamp=output.get('original_timestamp'),source_timezone=output.get('source_timezone'),timestamp_semantics=output.get('timestamp_semantics'),
            normalization_attempt_id=str(attempt.id) if attempt else None,available_minor=0 if eligible>2**63-1 else max(0,eligible-used[str(event.id)]),exclusion=exclusion).model_dump(mode='json'))
    snapshot={'records':records,'policy':policy_json,'policy_hash':policy_hash,'engine_version':ENGINE_VERSION,
        'selection':{k:v for k,v in material.items() if k!='policy'}}
    run=m.ReconciliationRun(id=uuid4(),tenant_id=ctx.tenant_id,run_reference='matching:'+str(request.request_key),
        input_snapshot=snapshot,engine_version=ENGINE_VERSION,policy_version=request.policy.name+':'+request.policy.version,status='recorded')
    db.add(run); db.flush()
    for event in events: db.add(m.RunInputEvent(tenant_id=ctx.tenant_id,reconciliation_run_id=run.id,financial_event_id=event.id))
    db.flush()
    job=m.ReconciliationExecution(id=uuid4(),tenant_id=ctx.tenant_id,reconciliation_run_id=run.id,policy_id=policy.id,
        request_key=request.request_key,request_hash=request_hash,snapshot_hash=fingerprint(snapshot),allocation_scope=request.policy.allocation_scope,
        actor_id=ctx.actor_id,status='recorded')
    db.add(job); db.flush()
    audit(db,ctx,'reconciliation.created','reconciliation_runs',run.id,{'snapshot_hash':job.snapshot_hash,'policy_hash':policy_hash})
    return job


def enqueue(db,ctx,run_id):
    lock_tenant(db,ctx.tenant_id)
    job=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.tenant_id==ctx.tenant_id,
        m.ReconciliationExecution.reconciliation_run_id==run_id).with_for_update())
    if job is None: raise RecordNotFound()
    if job.status in ['recorded','failed']:
        job.status='queued'; job.last_error=None; job.next_retry_at=None; job.completed_at=None; job.retry_count=0
        audit(db,ctx,'reconciliation.queued','reconciliation_runs',run_id,{'job_id':str(job.id)})
    return job


def create_group(db,ctx,job,candidate,*,manual=False):
    run=scoped(db,ctx,m.ReconciliationRun,job.reconciliation_run_id)
    records={r['id']:r for r in run.input_snapshot['records']}
    policy=Policy.model_validate(run.input_snapshot['policy'])
    if not candidate.eligible or not candidate.allocation_plan: raise InvalidOperation('Hard constraints failed; candidate cannot be accepted')
    used=consumed(db,ctx.tenant_id,job.allocation_scope,records)
    quantities=defaultdict(int)
    for a in candidate.allocation_plan:
        for identifier in [a['source_id'],a['target_id']]: quantities[identifier]+=a['amount_minor']
    for identifier,quantity in quantities.items():
        row=records[identifier]
        if quantity>abs(row['amount_minor'])-used[identifier]: raise InvalidOperation('Candidate no longer has enough unallocated balance')
    group=m.MatchGroup(id=uuid4(),tenant_id=ctx.tenant_id,reconciliation_run_id=run.id,match_status='verified',
        matching_policy_version=run.policy_version,confidence=Decimal(1) if candidate.strategy!='composite' else Decimal('0.6'),
        evidence={'candidate_id':str(candidate.id),'manual':manual,'rule_id':candidate.rule_id,'rule_version':candidate.rule_version,
            'allocation_scope':job.allocation_scope,'matching_evidence':candidate.evidence})
    db.add(group); db.flush()
    for identifier in sorted(quantities):
        row=records[identifier]
        db.add(m.MatchGroupEvent(tenant_id=ctx.tenant_id,match_group_id=group.id,reconciliation_run_id=run.id,
            financial_event_id=UUID(identifier),side=row['side'],allocated_amount_minor=quantities[identifier],currency=row['currency'],currency_exponent=row['exponent']))
    db.flush()
    for allocation in candidate.allocation_plan:
        source=records[allocation['source_id']]
        db.add(m.MatchAllocation(tenant_id=ctx.tenant_id,reconciliation_run_id=run.id,match_group_id=group.id,candidate_id=candidate.id,
            source_event_id=UUID(allocation['source_id']),target_event_id=UUID(allocation['target_id']),
            allocation_scope=job.allocation_scope,allocated_amount_minor=allocation['amount_minor'],currency=source['currency'],currency_exponent=source['exponent'],
            allocation_type='batch_distribution' if candidate.strategy=='batch' else 'partial' if any(quantities[i]<records[i]['available_minor'] for i in quantities) else 'exact',
            evidence={'rule_id':candidate.rule_id,'rule_version':candidate.rule_version,'manual':manual}))
    db.flush()
    audit(db,ctx,'reconciliation.match_accepted','match_groups',group.id,{'candidate_id':str(candidate.id),'manual':manual})
    return group


def issue(db,ctx,job,kind,source_ids,target_ids,evidence,rule_id='matching.result',rule_version='1'):
    key=fingerprint({'scope':job.allocation_scope,'type':kind,'source':sorted(source_ids),'target':sorted(target_ids),'rule':rule_id,'version':rule_version})
    discrepancy=db.scalar(select(m.Discrepancy).where(m.Discrepancy.tenant_id==ctx.tenant_id,m.Discrepancy.deduplication_key==key))
    category={'amount_mismatch':'amount_mismatch','currency_mismatch':'currency_fx_variance','ambiguous_matching_candidates':'duplicate_event',
        'conflicting_transaction_lifecycle':'lifecycle_conflict','missing_provider_transaction':'missing_provider_event','timestamp_mismatch':'delayed_settlement'}.get(kind,'unmatched_record')
    if discrepancy is None:
        discrepancy=m.Discrepancy(id=uuid4(),tenant_id=ctx.tenant_id,reconciliation_run_id=job.reconciliation_run_id,
            category=category,severity='high' if 'mismatch' in kind or 'conflict' in kind else 'medium',description=kind.replace('_',' '),
            discrepancy_type=kind,deduplication_key=key,rule_id=rule_id,rule_version=rule_version,
            evidence={'source_event_ids':source_ids,'target_event_ids':target_ids,'supporting_evidence':evidence})
        db.add(discrepancy); db.flush()
    old=db.scalar(select(m.ReconciliationIssueOccurrence).where(m.ReconciliationIssueOccurrence.tenant_id==ctx.tenant_id,
        m.ReconciliationIssueOccurrence.discrepancy_id==discrepancy.id,m.ReconciliationIssueOccurrence.reconciliation_run_id==job.reconciliation_run_id))
    if not old:
        if discrepancy.status=='resolved':
            discrepancy.status='open'; discrepancy.resolved_at=None
            audit(db,ctx,'reconciliation.issue_reopened','discrepancies',discrepancy.id,{'run_id':str(job.reconciliation_run_id)})
        db.add(m.ReconciliationIssueOccurrence(tenant_id=ctx.tenant_id,discrepancy_id=discrepancy.id,
            reconciliation_run_id=job.reconciliation_run_id,evidence=evidence))


def execute(db,job,hook=None):
    ctx=TenantContext(job.tenant_id,'reconciliation-worker')
    if job.status!='queued': return
    run=scoped(db,ctx,m.ReconciliationRun,job.reconciliation_run_id)
    if run.engine_version!=ENGINE_VERSION or fingerprint(run.input_snapshot)!=job.snapshot_hash:
        raise InvalidOperation('Pinned engine or source snapshot is unavailable or inconsistent')
    policy=scoped(db,ctx,m.MatchingPolicyVersion,job.policy_id)
    if fingerprint(policy.definition)!=run.input_snapshot['policy_hash']: raise InvalidOperation('Pinned policy changed')
    job.started_at=job.started_at or datetime.now(timezone.utc)
    plan=reconcile(run.input_snapshot['records'],policy.definition)
    proposal_hash=fingerprint(plan)
    current=consumed(db,ctx.tenant_id,job.allocation_scope,[r["id"] for r in run.input_snapshot["records"]])
    stale={r['id'] for r in run.input_snapshot['records'] if not r['exclusion'] and abs(r['amount_minor'])-current[r['id']]!=r['available_minor']}
    for proposal in plan['candidates']:
        if stale.intersection(proposal['left']+proposal['right']):
            proposal.update(decision='conflict',eligible=False)
            proposal['evidence']['decision']='conflict'; proposal['evidence']['constraints']['live_capacity']=False
            proposal['evidence']['unmatched_attributes']=sorted(set(proposal['evidence']['unmatched_attributes']+['live_capacity']))
            proposal['evidence']['live_capacity_values']={r['id']:{'snapshot_available_minor':r['available_minor'],
                'current_available_minor':abs(r['amount_minor'])-current[r['id']]} for r in run.input_snapshot['records'] if r['id'] in proposal['left']+proposal['right']}
            proposal['evidence']['explanation']='Allocation balances changed after snapshot; create a fresh snapshot instead of forcing a match.'
            for identifier in proposal['left']+proposal['right']:
                plan['results'][identifier].update(classification='conflict',reason='stale_allocation_snapshot',allocated_minor=0,
                    remaining_minor=next(r['available_minor'] for r in run.input_snapshot['records'] if r['id']==identifier))
        candidate=m.MatchCandidate(id=uuid4(),tenant_id=job.tenant_id,reconciliation_run_id=run.id,
            source_event_ids=proposal['left'],target_event_ids=proposal['right'],strategy=proposal['evidence']['strategy'],
            rule_id=proposal['evidence']['rule_id'],rule_version=proposal['evidence']['rule_version'],decision=proposal['decision'],eligible=proposal['eligible'],
            evidence=proposal['evidence'],allocation_plan=proposal['allocations'],fingerprint=fingerprint(proposal))
        db.add(candidate); db.flush()
        if proposal['decision']=='accepted': create_group(db,ctx,job,candidate)
        elif proposal['decision']=='ambiguous':
            issue(db,ctx,job,'duplicate_candidate' if candidate.evidence.get('duplicate_stable_identity') else 'ambiguous_matching_candidates',proposal['left'],proposal['right'],candidate.evidence,candidate.rule_id,candidate.rule_version)
        elif proposal['decision']=='conflict':
            checks=candidate.evidence['constraints']
            kind=next((kind for name,kind in [('currency','currency_mismatch'),('amount','amount_mismatch'),('timestamp','timestamp_mismatch'),
                ('reference','reference_mismatch'),('event_type','conflicting_transaction_lifecycle'),('lifecycle','conflicting_transaction_lifecycle'),('live_capacity','unallocated_balance')] if checks.get(name) is False),'conflicting_transaction_lifecycle')
            issue(db,ctx,job,kind,proposal['left'],proposal['right'],candidate.evidence,candidate.rule_id,candidate.rule_version)
    records={r['id']:r for r in run.input_snapshot['records']}
    for identifier,state in plan['results'].items():
        row=records[identifier]
        db.add(m.ReconciliationResult(tenant_id=ctx.tenant_id,reconciliation_run_id=run.id,financial_event_id=UUID(identifier),
            side=row['side'],classification=state['classification'],eligible_minor=row['available_minor'],allocated_minor=state['allocated_minor'],
            remaining_minor=state['remaining_minor'],reason=state['reason'],evidence={'snapshot_hash':job.snapshot_hash,'normalization_attempt_id':row['normalization_attempt_id']}))
        kind=None
        if state['classification']=='unmatched': kind='missing_internal_ledger_entry' if row['side']=='left' else 'missing_provider_transaction'
        if state['classification']=='partially_matched': kind='partial_settlement' if row['event_type']=='settlement' else 'partial_payout' if row['event_type']=='payout' else 'unallocated_balance'
        if state['classification']=='pending_review': kind='unallocated_balance'
        if kind: issue(db,ctx,job,kind,[identifier] if row['side']=='left' else [],[identifier] if row['side']=='right' else [],state)
    job.status='completed'; job.completed_at=datetime.now(timezone.utc); job.last_error=None
    job.statistics={'classifications':dict(Counter(s['classification'] for s in plan['results'].values())),
        'records':len(records),'candidates':len(plan['candidates']),'budget_exhausted':plan['budget_exhausted'],'proposal_hash':proposal_hash,'snapshot_hash':job.snapshot_hash}
    job.result_hash=fingerprint(plan)
    audit(db,ctx,'reconciliation.completed','reconciliation_runs',run.id,job.statistics)
    db.flush()
    if hook: hook(job)


def review(db,ctx,candidate_id,action,request_key,comments):
    lock_tenant(db,ctx.tenant_id)
    candidate=scoped(db,ctx,m.MatchCandidate,candidate_id,lock=True)
    old=db.scalar(select(m.ReviewDecision).where(m.ReviewDecision.tenant_id==ctx.tenant_id,m.ReviewDecision.candidate_id==candidate_id,m.ReviewDecision.request_key==request_key))
    if old:
        if old.action!=action: raise InvalidOperation('Review request key has different action')
        return old
    if db.scalar(select(m.MatchAllocation.id).where(m.MatchAllocation.tenant_id==ctx.tenant_id,m.MatchAllocation.candidate_id==candidate_id).limit(1)):
        raise InvalidOperation('An accepted financial allocation cannot be rejected or accepted again')
    group=None
    if action=='accept':
        if not candidate.eligible: raise InvalidOperation('Hard constraint violations cannot be overridden by a review')
        job=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.tenant_id==ctx.tenant_id,
            m.ReconciliationExecution.reconciliation_run_id==candidate.reconciliation_run_id))
        group=create_group(db,ctx,job,candidate,manual=True)
    decision=m.ReviewDecision(id=uuid4(),tenant_id=ctx.tenant_id,candidate_id=candidate.id,request_key=request_key,
        actor_id=ctx.actor_id,action=action,comments=comments,match_group_id=group.id if group else None,
        decision_number=(db.scalar(select(func.max(m.ReviewDecision.decision_number)).where(m.ReviewDecision.tenant_id==ctx.tenant_id,m.ReviewDecision.candidate_id==candidate.id)) or 0)+1)
    db.add(decision); db.flush()
    audit(db,ctx,'reconciliation.review.'+action,'match_candidates',candidate.id,{'review_id':str(decision.id),'comments':comments})
    return decision
