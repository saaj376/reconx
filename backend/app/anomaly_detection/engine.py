"""Rule findings and statistical outliers remain independent of financial discrepancies."""
from collections import defaultdict,Counter
from decimal import Decimal,localcontext
from datetime import timezone
from app.trust_engine.contracts import AnomalyPolicy
from app.trust_engine.engine import date
from app.anomaly_detection.statistics import evaluate as statistical,population
from app.financial_integrity.money import exact,MoneyError

RULES={
 'transaction.large':'Configured upper transaction amount', 'transaction.small':'Configured lower transaction amount',
 'transaction.repeated':'Repeated equal financial observations; no automatic deduplication',
 'transaction.frequency':'Unexpected event frequency or burst', 'transaction.failures':'Repeated failed lifecycle observations',
 'transaction.refund_rate':'Refund/capture ratio differs from historical ratio', 'transaction.reversals':'Unexpected reversal frequency',
 'transaction.lifecycle':'Stage 4/6 lifecycle failures', 'fee.ratio':'Fee/base ratio exceeds explicit threshold',
 'financial.rule':'Existing Stage 6 financial invariant failure; no recomputation',
 'settlement.delay':'Unexpected reporting/completion delay', 'settlement.missing':'Expected settlement association not yet present',
 'settlement.duplicate':'Repeated provider/currency statement identity', 'settlement.adjustment':'Unusual signed settlement adjustment',
 'settlement.frequency':'Configured native statement frequency', 'payout.frequency':'Configured native payout frequency',
 'payout.delay':'Payout reporting/completion delay','payout.duplicate':'Repeated payout source identity',
 'provider.malformed':'Increased malformed/quarantined ingestion outcomes', 'provider.webhook_failures':'Increased recorded webhook failure observations',
 'provider.distribution':'Changed canonical event-type distribution', 'provider.delay':'Unusual observed event ingestion delay',
 'provider.api_failures':'Requires real API telemetry; unavailable before provider integration',
 'statistical.z_score':'Population mean and standard deviation', 'statistical.modified_z_score':'Median and median absolute deviation',
 'statistical.iqr':'Explicit quantile fences', 'statistical.rolling':'Rolling historical mean and standard deviation',
 'statistical.moving_window':'Historical-window level comparison', 'statistical.trend':'Timestamp-based linear trend residual',
 'isolation_forest':'Optional seeded isolation-depth outlier detection'}

def catalogue():return [{'rule_id':key,'version':'1','description':value,'severity':'MEDIUM','enabled':True} for key,value in RULES.items()]

