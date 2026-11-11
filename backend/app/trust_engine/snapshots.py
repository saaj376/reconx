"""Bounded tenant-authorized source reads. No source table is written by Stage 7."""
from collections import defaultdict
from datetime import datetime,timezone,timedelta
from hashlib import sha256
from uuid import UUID
from sqlalchemy import select,or_,func
from app import models as m
from app.ingestion.payloads import fingerprint
from app.normalization.service import scoped
from app.services.persistence import InvalidOperation
from app.core.config import get_settings

def uid(value):return UUID(str(value))
def now():return datetime.now(timezone.utc)
def pinned_time(value):
    t=value or now()
    if t>now()+timedelta(seconds=1):raise InvalidOperation('Future as-of time is not allowed')
    return t

def bounded(db,stmt):
    rows=db.scalars(stmt.limit(get_settings().assessment_max_records+1)).all()
    if len(rows)>get_settings().assessment_max_records:raise InvalidOperation('Assessment source budget exceeded; narrow the selected scope')
    return rows

def checks(rows):
    return [{'id':str(r.id),'verification_run_id':str(r.verification_run_id),'rule_id':r.rule_id,'rule_version':r.rule_version,'category':r.category,'status':r.status,'code':r.code,'severity':r.severity,
        'event_ids':r.financial_event_ids,'settlement_id':str(r.settlement_id) if r.settlement_id else None,'payout_id':str(r.payout_id) if r.payout_id else None,'journal_id':str(r.journal_id) if r.journal_id else None,
        'expected_minor':str(r.expected_amount) if r.expected_amount is not None else None,'observed_minor':str(r.observed_amount) if r.observed_amount is not None else None,'evidence':r.evidence} for r in rows]

