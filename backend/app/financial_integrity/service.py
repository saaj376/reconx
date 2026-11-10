"""Immutable source snapshots and atomic verification; reuse Stage 5 discrepancy/audit scope."""
from collections import defaultdict
from datetime import datetime,timezone
from decimal import Decimal
from uuid import UUID,uuid4
from sqlalchemy import select,func,or_,tuple_
from app import models as m
from app.core.config import get_settings
from app.ingestion.payloads import fingerprint
from app.ingestion.service import CapacityExceeded
from app.normalization.service import scoped
from app.normalization.currency_normalizer import EXPONENTS,SOURCE
from app.reconciliation.service import lock_tenant,audit
from app.services.persistence import InvalidOperation,RecordNotFound
from app.financial_integrity.contracts import VerifyRequest,FeeDefinition,ENGINE_VERSION,RULE_VERSION,COMPONENTS
from app.financial_integrity.engine import evaluate
from app.financial_integrity.money import currency,MoneyError


def ids(values): return [UUID(str(value)) for value in values]
def text_id(value): return str(value) if value is not None else None

def rows_for(db,ctx,model,identifiers,lock=False):
    identifiers=set(ids(identifiers))
    if not identifiers: return []
    query=select(model).where(model.tenant_id==ctx.tenant_id,model.id.in_(identifiers)).order_by(model.id)
    rows=db.scalars(query.with_for_update() if lock else query).all()
    if len(rows)!=len(identifiers): raise RecordNotFound()
    return rows


def add_fee_policy(db,ctx,definition:FeeDefinition):
    lock_tenant(db,ctx.tenant_id)
    scoped(db,ctx,m.Provider,definition.provider_id)
    try: currency(definition.currency,definition.exponent)
    except MoneyError as exc: raise InvalidOperation(str(exc)) from exc
    data=definition.model_dump(mode='json'); digest=fingerprint(data)
    old=db.scalar(select(m.FeePolicy).where(m.FeePolicy.tenant_id==ctx.tenant_id,m.FeePolicy.provider_id==definition.provider_id,
        m.FeePolicy.rule_id==definition.rule_id,m.FeePolicy.version==definition.version))
    if old:
        if old.definition_hash!=digest: raise InvalidOperation('Fee policy changed without a new version')
        return old
    row=m.FeePolicy(id=uuid4(),tenant_id=ctx.tenant_id,provider_id=definition.provider_id,rule_id=definition.rule_id,version=definition.version,
        kind=definition.kind,currency=definition.currency,effective_from=definition.effective_from,effective_to=definition.effective_to,definition=data,definition_hash=digest)
    db.add(row); db.flush()
    audit(db,ctx,'financial_integrity.fee_policy_created','fee_policies',row.id,{'definition_hash':digest,'source_kind':definition.source_kind})
    return row


def latest_normalizations(db,ctx,event_ids):
    # PostgreSQL DISTINCT ON bounds provenance retrieval even after many idempotent normalization attempts.
    return {a.canonical_event_id:a for a in db.scalars(select(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==ctx.tenant_id,
        m.NormalizationAttempt.canonical_event_id.in_(event_ids)).distinct(m.NormalizationAttempt.canonical_event_id)
        .order_by(m.NormalizationAttempt.canonical_event_id,m.NormalizationAttempt.attempt_number.desc()))}