def detect(snapshot,policy=None):
    policy=AnomalyPolicy.model_validate(policy or {});as_of=date(snapshot['as_of']);cutoff=date(snapshot['window_start']);events=snapshot.get('events',[]);findings=[];diagnostics=[]
    def emit(rule,ids,observed,expected,explanation,severity='MEDIUM',evidence=None,category=None,method='rule'):
        if policy.enabled_rule_ids is not None and rule not in policy.enabled_rule_ids:return
        severity=policy.severity_overrides.get(rule,severity)
        try:
            with localcontext() as ctx:
                ctx.prec=80;deviation=str(exact(observed)-exact(expected))
        except MoneyError:deviation=None
        findings.append({'deviation':deviation,'rule_id':rule,'rule_version':'1','method':method,'category':category or rule.split('.')[0],'severity':severity,'related_ids':sorted(set(ids)),
            'observed':str(observed) if observed is not None else None,'expected':str(expected) if expected is not None else None,'explanation':explanation,
            'evidence':evidence or {},'confidence':{'interpretation':'Evidence of unusual behavior or an existing deterministic violation, never a fraud probability'},'review_status':'NEW'})
    same=defaultdict(list);minutes=defaultdict(list);failed=defaultdict(list);reversals=defaultdict(list);by_provider=defaultdict(list);history_by_provider=defaultdict(list)
    by_id={e['id']:e for e in snapshot.get('context_events',[])+events}
    refs={(e['provider_id'],e.get('source_reference')):e for e in by_id.values() if e.get('source_reference')}
    for e in events:
        by_provider[e['provider_id']].append(e)
        key=(*population(e)[:5],e.get('amount_minor'));same[key].append(e['id'])
        minutes[(*population(e)[:5],e['occurred_at'][:16])].append(e['id'])
        if e.get('lifecycle_status')=='failed':failed[e['provider_id']].append(e['id'])
        if 'reversal' in e['event_type']:reversals[e['provider_id']].append(e['id'])
        for finding in e.get('validation_findings',[]):
            if finding['severity']=='error' and finding['rule_id'] in ['semantic.status','semantic.event_type']:
                emit('transaction.lifecycle',[e['id']],None,'supported Stage 4 lifecycle','Existing normalization finding identifies an unsupported lifecycle state.','HIGH',{'normalization_finding':finding})
        amount=e.get('amount_minor')
        if amount is not None and e.get('currency')==policy.thresholds_currency:
            if policy.max_amount_minor is not None and abs(amount)>policy.max_amount_minor:emit('transaction.large',[e['id']],amount,policy.max_amount_minor,'Observed transaction exceeds the explicitly configured currency threshold.')
            if policy.min_amount_minor is not None and abs(amount)<policy.min_amount_minor:emit('transaction.small',[e['id']],amount,policy.min_amount_minor,'Observed transaction is below the explicitly configured currency threshold.','LOW')
        if e['event_type']=='processing_fee':
            parent=by_id.get(e.get('parent_event_id')) or refs.get((e['provider_id'],e.get('references',{}).get('parent_transaction_reference')))
            if parent and parent.get('amount_minor') and parent['currency']==e['currency'] and amount is not None:
                with localcontext() as ctx:
                    ctx.prec=80;ratio=Decimal(abs(amount))/Decimal(abs(parent['amount_minor']))
                if ratio>policy.max_fee_ratio:emit('fee.ratio',[parent['id'],e['id']],ratio,policy.max_fee_ratio,'Fee/base ratio exceeds the configured threshold; contractual correctness still belongs to Stage 6.',evidence={'fee_minor':amount,'base_minor':parent['amount_minor'],'currency':e['currency']})
        delay=(date(e['ingested_at'])-date(e['occurred_at'])).total_seconds()
        if delay>policy.max_reporting_delay_seconds:emit('provider.delay',[e['id']],delay,policy.max_reporting_delay_seconds,'Observed ingestion delay exceeds the configured reporting cadence.','LOW')
        if e['event_type']=='capture' and not e.get('settlement_reference') and (as_of-date(e['occurred_at'])).total_seconds()>policy.max_reporting_delay_seconds:
            emit('settlement.missing',[e['id']],None,'source-backed settlement association','No settlement relationship is available after the configured reporting allowance. This is missing evidence, not proof that settlement never occurred.')
    for ids in same.values():
        if len(ids)>=policy.duplicate_count:emit('transaction.repeated',ids,len(ids),policy.duplicate_count,'Repeated equal observations within this window require review; legitimate identical transactions remain untouched.','LOW')
    for ids in minutes.values():
        if len(ids)>policy.burst_count:emit('transaction.frequency',ids,len(ids),policy.burst_count,'Per-population minute burst exceeds the configured limit.')
    for provider,ids in failed.items():
        if len(ids)>=policy.failure_count:emit('transaction.failures',ids,len(ids),policy.failure_count,'Repeated failed transactions in the selected provider reporting window.')
    for provider,ids in reversals.items():
        if len(ids)>=policy.failure_count:emit('transaction.reversals',ids,len(ids),policy.failure_count,'Reversal frequency exceeds the configured limit; event types remain distinct.')
    for e in snapshot.get('history_events',[]):history_by_provider[e['provider_id']].append(e)
    for provider,current in by_provider.items():
        previous=history_by_provider[provider]
        # Currency remains a mandatory grouping dimension for financial rates.
        for currency in {e['currency'] for e in current}:
            a=[e for e in current if e['currency']==currency];b=[e for e in previous if e['currency']==currency]
            captures=sum(e['event_type']=='capture' for e in a);old_captures=sum(e['event_type']=='capture' for e in b)
            if len(b)>=policy.min_samples:
                with localcontext() as ctx:
                    ctx.prec=80;failed_now=Decimal(sum(e.get('lifecycle_status')=='failed' for e in a))/len(a);failed_old=Decimal(sum(e.get('lifecycle_status')=='failed' for e in b))/len(b)
                if failed_now-failed_old>policy.rate_delta:emit('transaction.failures',[e['id'] for e in a],failed_now,failed_old,'Failed lifecycle observation rate increased beyond the configured historical delta.',evidence={'currency':currency,'historical_sample_count':len(b)})
            if len(b)>=policy.min_samples and captures and old_captures:
                with localcontext() as ctx:
                    ctx.prec=80;now=Decimal(sum(e['event_type']=='refund' for e in a))/captures;old=Decimal(sum(e['event_type']=='refund' for e in b))/old_captures
                if now-old>policy.rate_delta:emit('transaction.refund_rate',[e['id'] for e in a],now,old,'Refund/capture frequency ratio increased beyond the explicit delta.',evidence={'currency':currency,'historical_ids':[e['id'] for e in b]})
            if len(b)>=policy.min_samples:
                ca,cb=Counter(e['event_type'] for e in a),Counter(e['event_type'] for e in b)
                with localcontext() as ctx:
                    ctx.prec=80;delta=max(abs(Decimal(ca[k])/len(a)-Decimal(cb[k])/len(b)) for k in ca.keys()|cb.keys())
                if delta>policy.rate_delta:emit('provider.distribution',[e['id'] for e in a],delta,policy.rate_delta,'Maximum event-type proportion difference exceeds the configured delta.',evidence={'currency':currency,'current_counts':dict(ca),'historical_counts':dict(cb)})
    for kind in ['settlements','payouts']:
        duplicate=defaultdict(list);native_frequency=defaultdict(list)
        for row in snapshot.get(kind,[]):
            duplicate[(row['provider_id'],row['currency'],row.get('reference'))].append(row['id'])
            clock=row.get('initiated_at') if kind=='payouts' else row.get('period_end')
            if clock:native_frequency[(row['provider_id'],row['currency'],date(clock).astimezone(timezone.utc).isoformat()[:16])].append(row['id'])
            end=row.get('completed_at') or snapshot['as_of'];start=row.get('initiated_at') if kind=='payouts' else row.get('period_end');delay=(date(end)-date(start)).total_seconds() if start else None
            if delay is not None and delay>policy.max_reporting_delay_seconds:emit('payout.delay' if kind=='payouts' else 'settlement.delay',[row['id']],delay,policy.max_reporting_delay_seconds,'Reporting/completion delay exceeds the selected lifecycle allowance.',evidence={'start':start,'end':end,'source_status':row.get('status')})
            adjustment=row.get('adjustment_minor')
            if kind=='settlements' and adjustment is not None and policy.max_adjustment_minor is not None and row['currency']==policy.thresholds_currency and abs(adjustment)>policy.max_adjustment_minor:
                emit('settlement.adjustment',[row['id']],adjustment,policy.max_adjustment_minor,'Signed adjustment magnitude exceeds an explicit currency-specific threshold.')
        for ids in native_frequency.values():
            if len(ids)>policy.burst_count:emit('payout.frequency' if kind=='payouts' else 'settlement.frequency',ids,len(ids),policy.burst_count,'Native source record frequency exceeds the explicit compatible-provider/currency minute limit.')
        for ids in duplicate.values():
            if len(ids)>1:emit('payout.duplicate' if kind=='payouts' else 'settlement.duplicate',ids,len(ids),1,'Repeated source reference requires review; no financial deduplication is performed.','HIGH')
    for check in snapshot.get('financial_checks',[]):
        if check['status']=='FAILED':
            category='fee' if check['category'] in ['FEE_INTEGRITY','TAX_INTEGRITY'] else 'reserve' if check['category']=='RESERVE_INTEGRITY' else 'lifecycle' if check['category'] in ['LIFECYCLE_INTEGRITY','REFUND_INTEGRITY','REVERSAL_INTEGRITY'] else check['category'].lower()
            emit('transaction.lifecycle' if category=='lifecycle' else 'financial.rule',check.get('event_ids',[])+[str(check[k]) for k in ['settlement_id','payout_id','journal_id'] if check.get(k)],check.get('observed_minor'),check.get('expected_minor'),
                'Existing Stage 6 invariant failure reused verbatim; the anomaly engine does not recalculate or change the discrepancy.','HIGH',{'verification_run_id':check.get('verification_run_id'),'result_id':check['id'],'financial_rule_id':check['rule_id'],'code':check['code'],'financial_component':check.get('evidence',{}).get('component')},category)
        elif check['code']=='MISSING_PAYOUT':emit('financial.rule',[check['settlement_id']] if check.get('settlement_id') else [],None,'payout source record','Stage 6 reports a missing or partial payout.','MEDIUM',{'result_id':check['id'],'code':check['code']},'payout')
    for row in snapshot.get('operational',[]):
        if row['kind'] in ['malformed','webhook_failures','api_failures'] and row['count']>=policy.failure_count:
            emit('provider.'+row['kind'],row.get('source_ids',[]),row['count'],policy.failure_count,'Recorded operational failures exceed the configured window threshold.',evidence=row)
    if not any(r['kind']=='api_failures' for r in snapshot.get('operational',[])):diagnostics.append({'rule_id':'provider.api_failures','status':'NOT_EVALUABLE','reason':'No real provider API synchronization telemetry exists in Stages 1–6; no API failure measurements were invented.'})
    stat=statistical(snapshot.get('targets',[]),snapshot.get('history',[]),cutoff,as_of,policy)
    statistical_sources={r['id']:r.get('source_id',r['id']) for r in snapshot.get('targets',[])}
    for result in stat['results']:
        if result['anomalous']:emit('statistical.'+result['method'],[statistical_sources[result['record_id']]],result['observed'],result['expected'],result['explanation'],result['severity'],result,result['metric'],'statistical')
    return {'findings':findings,'statistical_results':stat['results'],'baselines':stat['baselines'],'diagnostics':diagnostics,'policy':policy.model_dump(mode='json')}
