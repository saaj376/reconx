"""Independent evidence dimensions and explicit gates; no matching or financial calculation."""
from datetime import datetime
from app.trust_engine.contracts import TrustPolicy,DIMENSIONS
from app.trust_engine.quality import assess

def date(value):
    if not value:return None
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.tzinfo is None or result.utcoffset() is None:raise ValueError('Aware timestamp required')
    return result

def evaluate(record,context,policy=None,profiles=()):
    policy=TrustPolicy.model_validate(policy or {});as_of=date(context['as_of']); match=record.get('matching');financial=record.get('financial')
    quality=assess(record,profiles,financial.get('checks',[]) if financial else [])
    results=[]
    def dimension(name,predicates,evidence,explanation):
        weights=getattr(policy.weights,name); numerator=sum(weights[k] for k,v in predicates.items() if v is True);denominator=sum(weights.values())
        results.append({'dimension':name,'score':100*numerator//denominator,'status':'INSUFFICIENT_EVIDENCE' if any(v is None for v in predicates.values()) else 'PASSED' if all(predicates.values()) else 'DEGRADED',
            'rules_applied':[{'rule_id':'trust.'+name+'.'+key,'rule_version':'1','weight':weights[key],'passed':value} for key,value in predicates.items()],
            'supporting_evidence':evidence,'missing_evidence':[key for key,value in predicates.items() if value is None],
            'calculation':{'passed_weight':numerator,'total_weight':denominator,'method':'floor(100 * passed_weight / total_weight); unknown predicates earn no credit'},'explanation':explanation,'evaluated_at':context['as_of']})
    candidates=match.get('candidates',[]) if match else []
    accepted=[c for c in candidates if c.get('accepted_effect')]
    constraints=all(c.get('evidence',{}).get('constraints') and all(c['evidence']['constraints'].values()) for c in accepted) if accepted else None
    dimensions_agree=all((c['evidence'].get('constraints',{}).get('currency') is True and c['evidence'].get('constraints',{}).get('amount') is True) or ('conservation' in c['evidence'].get('matched_attributes',[]) and c['evidence'].get('constraints',{}).get('all_distribution_edges') is True) for c in accepted) if accepted else None
    def identifier_evidence(candidate):
        e=candidate['evidence'];comparisons=e.get('reference_comparison',[])
        referenced=any(r.get('equal') and r.get('namespace') for r in comparisons if isinstance(r,dict))
        batch='declared_batch_identity' in e.get('matched_attributes',[]) and bool(comparisons)
        configured=match.get('policy',{}).get('composite_unique_business_key')
        composite=e.get('composite_comparison',{})
        return bool(referenced or batch or configured and composite and all(v.get('equal') for v in composite.values()))
    strong=all(identifier_evidence(c) for c in accepted) if accepted else None
    temporal=all(c['evidence'].get('timestamp_difference_microseconds') is not None or 'timestamp' in c['evidence'].get('matched_attributes',[]) or 'date_window' in c['evidence'].get('matched_attributes',[]) for c in accepted) if accepted else None
    classification=match.get('classification') if match else None
    unresolved=any(c.get('decision') in ['ambiguous','pending_review','conflict'] and not c.get('reviewed') for c in candidates)
    dimension('match_confidence',{'unambiguous':classification=='matched' and not unresolved if match else None,'constraints':constraints,'amount_currency':dimensions_agree,'identity':strong,'temporal':temporal,'review':not unresolved if match else None},
        {'run_id':match.get('run_id') if match else None,'classification':classification,'candidates':candidates},'Uses stored Stage 5 decisions and individual evidence dimensions; never rematches or treats a ranking score as financial truth.')
    findings=quality['findings']; mandatory=[f for f in findings if f.get('evidence',{}).get('required')]
    dimension('data_completeness',{'mandatory_fields':all(f['status']=='VALID' for f in mandatory) if mandatory else None,
        'normalization':record.get('validation_status')=='valid' if record.get('normalization_attempt_id') else None,
        'references':bool(record.get('references')),'workflow':not any(f['rule_id']=='quality.workflow' and f['status'] in ['INCOMPLETE','INVALID'] for f in findings) if financial else None},
        {'quality':quality,'profiles':profiles,'profile_versions':context.get('profile_refs',[])},'Mandatory and optional requirements remain separate; Stage 4 findings and Stage 6 missing-workflow evidence are reused.')
    raw=record.get('raw_evidence',{});provenance=raw.get('provenance','unknown')
    dimension('evidence_quality',{'raw':bool(raw.get('id') and raw.get('payload_preserved') and raw.get('hash_matches')),
        'normalization':bool(record.get('normalization_attempt_id')),'provenance':provenance=='authenticated_webhook',
        'matching':bool(candidates),'financial':bool(financial and financial.get('checks')),'audit':bool(record.get('audit_ids'))},
        {'raw':raw,'normalization_attempt_id':record.get('normalization_attempt_id'),'financial_run_id':financial.get('id') if financial else None,'audit_ids':record.get('audit_ids',[])},'Transport-authenticated, synthetic, manual and unknown provenance are distinct; synthetic/manual evidence cannot establish authenticated provider source quality.')
    occurred,ingested=date(record.get('occurred_at')),date(record.get('ingested_at'))
    closed=record.get('lifecycle_status') in policy.closed_lifecycle_statuses and financial and financial.get('status') in ['VERIFIED','VERIFIED_WITH_WARNINGS']
    def recent(value,seconds):
        t=date(value)
        return None if t is None else 0<=(as_of-t).total_seconds()<=seconds
    delay=(ingested-occurred).total_seconds() if occurred and ingested else None
    dimension('data_freshness',{'ingestion_delay':None if delay is None else 0<=delay<=policy.max_ingestion_delay_seconds,
        'report_age':True if closed else recent(record.get('last_provider_update_at') or record.get('ingested_at'),policy.max_pending_report_age_seconds),
        'reconciliation_age':True if closed else recent(match.get('completed_at') if match else None,policy.max_reconciliation_age_seconds),
        'verification_age':True if closed else recent(financial.get('completed_at') if financial else None,policy.max_verification_age_seconds)},
        {'occurred_at':record.get('occurred_at'),'ingested_at':record.get('ingested_at'),'last_successful_sync':record.get('last_successful_sync'),'last_provider_update_at':record.get('last_provider_update_at'),'unavailable_provider_clocks':[key for key in ['last_successful_sync','last_provider_update_at'] if record.get(key) is None],'closed_reporting_lifecycle':bool(closed),'ingestion_delay_seconds':delay},
        'A closed, financially verified reporting lifecycle does not become stale merely because the event is old; ingestion delay remains a separate observation. Missing provider synchronization telemetry is not invented.')
    issues=record.get('discrepancies',[]);open_issues=[i for i in issues if i['status'] not in ['resolved','dismissed']]
    state=financial.get('status') if financial else None
    dimension('financial_integrity',{'verification':state in ['VERIFIED','VERIFIED_WITH_WARNINGS'] if state else None,
        'coverage':all(c['status'] in ['VERIFIED','VERIFIED_WITH_WARNINGS','SKIPPED'] for c in financial.get('checks',[])) if financial and financial.get('checks') else None,
        'unresolved_issues':not open_issues if financial else None},
        {'run':financial,'unresolved_discrepancies':open_issues},'Consumes actual Stage 6 status and check history without recalculating or overriding any financial result.')
    gates=[]
    if state=='FAILED':gates.append('FAILED_FINANCIAL_INTEGRITY')
    if any(i['severity']=='critical' for i in open_issues):gates.append('UNRESOLVED_CRITICAL_DISCREPANCY')
    missing_source=not (raw.get('id') and raw.get('payload_preserved') and raw.get('hash_matches'))
    if missing_source:gates.append('MISSING_MANDATORY_SOURCE_EVIDENCE')
    if state not in ['VERIFIED','VERIFIED_WITH_WARNINGS','FAILED']:gates.append('INCOMPLETE_FINANCIAL_VERIFICATION')
    if classification!='matched' or unresolved:gates.append('UNCONFIRMED_MATCH')
    if quality['status'] in ['INCOMPLETE','INVALID','NOT_EVALUABLE']:gates.append('INCOMPLETE_CANONICAL_DATA')
    if provenance!='authenticated_webhook':gates.append('NON_AUTHENTICATED_PROVIDER_PROVENANCE')
    if any(g in gates for g in ['FAILED_FINANCIAL_INTEGRITY','UNRESOLVED_CRITICAL_DISCREPANCY']):overall='BLOCKED'
    elif any(g in gates for g in ['MISSING_MANDATORY_SOURCE_EVIDENCE','INCOMPLETE_FINANCIAL_VERIFICATION','INCOMPLETE_CANONICAL_DATA']):overall='INSUFFICIENT_EVIDENCE'
    elif 'UNCONFIRMED_MATCH' in gates:overall='LOW_TRUST'
    elif not gates and all(d['score']>=policy.high_min for d in results):overall='HIGH_TRUST'
    elif all(d['score']>=policy.moderate_min for d in results):overall='MODERATE_TRUST'
    else:overall='LOW_TRUST'
    return {'entity_id':record['id'],'classification':overall,'dimensions':results,'quality':quality,'gates':gates,'policy':policy.model_dump(mode='json'),'evaluated_at':context['as_of']}