def snapshot_sources(db,ctx,request,scope):
    root_run=scoped(db,ctx,m.ReconciliationRun,request.reconciliation_run_id)
    execution=db.scalar(select(m.ReconciliationExecution).where(m.ReconciliationExecution.tenant_id==ctx.tenant_id,m.ReconciliationExecution.reconciliation_run_id==root_run.id))
    root_ids=set(db.scalars(select(m.RunInputEvent.financial_event_id).where(m.RunInputEvent.tenant_id==ctx.tenant_id,m.RunInputEvent.reconciliation_run_id==root_run.id)))
    limit=request.policy.max_records; problems=[]; truncated=False
    settlement_ids=set(request.settlement_ids); payout_ids=set(request.payout_ids); journal_ids=set(request.journal_ids)
    settlement_ids.update(db.scalars(select(m.SettlementEventAllocation.settlement_batch_id).where(m.SettlementEventAllocation.tenant_id==ctx.tenant_id,m.SettlementEventAllocation.financial_event_id.in_(root_ids)).distinct().limit(limit+1)))
    rows_for(db,ctx,m.SettlementBatch,settlement_ids); rows_for(db,ctx,m.Payout,payout_ids); rows_for(db,ctx,m.LedgerJournal,journal_ids)
    # Close declared native relationships; no amount-based association is invented.
    for _ in range(6):
        links=db.scalars(select(m.PayoutAllocation).where(m.PayoutAllocation.tenant_id==ctx.tenant_id,
            m.PayoutAllocation.settlement_batch_id.in_(settlement_ids)|m.PayoutAllocation.payout_id.in_(payout_ids)).limit(limit+1)).all()
        old=(len(settlement_ids),len(payout_ids))
        settlement_ids.update(a.settlement_batch_id for a in links); payout_ids.update(a.payout_id for a in links)
        if len(settlement_ids)+len(payout_ids)>limit: truncated=True; break
        if old==(len(settlement_ids),len(payout_ids)): break
    else: truncated=True
    # Native allocation writers lock payout then settlement. Preserve that order and never lock immutable event rows.
    payouts=rows_for(db,ctx,m.Payout,payout_ids,lock=True); settlements=rows_for(db,ctx,m.SettlementBatch,settlement_ids,lock=True)
    native_allocations=db.scalars(select(m.SettlementEventAllocation).where(m.SettlementEventAllocation.tenant_id==ctx.tenant_id,m.SettlementEventAllocation.settlement_batch_id.in_(settlement_ids))).all()
    event_ids=set(root_ids)|{a.financial_event_id for a in native_allocations}
    # Include every endpoint needed for global-capacity verification of selected reconciliation inputs.
    global_allocations=db.scalars(select(m.MatchAllocation).where(m.MatchAllocation.tenant_id==ctx.tenant_id,
        m.MatchAllocation.source_event_id.in_(event_ids)|m.MatchAllocation.target_event_id.in_(event_ids))).all()
    event_ids.update(a.source_event_id for a in global_allocations); event_ids.update(a.target_event_id for a in global_allocations)
    declared_event_ids=set(event_ids)
    events={}; normalizations={}; as_of=datetime.now(timezone.utc)
    # Parent and sibling closure establishes cumulative financial state as of a pinned source snapshot.
    for _ in range(8):
        if len(event_ids)>limit: truncated=True; break
        pending=event_ids-set(events)
        fetched=rows_for(db,ctx,m.FinancialEvent,pending)
        events.update({e.id:e for e in fetched}); normalizations.update(latest_normalizations(db,ctx,pending))
        parents={e.parent_event_id for e in events.values() if e.parent_event_id}
        parent_refs={(e.provider_id,normalizations[e.id].output.get('identifiers',{}).get('parent_transaction_reference')) for e in events.values() if e.id in normalizations}
        parent_refs={pair for pair in parent_refs if pair[1]}
        if parent_refs:
            parents.update(db.scalars(select(m.FinancialEvent.id).where(m.FinancialEvent.tenant_id==ctx.tenant_id,
                tuple_(m.FinancialEvent.provider_id,m.FinancialEvent.source_reference).in_(parent_refs),m.FinancialEvent.ingested_at<=as_of).limit(limit+1)))
        refs={(e.provider_id,e.source_reference) for e in events.values()}
        for identifier,a in normalizations.items():
            refs.update((events[identifier].provider_id,value) for key,value in a.output.get('identifiers',{}).items() if key in ['provider_transaction_id','provider_event_id'])
        if refs:
            child_ids=db.scalars(select(m.NormalizationAttempt.canonical_event_id).where(m.NormalizationAttempt.tenant_id==ctx.tenant_id,
                m.NormalizationAttempt.canonical_event_id.is_not(None),
                tuple_(m.NormalizationAttempt.provider_id,m.NormalizationAttempt.output['identifiers']['parent_transaction_reference'].astext).in_(refs)).distinct().limit(limit+1)).all()
            parents.update(db.scalars(select(m.FinancialEvent.id).where(m.FinancialEvent.tenant_id==ctx.tenant_id,m.FinancialEvent.id.in_(child_ids),m.FinancialEvent.ingested_at<=as_of)))
        if parents<=event_ids: break
        event_ids.update(parents)
    else: truncated=True
    # Multiple normalized revisions cannot be summed as independent economic activity.
    raw_versions=defaultdict(list)
    for e in events.values(): raw_versions[e.raw_event_id].append(e.id)
    for raw,versions in raw_versions.items():
        if len(versions)>1:
            chosen=[identifier for identifier in versions if identifier in declared_event_ids]
            keep=set(chosen) if len(chosen)==1 else set()
            for identifier in versions:
                if identifier not in keep: events.pop(identifier,None)
            problems.append('Multiple canonical revisions exist for raw event '+str(raw)+'; non-selected contextual revisions were not summed.')
    raw_ids={e.raw_event_id for e in events.values()}
    journal_ids.update(db.scalars(select(m.LedgerEntry.journal_id).where(m.LedgerEntry.tenant_id==ctx.tenant_id,
        m.LedgerEntry.financial_event_id.in_(events)|m.LedgerEntry.raw_event_id.in_(raw_ids)).distinct().limit(limit+1)))
    journals=rows_for(db,ctx,m.LedgerJournal,journal_ids)
    journal_ids.update(j.reversal_of_id for j in journals if j.reversal_of_id)
    journals=rows_for(db,ctx,m.LedgerJournal,journal_ids)
    journal_lines=db.scalars(select(m.LedgerEntry).where(m.LedgerEntry.tenant_id==ctx.tenant_id,m.LedgerEntry.journal_id.in_(journal_ids)).order_by(m.LedgerEntry.id)).all()
    if len(events)+len(settlements)+len(payouts)+len(journals)>limit: truncated=True
    fee_rows=rows_for(db,ctx,m.FeePolicy,request.fee_policy_ids) if request.fee_policy_ids else db.scalars(select(m.FeePolicy).where(m.FeePolicy.tenant_id==ctx.tenant_id,m.FeePolicy.provider_id.in_({e.provider_id for e in events.values()})).order_by(m.FeePolicy.id).limit(limit+1)).all()
    if len(fee_rows)>limit: truncated=True
    members=db.scalars(select(m.MatchGroupEvent).where(m.MatchGroupEvent.tenant_id==ctx.tenant_id,m.MatchGroupEvent.reconciliation_run_id==root_run.id)).all()
    groups=db.scalars(select(m.MatchGroup).where(m.MatchGroup.tenant_id==ctx.tenant_id,m.MatchGroup.reconciliation_run_id==root_run.id)).all()
    result_rows=db.scalars(select(m.ReconciliationResult).where(m.ReconciliationResult.tenant_id==ctx.tenant_id,m.ReconciliationResult.reconciliation_run_id==root_run.id)).all()
    allocated=defaultdict(int)
    for a in global_allocations:
        if a.reconciliation_run_id==root_run.id:
            allocated[a.source_event_id]+=a.allocated_amount_minor; allocated[a.target_event_id]+=a.allocated_amount_minor
    classifications=['matched' if allocated[r.financial_event_id]==r.eligible_minor and allocated[r.financial_event_id]>0 else 'partially_matched' if allocated[r.financial_event_id]>0 else r.classification for r in result_rows]
    def event_dict(e):
        attempt=normalizations.get(e.id)
        return {'id':str(e.id),'tenant_id':str(e.tenant_id),'provider_id':str(e.provider_id),'raw_event_id':str(e.raw_event_id),
            'event_type':e.event_type,'amount_minor':e.amount_minor,'amount_decimal':str(e.amount_decimal),'original_amount':e.original_amount,
            'currency':e.currency,'exponent':e.currency_exponent,'occurred_at':e.occurred_at.isoformat(),'ingested_at':e.ingested_at.isoformat(),
            'source_reference':e.source_reference,'parent_event_id':text_id(e.parent_event_id),'validation_status':e.validation_status,'lifecycle_status':e.lifecycle_status,
            'references':attempt.output.get('identifiers',{}) if attempt else {},'normalization_attempt_id':text_id(attempt.id) if attempt else None}
    return {'tenant_id':str(ctx.tenant_id),'reconciliation_run_id':str(root_run.id),'scope':scope,'as_of':as_of.isoformat(),
        'snapshot_revision':text_id(request.snapshot_revision),'policy':request.policy.model_dump(mode='json'),
        'currency_metadata':{'version':'reconx-iso-subset-v1','exponents':dict(EXPONENTS),'source':SOURCE},'coverage_problems':problems,'truncated':truncated,
        'reconciliation':{'status':execution.status if execution else root_run.status,'classifications':classifications,'group_ids':[str(g.id) for g in groups]},
        'events':[event_dict(e) for e in sorted(events.values(),key=lambda e:str(e.id))],
        'settlements':[{'id':str(s.id),'provider_id':str(s.provider_id),'raw_event_id':text_id(s.raw_event_id),'reference':s.external_batch_reference,
            'currency':s.currency,'exponent':s.currency_exponent,'status':s.status,'period_start':s.settlement_period_start.isoformat(),'period_end':s.settlement_period_end.isoformat(),
            'components':{key:getattr(s,key+'_amount_minor') for key in [*COMPONENTS,'net']},
            'allocations':[{'event_id':str(a.financial_event_id),'component':a.component,'amount_minor':a.allocated_amount_minor,'currency':a.currency,'exponent':a.currency_exponent} for a in native_allocations if a.settlement_batch_id==s.id]} for s in settlements],
        'payouts':[{'id':str(p.id),'provider_id':str(p.provider_id),'raw_event_id':text_id(p.raw_event_id),'reference':p.external_payout_reference,
            'destination_reference':p.destination_reference,'amount_minor':p.amount_minor,'currency':p.currency,'exponent':p.currency_exponent,'status':p.status,
            'initiated_at':p.initiated_at.isoformat(),'completed_at':p.completed_at.isoformat() if p.completed_at else None,
            'adjustment_minor':p.adjustment_amount_minor,'adjustment_reason':p.adjustment_reason,'reversal_of_id':text_id(p.reversal_of_id),
            'allocations':[{'settlement_id':str(a.settlement_batch_id),'amount_minor':a.allocated_amount_minor,'currency':a.currency,'exponent':a.currency_exponent} for a in links if a.payout_id==p.id]} for p in payouts],
        'journals':[{'id':str(j.id),'reference':j.transaction_reference,'currency':j.currency,'exponent':j.currency_exponent,'posting_status':j.posting_status,'reversal_of_id':text_id(j.reversal_of_id),
            'lines':[{'id':str(l.id),'tenant_id':str(l.tenant_id),'financial_event_id':text_id(l.financial_event_id),'raw_event_id':text_id(l.raw_event_id),'account_reference':l.account_reference,
                'transaction_reference':l.transaction_reference,'debit_minor':l.debit_minor,'credit_minor':l.credit_minor,'currency':l.currency,'exponent':l.currency_exponent,'occurred_at':l.occurred_at.isoformat()} for l in journal_lines if l.journal_id==j.id]} for j in journals],
        'fee_policies':[row.definition for row in fee_rows],
        'match_allocations':[{'id':str(a.id),'match_group_id':str(a.match_group_id),'candidate_id':str(a.candidate_id),'source_event_id':str(a.source_event_id),'target_event_id':str(a.target_event_id),
            'amount_minor':a.allocated_amount_minor,'currency':a.currency,'exponent':a.currency_exponent} for a in global_allocations],
        'group_members':[{'match_group_id':str(row.match_group_id),'event_id':str(row.financial_event_id),'side':row.side,'amount_minor':row.allocated_amount_minor,'currency':row.currency,'exponent':row.currency_exponent} for row in members]}