def events(db,ctx,rows,as_of):
    ids={e.id for e in rows};raw_ids={e.raw_event_id for e in rows}
    attempts=bounded(db,select(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==ctx.tenant_id,m.NormalizationAttempt.canonical_event_id.in_(ids),m.NormalizationAttempt.created_at<=as_of)
        .distinct(m.NormalizationAttempt.canonical_event_id).order_by(m.NormalizationAttempt.canonical_event_id,m.NormalizationAttempt.attempt_number.desc()))
    by_attempt={a.canonical_event_id:a for a in attempts}
    findings=bounded(db,select(m.ValidationFinding).where(m.ValidationFinding.tenant_id==ctx.tenant_id,m.ValidationFinding.attempt_id.in_({a.id for a in attempts})))
    by_finding=defaultdict(list)
    for f in findings:by_finding[f.attempt_id].append({'rule_id':f.rule_id,'rule_version':f.rule_version,'field':f.field,'severity':f.severity,'code':f.code,'message':f.message})
    raws={r.id:r for r in bounded(db,select(m.RawEvent).where(m.RawEvent.tenant_id==ctx.tenant_id,m.RawEvent.id.in_(raw_ids)))}
    providers={p.id:p for p in bounded(db,select(m.Provider).where(m.Provider.tenant_id==ctx.tenant_id,m.Provider.id.in_({r.provider_id for r in rows})))}
    registries=bounded(db,select(m.EventRegistry).where(m.EventRegistry.tenant_id==ctx.tenant_id,m.EventRegistry.raw_event_id.in_(raw_ids)))
    by_registry={r.raw_event_id:r for r in registries}
    deliveries=bounded(db,select(m.IngestionDelivery).where(m.IngestionDelivery.tenant_id==ctx.tenant_id,m.IngestionDelivery.event_id.in_({r.id for r in registries}),m.IngestionDelivery.created_at<=as_of))
    registry_hash={r.id:r.payload_hash for r in registries}
    verified={d.event_id for d in deliveries if d.request_metadata.get('verified') is True and d.outcome in ['accepted','duplicate'] and d.payload_hash==registry_hash.get(d.event_id)}
    native=bounded(db,select(m.SettlementEventAllocation).where(m.SettlementEventAllocation.tenant_id==ctx.tenant_id,m.SettlementEventAllocation.financial_event_id.in_(ids),m.SettlementEventAllocation.created_at<=as_of))
    by_settlement=defaultdict(list)
    for a in native:by_settlement[a.financial_event_id].append(str(a.settlement_batch_id))
    ledger=bounded(db,select(m.LedgerEntry).where(m.LedgerEntry.tenant_id==ctx.tenant_id,m.LedgerEntry.financial_event_id.in_(ids),m.LedgerEntry.created_at<=as_of))
    by_ledger=defaultdict(list)
    for line in ledger:by_ledger[line.financial_event_id].append(str(line.journal_id))
    output=[];duplicates=defaultdict(list)
    for e in rows:
        a=by_attempt.get(e.id);raw=raws.get(e.raw_event_id);p=providers[e.provider_id];registry=by_registry.get(e.raw_event_id)
        synthetic=p.provider_type in ['test','synthetic'] or p.name.startswith('synthetic') or raw and 'SYNTHETIC' in str(raw.payload.get('label','')).upper()
        provenance='synthetic' if synthetic else 'manual' if raw and raw.ingestion_method=='manual' else 'authenticated_webhook' if raw and raw.ingestion_method=='webhook' and registry and registry.id in verified else 'unverified_webhook' if raw and raw.ingestion_method=='webhook' else 'batch' if raw else 'unknown'
        expected=sha256(raw.original_body.encode()).hexdigest() if raw and raw.hash_method=='wire_utf8_sha256' and raw.original_body is not None else fingerprint(raw.payload) if raw else None
        reference=(a.output or {}).get('identifiers',{}) if a else {}
        r={'id':str(e.id),'tenant_id':str(e.tenant_id),'provider_id':str(e.provider_id),'raw_event_id':str(e.raw_event_id),'amount_minor':e.amount_minor,'currency':e.currency,'exponent':e.currency_exponent,
            'event_type':e.event_type,'lifecycle_status':e.lifecycle_status,'validation_status':e.validation_status,'occurred_at':e.occurred_at.isoformat(),'ingested_at':e.ingested_at.isoformat(),'available_at':e.ingested_at.isoformat(),
            'source_reference':e.source_reference,'parent_event_id':str(e.parent_event_id) if e.parent_event_id else None,'references':reference,'normalization_attempt_id':str(a.id) if a else None,'validation_findings':by_finding[a.id] if a else [],
            'source_type':raw.ingestion_method if raw else None,'raw_evidence':{'id':str(raw.id) if raw else None,'hash_matches':bool(raw and expected==raw.payload_hash),'payload_preserved':raw is not None,'wire_preserved':bool(raw and raw.original_body is not None),'provenance':provenance,'provider_identity_claim':'synthetic' if synthetic else 'transport_authentication_only' if provenance=='authenticated_webhook' else 'not_established'},
            'settlement_reference':by_settlement.get(e.id) or None,'ledger_reference':by_ledger.get(e.id) or None,'payout_reference':None,'account_reference':None,
            'last_successful_sync':None,'last_provider_update_at':None}
        duplicates[(e.provider_id,e.event_type,e.source_reference)].append(r['id']);output.append(r)
    # A source identity is scoped to provider and event type, not an amount-only identity.
    for r in output:
        repeated=duplicates[(uid(r['provider_id']),r['event_type'],r['source_reference'])]
        r['duplicate_reference_ids']=[v for v in repeated if v!=r['id']] if r['source_reference'] else []
    if native:
        payouts=bounded(db,select(m.PayoutAllocation).where(m.PayoutAllocation.tenant_id==ctx.tenant_id,m.PayoutAllocation.settlement_batch_id.in_({a.settlement_batch_id for a in native}),m.PayoutAllocation.created_at<=as_of))
        by_payout=defaultdict(list)
        for a in payouts:by_payout[str(a.settlement_batch_id)].append(str(a.payout_id))
        for r in output:r['payout_reference']=sorted({p for sid in r['settlement_reference'] or [] for p in by_payout[sid]}) or None
    return output