def create_verification(db,ctx,request:VerifyRequest,scope='reconciliation'):
    lock_tenant(db,ctx.tenant_id)
    material=request.model_dump(mode='json'); material.pop('request_key'); material['scope']=scope
    digest=fingerprint(material)
    old=db.scalar(select(m.FinancialVerificationRun).where(m.FinancialVerificationRun.tenant_id==ctx.tenant_id,m.FinancialVerificationRun.request_key==request.request_key))
    if old:
        if old.request_hash!=digest: raise InvalidOperation('Verification request key has different parameters')
        return old
    if db.scalar(select(func.count()).select_from(m.FinancialVerificationRun).where(m.FinancialVerificationRun.status=='queued'))>=get_settings().financial_verification_max_pending: raise CapacityExceeded()
    policy_data=request.policy.model_dump(mode='json'); policy_hash=fingerprint(policy_data)
    policy=db.scalar(select(m.FinancialVerificationPolicy).where(m.FinancialVerificationPolicy.tenant_id==ctx.tenant_id,m.FinancialVerificationPolicy.name==request.policy.name,m.FinancialVerificationPolicy.version==request.policy.version))
    if policy and policy.definition_hash!=policy_hash: raise InvalidOperation('Financial verification policy changed without a new version')
    if policy is None:
        policy=m.FinancialVerificationPolicy(id=uuid4(),tenant_id=ctx.tenant_id,name=request.policy.name,version=request.policy.version,definition=policy_data,definition_hash=policy_hash)
        db.add(policy); db.flush()
    snapshot=snapshot_sources(db,ctx,request,scope)
    job=m.FinancialVerificationRun(id=uuid4(),tenant_id=ctx.tenant_id,reconciliation_run_id=request.reconciliation_run_id,policy_id=policy.id,
        request_key=request.request_key,request_hash=digest,snapshot_hash=fingerprint(snapshot),snapshot=snapshot,scope=scope,engine_version=ENGINE_VERSION,rules_version=RULE_VERSION,actor_id=ctx.actor_id)
    db.add(job); db.flush(); audit(db,ctx,'financial_integrity.queued','financial_verification_runs',job.id,{'snapshot_hash':job.snapshot_hash,'scope':scope})
    return job


def execute(db,job,hook=None):
    from app.services.persistence import TenantContext
    if job.status!='queued': return
    ctx=TenantContext(job.tenant_id,'financial-integrity-worker')
    policy=scoped(db,ctx,m.FinancialVerificationPolicy,job.policy_id)
    if job.engine_version!=ENGINE_VERSION or job.rules_version!=RULE_VERSION or fingerprint(job.snapshot)!=job.snapshot_hash or fingerprint(policy.definition)!=fingerprint(job.snapshot['policy']):
        raise InvalidOperation('Pinned verification engine, policy or source snapshot is inconsistent')
    if job.snapshot['currency_metadata']['exponents']!=EXPONENTS: raise InvalidOperation('Pinned currency metadata version is unavailable')
    job.started_at=job.started_at or datetime.now(timezone.utc)
    output=evaluate(job.snapshot,policy.definition,job.scope)
    discrepancies=0
    for ordinal,check in enumerate(output['checks'],1):
        row=m.FinancialVerificationResult(id=uuid4(),tenant_id=job.tenant_id,verification_run_id=job.id,reconciliation_run_id=job.reconciliation_run_id,
            ordinal=ordinal,rule_id=check['rule_id'],rule_version=check['rule_version'],category=check['category'],status=check['status'],code=check['code'],
            severity=check['severity'],explanation=check['explanation'],expected_amount=Decimal(check['expected_minor']) if check['expected_minor'] is not None else None,
            observed_amount=Decimal(check['observed_minor']) if check['observed_minor'] is not None else None,difference=Decimal(check['difference_minor']) if check['difference_minor'] is not None else None,
            currency=check['currency'],currency_exponent=check['exponent'],financial_event_ids=check['event_ids'],settlement_id=UUID(check['settlement_id']) if check['settlement_id'] else None,
            payout_id=UUID(check['payout_id']) if check['payout_id'] else None,journal_id=UUID(check['journal_id']) if check['journal_id'] else None,
            evidence={'required':check['required'],'amount_unit':'minor',**check['evidence']})
        db.add(row); db.flush()
        if check['status'] in ['FAILED','NOT_VERIFIABLE']:
            key=fingerprint({'domain':'financial_integrity','policy_hash':policy.definition_hash,'rule':row.rule_id,'version':row.rule_version,'code':row.code,
                'events':sorted(row.financial_event_ids),'settlement':check['settlement_id'],'payout':check['payout_id'],'journal':check['journal_id'],
                'expected':check['expected_minor'],'observed':check['observed_minor'],'evidence':check['evidence']})
            issue=db.scalar(select(m.Discrepancy).where(m.Discrepancy.tenant_id==job.tenant_id,m.Discrepancy.deduplication_key==key))
            if issue is None:
                issue=m.Discrepancy(id=uuid4(),tenant_id=job.tenant_id,reconciliation_run_id=job.reconciliation_run_id,category='fee_variance' if 'FEE' in row.code else 'currency_fx_variance' if 'CURRENCY' in row.code else 'lifecycle_conflict' if any(s in row.code for s in ['REFUND','REVERSAL','RESERVE']) else 'unmatched_record',
                    severity='high' if row.status=='FAILED' else 'medium',description=row.explanation,discrepancy_type=row.code,deduplication_key=key,rule_id=row.rule_id,rule_version=row.rule_version,
                    evidence={'verification_run_id':str(job.id),'result_id':str(row.id),'financial_event_ids':row.financial_event_ids,'settlement_id':check['settlement_id'],'payout_id':check['payout_id'],'journal_id':check['journal_id'],
                        'expected_minor':check['expected_minor'],'observed_minor':check['observed_minor'],'difference_minor':check['difference_minor'],'currency':check['currency'],'calculation':check['evidence']})
                db.add(issue); db.flush()
            db.add(m.FinancialDiscrepancyEvidence(tenant_id=job.tenant_id,verification_run_id=job.id,result_id=row.id,discrepancy_id=issue.id))
            occurrence=db.scalar(select(m.ReconciliationIssueOccurrence.id).where(m.ReconciliationIssueOccurrence.tenant_id==job.tenant_id,m.ReconciliationIssueOccurrence.discrepancy_id==issue.id,m.ReconciliationIssueOccurrence.reconciliation_run_id==job.reconciliation_run_id))
            if occurrence is None: db.add(m.ReconciliationIssueOccurrence(tenant_id=job.tenant_id,discrepancy_id=issue.id,reconciliation_run_id=job.reconciliation_run_id,evidence={'verification_run_id':str(job.id),'result_id':str(row.id)}))
            discrepancies+=1
    job.status='completed'; job.verification_status=output['status']; job.completed_at=datetime.now(timezone.utc); job.last_error=None; job.result_hash=fingerprint(output)
    counts=output.get('statistics',{})
    job.statistics={'records_examined':output['records_examined'],'checks_passed':counts.get('VERIFIED',0)+counts.get('VERIFIED_WITH_WARNINGS',0),
        'checks_failed':counts.get('FAILED',0),'checks_skipped':counts.get('SKIPPED',0),'checks_not_verifiable':counts.get('NOT_VERIFIABLE',0),'discrepancies_generated':discrepancies,'rules_evaluated':len(output['checks'])}
    audit(db,ctx,'financial_integrity.completed','financial_verification_runs',job.id,{'status':job.verification_status,'result_hash':job.result_hash,**job.statistics})
    db.flush()
    if hook: hook(job)