def evaluation_snapshot(db,ctx,request):
    as_of=pinned_time(request.as_of);identifiers=set(request.entity_ids);run_ids=set()
    if request.verification_run_id:
        verification=scoped(db,ctx,m.FinancialVerificationRun,request.verification_run_id)
        if verification.created_at>as_of:raise InvalidOperation('Verification was unavailable at the requested as-of time')
        if request.reconciliation_run_id and verification.reconciliation_run_id!=request.reconciliation_run_id:raise InvalidOperation('Verification/reconciliation scopes differ')
        run_ids.add(verification.reconciliation_run_id)
    if request.reconciliation_run_id:scoped(db,ctx,m.ReconciliationRun,request.reconciliation_run_id);run_ids.add(request.reconciliation_run_id)
    if run_ids:
        inputs=bounded(db,select(m.RunInputEvent).where(m.RunInputEvent.tenant_id==ctx.tenant_id,m.RunInputEvent.reconciliation_run_id.in_(run_ids)))
        identifiers.update(r.financial_event_id for r in inputs)
    rows=bounded(db,select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==ctx.tenant_id,m.FinancialEvent.id.in_(identifiers)).order_by(m.FinancialEvent.id))
    if len(rows)!=len(identifiers):raise InvalidOperation('One or more assessment source records are unavailable in the authorized scope')
    if any(e.ingested_at>as_of for e in rows):raise InvalidOperation('Source observation was not available at the requested as-of time')
    records=events(db,ctx,rows,as_of)
    results=bounded(db,select(m.ReconciliationResult).where(m.ReconciliationResult.tenant_id==ctx.tenant_id,m.ReconciliationResult.financial_event_id.in_(identifiers),m.ReconciliationResult.created_at<=as_of))
    run_ids.update(r.reconciliation_run_id for r in results)
    executions=bounded(db,select(m.ReconciliationExecution).where(m.ReconciliationExecution.tenant_id==ctx.tenant_id,m.ReconciliationExecution.reconciliation_run_id.in_(run_ids),m.ReconciliationExecution.created_at<=as_of))
    exec_by_run={r.reconciliation_run_id:r for r in executions if r.completed_at and r.completed_at<=as_of}
    matching_policies={p.id:p for p in bounded(db,select(m.MatchingPolicyVersion).where(m.MatchingPolicyVersion.tenant_id==ctx.tenant_id,m.MatchingPolicyVersion.id.in_({r.policy_id for r in executions})))}
    candidates=bounded(db,select(m.MatchCandidate).where(m.MatchCandidate.tenant_id==ctx.tenant_id,m.MatchCandidate.reconciliation_run_id.in_(run_ids),m.MatchCandidate.created_at<=as_of))
    reviews=bounded(db,select(m.ReviewDecision).where(m.ReviewDecision.tenant_id==ctx.tenant_id,m.ReviewDecision.candidate_id.in_({c.id for c in candidates}),m.ReviewDecision.created_at<=as_of).order_by(m.ReviewDecision.decision_number))
    latest_review={r.candidate_id:r for r in reviews}
    allocations=bounded(db,select(m.MatchAllocation).where(m.MatchAllocation.tenant_id==ctx.tenant_id,m.MatchAllocation.reconciliation_run_id.in_(run_ids),m.MatchAllocation.created_at<=as_of))
    accepted={a.candidate_id for a in allocations};allocated=defaultdict(int)
    for a in allocations:allocated[(a.reconciliation_run_id,a.source_event_id)]+=a.allocated_amount_minor;allocated[(a.reconciliation_run_id,a.target_event_id)]+=a.allocated_amount_minor
    verifications=bounded(db,select(m.FinancialVerificationRun).where(m.FinancialVerificationRun.tenant_id==ctx.tenant_id,m.FinancialVerificationRun.reconciliation_run_id.in_(run_ids),m.FinancialVerificationRun.scope=='reconciliation',m.FinancialVerificationRun.created_at<=as_of).order_by(m.FinancialVerificationRun.created_at,m.FinancialVerificationRun.id))
    by_verification={}
    for v in verifications:
        if request.verification_run_id and v.id!=request.verification_run_id:continue
        if v.completed_at and v.completed_at<=as_of:by_verification[v.reconciliation_run_id]=v
    check_rows=bounded(db,select(m.FinancialVerificationResult).where(m.FinancialVerificationResult.tenant_id==ctx.tenant_id,m.FinancialVerificationResult.verification_run_id.in_({v.id for v in by_verification.values()})))
    by_checks=defaultdict(list)
    for c in checks(check_rows):by_checks[c['verification_run_id']].append(c)
    issues=bounded(db,select(m.Discrepancy).where(m.Discrepancy.tenant_id==ctx.tenant_id,m.Discrepancy.reconciliation_run_id.in_(run_ids),m.Discrepancy.created_at<=as_of))
    audits=bounded(db,select(m.AuditEvent).where(m.AuditEvent.tenant_id==ctx.tenant_id,or_(m.AuditEvent.financial_event_id.in_(identifiers),m.AuditEvent.target_id.in_(identifiers|run_ids|{v.id for v in by_verification.values()}|{e.raw_event_id for e in rows})),m.AuditEvent.occurred_at<=as_of))
    for record in records:
        relevant=[r for r in results if str(r.financial_event_id)==record['id'] and (not request.reconciliation_run_id or r.reconciliation_run_id==request.reconciliation_run_id) and (not request.verification_run_id or r.reconciliation_run_id in by_verification)]
        result=max(relevant,key=lambda r:(r.created_at,str(r.id)),default=None)
        if result:
            run=result.reconciliation_run_id;execution=exec_by_run.get(run);amount=allocated[(run,result.financial_event_id)]
            record['matching']={'run_id':str(run),'policy':matching_policies[execution.policy_id].definition if execution and execution.policy_id in matching_policies else {},'policy_id':str(execution.policy_id) if execution else None,'classification':'matched' if amount==result.eligible_minor and amount>0 else result.classification,'completed_at':execution.completed_at.isoformat() if execution else None,
                'candidates':[{'id':str(c.id),'strategy':c.strategy,'rule_id':c.rule_id,'rule_version':c.rule_version,'decision':c.decision,'eligible':c.eligible,'evidence':c.evidence,'accepted_effect':c.id in accepted,'reviewed':c.id in latest_review,'review':{'id':str(latest_review[c.id].id),'action':latest_review[c.id].action,'actor_id':latest_review[c.id].actor_id,'comments':latest_review[c.id].comments} if c.id in latest_review else None}
                    for c in candidates if c.reconciliation_run_id==run and record['id'] in c.source_event_ids+c.target_event_ids]}
            v=by_verification.get(run)
            if v and any(e['id']==record['id'] for e in v.snapshot.get('events',[])):
                record['financial']={'id':str(v.id),'status':v.verification_status,'scope':v.scope,'completed_at':v.completed_at.isoformat(),'snapshot_hash':v.snapshot_hash,'checks':by_checks[str(v.id)]}
            record['discrepancies']=[{'id':str(i.id),'severity':i.severity,'status':i.status if i.updated_at<=as_of else 'open','type':i.discrepancy_type} for i in issues if i.reconciliation_run_id==run]
        record['audit_ids']=[str(a.id) for a in audits if str(a.target_id) in {record['id'],record['raw_event_id'],record.get('matching',{}).get('run_id'),record.get('financial',{}).get('id')} or str(a.financial_event_id)==record['id']]
    return {'tenant_id':str(ctx.tenant_id),'as_of':as_of.isoformat(),'events':records}


def detection_snapshot(db,ctx,request):
    as_of=pinned_time(request.as_of)
    if request.window_end>as_of:raise InvalidOperation('Detection window cannot extend beyond the as-of time')
    for provider_id in request.provider_ids:scoped(db,ctx,m.Provider,provider_id)
    start=request.window_start;end=request.window_end;baseline_start=start-timedelta(days=request.baseline_days)
    source_rows=bounded(db,select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==ctx.tenant_id,m.FinancialEvent.provider_id.in_(request.provider_ids),
        m.FinancialEvent.occurred_at>=baseline_start,m.FinancialEvent.occurred_at<end,m.FinancialEvent.ingested_at<=as_of).order_by(m.FinancialEvent.occurred_at,m.FinancialEvent.id))
    # Only the latest canonical revision available at this as-of participates in anomaly populations.
    latest={}
    for row in source_rows:
        previous=latest.get(row.raw_event_id)
        if previous is None or (row.created_at,str(row.id))>(previous.created_at,str(previous.id)):latest[row.raw_event_id]=row
    records=events(db,ctx,list(latest.values()),as_of);target_events=[e for e in records if date_time(e['occurred_at'])>=start];history_events=[e for e in records if date_time(e['occurred_at'])<start]
    targets=[];history=[]
    def metric(base,name,value,occurred=None,available=None):
        return {key:base.get(key) for key in ['tenant_id','provider_id','currency','event_type','account_reference']}|{'id':base['id']+':'+name,'source_id':base['id'],'metric':name,'value':str(value),'occurred_at':occurred or base['occurred_at'],'available_at':available or base['available_at']}
    index={e['id']:e for e in records};refs={(e['provider_id'],e['source_reference']):e for e in records if e.get('source_reference')}
    for group,destination in [(history_events,history),(target_events,targets)]:
        for e in group:
            if e.get('amount_minor') is not None:destination.append(metric(e,'amount',e['amount_minor']))
            destination.append(metric(e,'ingestion_delay_seconds',(date_time(e['ingested_at'])-date_time(e['occurred_at'])).total_seconds()))
            if e['event_type']=='processing_fee':
                p=index.get(e.get('parent_event_id')) or refs.get((e['provider_id'],e.get('references',{}).get('parent_transaction_reference')))
                if p and p['currency']==e['currency'] and p.get('amount_minor') and e.get('amount_minor') is not None:
                    from decimal import Decimal,localcontext
                    with localcontext() as context:
                        context.prec=80;ratio=Decimal(e['amount_minor'])/Decimal(abs(p['amount_minor']))
                    destination.append(metric(e,'fee_ratio',ratio))
    native={};native_ids=set()
    for table,key,clock,amount_field,reference in [(m.SettlementBatch,'settlements',m.SettlementBatch.settlement_period_end,'net_amount_minor','external_batch_reference'),(m.Payout,'payouts',m.Payout.initiated_at,'amount_minor','external_payout_reference')]:
        rows=bounded(db,select(table).where(table.tenant_id==ctx.tenant_id,table.provider_id.in_(request.provider_ids),clock>=baseline_start,clock<end,table.created_at<=as_of).order_by(clock,table.id));current=[]
        for r in rows:
            occurred=r.settlement_period_end if key=='settlements' else r.initiated_at
            row={'id':str(r.id),'tenant_id':str(ctx.tenant_id),'provider_id':str(r.provider_id),'currency':r.currency,'event_type':'settlement' if key=='settlements' else 'payout','account_reference':None,
                'occurred_at':occurred.isoformat(),'available_at':r.created_at.isoformat(),'reference':getattr(r,reference),'status':r.status,'adjustment_minor':r.adjustment_amount_minor,
                'period_end':occurred.isoformat() if key=='settlements' else None,'initiated_at':occurred.isoformat() if key=='payouts' else None,'completed_at':r.completed_at.isoformat() if key=='payouts' and r.completed_at else r.created_at.isoformat() if r.status=='completed' else None}
            destination=targets if occurred>=start else history
            if getattr(r,amount_field) is not None:destination.append(metric(row,'settlement_net' if key=='settlements' else 'payout_amount',getattr(r,amount_field)))
            if occurred>=start:current.append(row);native_ids.add(r.id)
        native[key]=current
    # Operational event counts use ingestion time and include zero-count historical hour buckets.
    raw_rows=bounded(db,select(m.RawEvent).where(m.RawEvent.tenant_id==ctx.tenant_id,m.RawEvent.provider_id.in_(request.provider_ids),m.RawEvent.received_at>=baseline_start,m.RawEvent.received_at<end,m.RawEvent.received_at<=as_of))
    from collections import Counter
    counts=Counter((r.provider_id,r.received_at.replace(minute=0,second=0,microsecond=0)) for r in raw_rows)
    first_observed={}
    for raw in raw_rows:first_observed[raw.provider_id]=min(first_observed.get(raw.provider_id,raw.received_at),raw.received_at)
    first=baseline_start.replace(minute=0,second=0,microsecond=0);hour=first
    max_buckets=get_settings().assessment_max_buckets
    if ((end-first).total_seconds()/3600)*len(request.provider_ids)>max_buckets:raise InvalidOperation('Operational baseline bucket budget exceeded')
    while hour+timedelta(hours=1)<=end:
        # Exclude partial windows from bucket-to-bucket comparisons.
        complete=hour>=baseline_start and (hour>=start or hour+timedelta(hours=1)<=start)
        if complete:
            for provider_id in request.provider_ids:
                if provider_id not in first_observed or hour<first_observed[provider_id]:continue
                base={'id':str(provider_id)+':'+hour.isoformat(),'tenant_id':str(ctx.tenant_id),'provider_id':str(provider_id),'currency':'NON_MONETARY','event_type':'ingestion','account_reference':None,'occurred_at':hour.isoformat(),'available_at':(hour+timedelta(hours=1)).isoformat()}
                (targets if hour>=start else history).append(metric(base,'provider_hourly_volume',counts[(provider_id,hour)]))
        hour+=timedelta(hours=1)
    latest_verifications=bounded(db,select(m.FinancialVerificationRun).where(m.FinancialVerificationRun.tenant_id==ctx.tenant_id,m.FinancialVerificationRun.scope=='reconciliation',m.FinancialVerificationRun.completed_at<=as_of).order_by(m.FinancialVerificationRun.created_at.desc()))
    chosen={};event_ids={e['id'] for e in target_events}
    for v in latest_verifications:
        if v.reconciliation_run_id not in chosen and (event_ids.intersection(e['id'] for e in v.snapshot.get('events',[])) or native_ids.intersection(uid(r['id']) for key in ['settlements','payouts'] for r in v.snapshot.get(key,[]))):chosen[v.reconciliation_run_id]=v
    financial=bounded(db,select(m.FinancialVerificationResult).where(m.FinancialVerificationResult.tenant_id==ctx.tenant_id,m.FinancialVerificationResult.verification_run_id.in_({v.id for v in chosen.values()})))
    errors=bounded(db,select(m.IngestionError).where(m.IngestionError.tenant_id==ctx.tenant_id,m.IngestionError.created_at>=start,m.IngestionError.created_at<end,m.IngestionError.created_at<=as_of))
    jobs=bounded(db,select(m.IngestionJob).where(m.IngestionJob.tenant_id==ctx.tenant_id,m.IngestionJob.id.in_({e.job_id for e in errors}),m.IngestionJob.provider_id.in_(request.provider_ids)))
    job_provider={j.id:j.provider_id for j in jobs};ops=defaultdict(list)
    for error in errors:
        if error.job_id in job_provider and error.code=='invalid_row':ops[job_provider[error.job_id]].append(str(error.id))
    operational=[{'kind':'malformed','provider_id':str(provider),'count':len(ids),'source_ids':ids} for provider,ids in ops.items()]
    rejected=bounded(db,select(m.IngestionDelivery).join(m.EventRegistry,m.EventRegistry.id==m.IngestionDelivery.event_id).where(m.EventRegistry.tenant_id==ctx.tenant_id,m.EventRegistry.source_type=='webhook',m.IngestionDelivery.tenant_id==ctx.tenant_id,m.IngestionDelivery.provider_id.in_(request.provider_ids),m.IngestionDelivery.outcome=='rejected',m.IngestionDelivery.created_at>=start,m.IngestionDelivery.created_at<end,m.IngestionDelivery.created_at<=as_of))
    normalization_errors=bounded(db,select(m.NormalizationAttempt).where(m.NormalizationAttempt.tenant_id==ctx.tenant_id,m.NormalizationAttempt.provider_id.in_(request.provider_ids),m.NormalizationAttempt.outcome.in_(['quarantined','rejected']),m.NormalizationAttempt.created_at>=start,m.NormalizationAttempt.created_at<end,m.NormalizationAttempt.created_at<=as_of))
    for provider in request.provider_ids:
        malformed=[r for r in normalization_errors if r.provider_id==provider]
        if malformed:operational.append({'kind':'malformed','provider_id':str(provider),'count':len(malformed),'source_ids':[str(r.id) for r in malformed],'coverage':'Stage 4 rejected/quarantined normalization outcomes, not arbitrary API errors'})
        rows=[r for r in rejected if r.provider_id==provider]
        if rows:operational.append({'kind':'webhook_failures','provider_id':str(provider),'count':len(rows),'source_ids':[str(r.id) for r in rows],'coverage':'Recorded rejected deliveries only; HTTP authentication rejections before persistence are unavailable'})
    return {'tenant_id':str(ctx.tenant_id),'as_of':as_of.isoformat(),'window_start':start.isoformat(),'window_end':end.isoformat(),'baseline_start':baseline_start.isoformat(),'events':target_events,'history_events':history_events,'context_events':records,'targets':targets,'history':history,'financial_checks':checks(financial),'operational':operational,**native}


def date_time(value):return datetime.fromisoformat(value)
