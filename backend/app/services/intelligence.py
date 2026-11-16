"""Authenticated evidence facade used by REST and MCP; no independent financial decisions."""
from datetime import datetime, timezone, timedelta
from uuid import UUID, uuid4
from sqlalchemy import select, func, or_, text, Text
from sqlalchemy.dialects.postgresql import array
from app import models as m
from app.services.intelligence_evidence import Evidence, identifiers, minor
from app.services.persistence import InvalidOperation, RecordNotFound
from app.mcp_server.schemas import outputs as o
from app.mcp_server.schemas import inputs as i
from app.ingestion.payloads import fingerprint


class Intelligence(Evidence):
    def run_summary(self,run_id):
        run=self.get(m.ReconciliationRun,run_id)
        job=self.db.scalar(self.query(m.ReconciliationExecution,m.ReconciliationExecution.reconciliation_run_id==run_id).limit(1))
        verifications=self.rows(m.FinancialVerificationRun,m.FinancialVerificationRun.reconciliation_run_id==run_id,limit=100)
        status=job.financial_verification_status if job else 'PENDING'
        recorded=job.statistics if job else {}
        stats={k:v for k,v in recorded.items() if k in ('records','candidates') and type(v) is int}
        stats.update({k:v for k,v in recorded.get('classifications',{}).items() if k in
            ('matched','unmatched','ambiguous','conflict','excluded','partially_matched','pending_review') and type(v) is int})
        return o.RunSummary(reconciliation_run_id=run.id,job_id=job.id if job else None,status=job.status if job else run.status,
            statistics=stats,policy_version=run.policy_version,engine_version=run.engine_version,
            input_snapshot_reference='reconx://reconciliation/'+str(run.id),financial_verification_status=status,
            verification_run_ids=[v.id for v in verifications],evidence=[o.EvidenceRef(kind='reconciliation_run',id=run.id)])

    def reconcile(self,data):
        if data.operation=='inspect':return o.ReconcileResult(operation='inspect',run=self.run_summary(data.reconciliation_run_id))
        for identifier in data.source_event_ids+data.target_event_ids:self.get(m.FinancialEvent,identifier)
        if data.operation=='preview':return o.ReconcileResult(operation='preview',source_count=len(data.source_event_ids),target_count=len(data.target_event_ids),will_enqueue=True)
        from app.reconciliation.service import create_run,enqueue
        from app.reconciliation.contracts import RunRequest,Policy
        # Fixed established policy. No client-supplied policy, override, allocation scope or weak matching.
        registered=self.db.scalar(self.query(m.MatchingPolicyVersion,m.MatchingPolicyVersion.name=='strict',m.MatchingPolicyVersion.version=='v1').limit(1))
        policy=Policy.model_validate(registered.definition) if registered else Policy()
        job=create_run(self.db,self.ctx,RunRequest(request_key=data.request_key,source_event_ids=data.source_event_ids,
            target_event_ids=data.target_event_ids,source_dataset='authorized-evidence-source',target_dataset='authorized-evidence-target',policy=policy))
        if job.status=='recorded':enqueue(self.db,self.ctx,job.reconciliation_run_id)
        # A failed existing execution is returned, never silently rerun under a repeated request.
        return o.ReconcileResult(operation='request',run=self.run_summary(job.reconciliation_run_id))

    def findings(self,data,kind):
        if data.reconciliation_run_id:self.get(m.ReconciliationRun,data.reconciliation_run_id)
        if data.transaction_id:self.get(m.FinancialEvent,data.transaction_id)
        if data.provider_id:self.get(m.Provider,data.provider_id)
        event_scope=select(m.FinancialEvent.id).where(m.FinancialEvent.tenant_id==self.ctx.tenant_id)
        if data.provider_id:event_scope=event_scope.where(m.FinancialEvent.provider_id==data.provider_id)
        if data.transaction_id:event_scope=event_scope.where(m.FinancialEvent.id==data.transaction_id)
        if data.evidence_kind=='anomalies' and kind!='authorization':
            clauses=[m.Anomaly.rule_id.in_(['transaction.repeated','settlement.duplicate','payout.duplicate'])] if kind=='duplicate' else [m.Anomaly.category.in_(['fee','tax','FEE_INTEGRITY','TAX_INTEGRITY'])]
            if data.transaction_id:clauses.append(m.Anomaly.related_ids.contains([str(data.transaction_id)]))
            if data.provider_id:
                event_ids=list(self.db.scalars(event_scope.limit(201)))
                if len(event_ids)>200:raise InvalidOperation('Narrow anomaly provider scope with a transaction ID')
                clauses.append(m.Anomaly.related_ids.has_any(array([str(v) for v in event_ids],type_=Text)))
            if data.reconciliation_run_id:
                run_ids=list(self.db.scalars(select(m.RunInputEvent.financial_event_id).where(m.RunInputEvent.tenant_id==self.ctx.tenant_id,
                    m.RunInputEvent.reconciliation_run_id==data.reconciliation_run_id).limit(201)))
                if len(run_ids)>200:raise InvalidOperation('Narrow anomaly run scope')
                clauses.append(m.Anomaly.related_ids.has_any(array([str(v) for v in run_ids],type_=Text)))
            rows,cursor=self.page(m.Anomaly,data,clauses,'findings:'+kind)
            return o.FindingPage(items=[self.anomaly(r) for r in rows],next_cursor=cursor)
        categories={'fee':['FEE_INTEGRITY','TAX_INTEGRITY'],'authorization':['LIFECYCLE_INTEGRITY','REFUND_INTEGRITY'],'duplicate':['REVERSAL_INTEGRITY','LEDGER_INTEGRITY']}[kind]
        clauses=[m.FinancialVerificationResult.category.in_(categories),m.FinancialVerificationResult.status.in_(['FAILED','PARTIALLY_VERIFIED','NOT_VERIFIABLE','VERIFIED_WITH_WARNINGS'])]
        if kind=='authorization':clauses.append(m.FinancialVerificationResult.rule_id.in_(['lifecycle.parent','lifecycle.capacity']))
        if kind=='duplicate':clauses.append(m.FinancialVerificationResult.rule_id.in_(['lifecycle.duplicates','ledger.duplicate_posting']))
        if data.reconciliation_run_id:clauses.append(m.FinancialVerificationResult.reconciliation_run_id==data.reconciliation_run_id)
        if data.provider_id or data.transaction_id:
            ids=list(self.db.scalars(event_scope.limit(201)))
            if len(ids)>200:raise InvalidOperation('Narrow finding scope to at most 200 events')
            clauses.append(m.FinancialVerificationResult.financial_event_ids.has_any(array([str(v) for v in ids],type_=Text)))
        rows,cursor=self.page(m.FinancialVerificationResult,data,clauses,'findings:'+kind)
        results=[]
        for row in rows:
            check=self.check(row)
            events=self.rows(m.FinancialEvent,m.FinancialEvent.id.in_(check.financial_event_ids),limit=20)
            if kind=='authorization' and not any(e.event_type=='capture' for e in events):continue
            compared=[self.transaction(e) for e in events]
            auth=next((e.source_reference for e in compared if e.event_type=='authorization'),None)
            capture=next((e.source_reference for e in compared if e.event_type=='capture'),None)
            results.append(o.Finding(id=row.id,classification=row.code,severity=row.severity,status=row.status,
                reconciliation_run_id=row.reconciliation_run_id,related_transaction_ids=[e.id for e in events],
                expected_minor=check.expected_minor,observed_minor=check.observed_minor,difference_minor=check.difference_minor,
                currency=row.currency,rule_id=row.rule_id,rule_version=row.rule_version,detection_method='persisted_financial_rule',
                evidence=[o.EvidenceRef(kind='financial_check',id=row.id)],comparisons=compared,
                authorization_reference=auth,capture_reference=capture))
        return o.FindingPage(items=results,next_cursor=cursor)

    def payout_reconciliation(self,data):
        self.get(m.ReconciliationRun,data.reconciliation_run_id)
        for model,ids in [(m.SettlementBatch,data.settlement_ids),(m.Payout,data.payout_ids),(m.LedgerJournal,data.journal_ids)]:
            for identifier in ids:self.get(model,identifier)
        job=None
        if data.operation=='request':
            from app.financial_integrity.service import create_verification
            from app.financial_integrity.contracts import VerifyRequest,VerificationPolicy
            default=VerificationPolicy()
            registered=self.db.scalar(self.query(m.FinancialVerificationPolicy,m.FinancialVerificationPolicy.name==default.name,m.FinancialVerificationPolicy.version==default.version).limit(1))
            policy=VerificationPolicy.model_validate(registered.definition) if registered else default
            job=create_verification(self.db,self.ctx,VerifyRequest(request_key=data.request_key,
                reconciliation_run_id=data.reconciliation_run_id,settlement_ids=data.settlement_ids,
                payout_ids=data.payout_ids,journal_ids=data.journal_ids,policy=policy),scope='payout')
        elif data.verification_run_id:
            job=self.get(m.FinancialVerificationRun,data.verification_run_id)
            if job.reconciliation_run_id!=data.reconciliation_run_id or job.scope not in ('payout','reconciliation'):raise InvalidOperation('Verification scope differs')
        elif data.operation=='inspect':
            job=self.db.scalar(self.query(m.FinancialVerificationRun,m.FinancialVerificationRun.reconciliation_run_id==data.reconciliation_run_id,
                m.FinancialVerificationRun.scope=='payout').order_by(m.FinancialVerificationRun.created_at.desc(),m.FinancialVerificationRun.id.desc()).limit(1))
        if data.operation=='inspect' and job is None:
            job=self.db.scalar(self.query(m.FinancialVerificationRun,m.FinancialVerificationRun.reconciliation_run_id==data.reconciliation_run_id,
                m.FinancialVerificationRun.scope=='reconciliation').order_by(m.FinancialVerificationRun.created_at.desc(),m.FinancialVerificationRun.id.desc()).limit(1))
        checks=self.rows(m.FinancialVerificationResult,m.FinancialVerificationResult.verification_run_id==job.id) if job else []
        settlement_ids=set(data.settlement_ids)|{c.settlement_id for c in checks if c.settlement_id}
        payout_ids=set(data.payout_ids)|{c.payout_id for c in checks if c.payout_id}
        settlements=self.rows(m.SettlementBatch,m.SettlementBatch.id.in_(settlement_ids))
        payouts=self.rows(m.Payout,m.Payout.id.in_(payout_ids))
        # Financial numbers come from source fields and persisted engine checks, never an MCP sum/diff.
        return o.PayoutResult(operation=data.operation,reconciliation_run_id=data.reconciliation_run_id,job_id=job.id if job else None,
            status=job.status if job else 'PREVIEW' if data.operation=='preview' else 'NOT_EVALUATED',
            verification_status=job.verification_status if job else 'NOT_VERIFIABLE',settlements=[self.settlement(s) for s in settlements],
            payouts=[self.payout(p) for p in payouts],checks=[self.check(c) for c in checks],
            evidence=[o.EvidenceRef(kind='financial_verification_run',id=job.id)] if job else [],
            limitations=['Ledger totals and variances are available per currency in persisted checks; no cross-currency aggregate is inferred.'])

    def health(self,data):
        clauses=[]
        if data.settlement_id:self.get(m.SettlementBatch,data.settlement_id);clauses.append(m.SettlementBatch.id==data.settlement_id)
        if data.provider_id:self.get(m.Provider,data.provider_id);clauses.append(m.SettlementBatch.provider_id==data.provider_id)
        if data.date:
            start=datetime.combine(data.date,datetime.min.time(),tzinfo=timezone.utc)
            clauses.extend([m.SettlementBatch.settlement_period_end>=start,m.SettlementBatch.settlement_period_end<start+timedelta(days=1)])
        settlements=self.rows(m.SettlementBatch,*clauses,limit=100)
        links=self.rows(m.SettlementEventAllocation,m.SettlementEventAllocation.settlement_batch_id.in_({s.id for s in settlements}),limit=200)
        event_ids={l.financial_event_id for l in links};dims=self.dimensions(event_ids)
        result_clauses=[m.ReconciliationResult.financial_event_id.in_(event_ids)]
        run_ids=select(m.RunInputEvent.reconciliation_run_id).where(m.RunInputEvent.tenant_id==self.ctx.tenant_id,m.RunInputEvent.financial_event_id.in_(event_ids))
        issue_clauses=[m.Discrepancy.reconciliation_run_id.in_(run_ids),m.Discrepancy.status.in_(['open','investigating'])]
        payout_links=self.rows(m.PayoutAllocation,m.PayoutAllocation.settlement_batch_id.in_({s.id for s in settlements}),limit=100)
        payouts=self.rows(m.Payout,m.Payout.id.in_({p.payout_id for p in payout_links}),limit=100)
        health_checks=self.rows(m.FinancialVerificationResult,m.FinancialVerificationResult.settlement_id.in_({s.id for s in settlements}),limit=100)
        grouped=self.db.execute(select(m.SettlementBatch.currency,m.SettlementBatch.currency_exponent,func.sum(m.SettlementBatch.net_amount_minor)).where(m.SettlementBatch.tenant_id==self.ctx.tenant_id,*clauses).group_by(m.SettlementBatch.currency,m.SettlementBatch.currency_exponent)).all()
        if len({c for c,e,v in grouped})!=len(grouped):raise InvalidOperation('Mixed source currency precision; narrow settlement scope')
        classes={}
        for dim in dims:classes[dim.financial_event_id]=dim.classification
        counts={classification:list(classes.values()).count(classification) for classification in set(classes.values())}
        return o.Health(settlements=[self.settlement(s) for s in settlements],payouts=[self.payout(p) for p in payouts],
            integrity_checks=[self.check(c) for c in health_checks],
            unmatched_transactions=self.count(m.ReconciliationResult,*result_clauses,m.ReconciliationResult.classification=='unmatched'),
            open_discrepancies=self.count(m.Discrepancy,*issue_clauses),
            settlement_delays=self.count(m.Discrepancy,*issue_clauses,m.Discrepancy.category=='delayed_settlement'),
            integrity_failures=self.count(m.FinancialVerificationResult,m.FinancialVerificationResult.settlement_id.in_({s.id for s in settlements}),m.FinancialVerificationResult.status=='FAILED'),
            anomaly_count=self.count(m.Anomaly,m.Anomaly.related_ids.has_any(array([str(v) for v in event_ids|{s.id for s in settlements}],type_=Text))),
            trust_dimensions=dims,trust_classifications=counts,totals_by_currency={currency:int(amount) for currency,exponent,amount in grouped},
            scope_record_count=self.count(m.SettlementBatch,*clauses),
            pending_ingestion=self.count(m.IngestionJob,m.IngestionJob.status.in_(['persisted','queued','processing','retry_pending']),
                *([m.IngestionJob.provider_id==data.provider_id] if data.provider_id else [])),
            limitations=['Counts of reconciliation/check occurrences include recorded run history; individual trust dimensions are never averaged.',
                'Settlement coverage follows stored source allocations; missing links remain unavailable.',
                'Pending ingestion is tenant/provider operational context, not allocated to a settlement date.']+(['Bounded evidence sections truncated: '+','.join(sorted(self.truncated))] if self.truncated else []))

    def investigate(self,data):
        row=self.get(m.Discrepancy,data.discrepancy_id);finding=self.discrepancy(row)
        if data.scope=='summary':
            return o.Investigation(discrepancy=finding,transactions=[],settlements=[],payouts=[],checks=[],
                trust_dimensions=[],anomaly_findings=[],known_facts=['A persisted discrepancy exists in the authorized tenant scope.'],
                missing_evidence=[],limitations=['Summary scope omits detailed source context; completeness has not been assessed.'],
                next_steps=['Request evidence scope to inspect linked transactions and verification checks.'],
                evidence=[o.EvidenceRef(kind='discrepancy',id=row.id),o.EvidenceRef(kind='reconciliation_run',id=row.reconciliation_run_id)])
        sources=self.rows(m.FinancialDiscrepancyEvidence,m.FinancialDiscrepancyEvidence.discrepancy_id==row.id)
        checks=self.rows(m.FinancialVerificationResult,m.FinancialVerificationResult.id.in_({s.result_id for s in sources}))
        event_ids=set(finding.related_transaction_ids)|{v for c in checks for v in identifiers(c.financial_event_ids)}
        clauses=[m.FinancialEvent.id.in_(event_ids)]
        if data.start:clauses.append(m.FinancialEvent.occurred_at>=data.start)
        if data.end:clauses.append(m.FinancialEvent.occurred_at<data.end)
        events=self.rows(m.FinancialEvent,*clauses,limit=50)
        settlements=self.rows(m.SettlementBatch,m.SettlementBatch.id.in_({c.settlement_id for c in checks if c.settlement_id}))
        payouts=self.rows(m.Payout,m.Payout.id.in_({c.payout_id for c in checks if c.payout_id}))
        anomalies=self.rows(m.Anomaly,m.Anomaly.related_ids.has_any(array([str(v.id) for v in events],type_=Text)),limit=30)
        missing=[]
        if not checks:missing.append('No linked financial integrity checks.')
        if not events:missing.append('No explicitly linked canonical transactions in the selected range.')
        if not settlements:missing.append('No explicitly linked settlement source.')
        if not payouts:missing.append('No explicitly linked payout source.')
        return o.Investigation(discrepancy=finding,transactions=[self.transaction(e) for e in events],
            settlements=[self.settlement(s) for s in settlements],payouts=[self.payout(p) for p in payouts],
            checks=[self.check(c) for c in checks],trust_dimensions=self.dimensions({e.id for e in events}),
            anomaly_findings=[self.anomaly(a) for a in anomalies],known_facts=['Discrepancy and linked results are persisted backend observations.'],
            missing_evidence=missing,limitations=['No causal explanation is inferred; statistical findings are candidates, not confirmed financial failures.',
                'Caller time filters apply to linked transactions, not historical verification records.']+(['Some evidence sections reached their configured limit.'] if self.truncated else []),
            next_steps=['Inspect referenced source records under authorized access.','Obtain missing independent evidence before requesting another verification.'],
            evidence=[o.EvidenceRef(kind='discrepancy',id=row.id),o.EvidenceRef(kind='reconciliation_run',id=row.reconciliation_run_id)])

    def providers(self,data):
        rows,cursor=self.page(m.Provider,data,namespace='providers')
        result=[]
        for row in rows:
            connection=self.db.scalar(self.query(m.ProviderConnection,m.ProviderConnection.provider_id==row.id).limit(1))
            result.append(o.Provider(id=row.id,provider_type=row.provider_type,status=row.status,
                connection_status=connection.status if connection else None,environment=connection.environment if connection else None,
                last_successful_sync=connection.last_successful_sync if connection else None,last_sync_status=connection.last_sync_status if connection else None,
                capabilities=connection.capabilities if connection else []))
        return o.ProviderPage(items=result,next_cursor=cursor)

    def open_discrepancies(self,data):
        rows,cursor=self.page(m.Discrepancy,data,[m.Discrepancy.status.in_(['open','investigating'])],'open-discrepancies')
        return o.FindingPage(items=[self.discrepancy(r) for r in rows],next_cursor=cursor)

    def report(self,data):
        if data.operation=='retrieve':
            artifact=self.get(m.MCPReportArtifact,data.artifact_id)
            if artifact.reconciliation_run_id!=data.reconciliation_run_id:raise InvalidOperation('Artifact/run scope differs')
            if fingerprint(artifact.report)!=artifact.report_hash:raise InvalidOperation('Report evidence hash is inconsistent')
            return o.Report.model_validate(artifact.report).model_copy(update={'operation':'retrieve','artifact_id':artifact.id})
        self.get(m.ReconciliationRun,data.reconciliation_run_id)
        digest=fingerprint({'run_id':str(data.reconciliation_run_id),'report_schema':'evidence-report-v1'})
        if data.operation=='generate':
            from app.reconciliation.service import lock_tenant
            lock_tenant(self.db,self.ctx.tenant_id)
            old=self.db.scalar(self.query(m.MCPReportArtifact,m.MCPReportArtifact.request_key==data.request_key).limit(1))
            if old:
                if old.request_hash!=digest:raise InvalidOperation('Report request key has different scope')
                return o.Report.model_validate(old.report).model_copy(update={'artifact_id':old.id})
        summary=self.run_summary(data.reconciliation_run_id)
        run_ids=select(m.RunInputEvent.financial_event_id).where(m.RunInputEvent.tenant_id==self.ctx.tenant_id,
            m.RunInputEvent.reconciliation_run_id==data.reconciliation_run_id)
        source=self.query(m.FinancialEvent,m.FinancialEvent.id.in_(run_ids))
        periods=self.db.execute(select(func.min(m.FinancialEvent.occurred_at),func.max(m.FinancialEvent.occurred_at)).where(
            m.FinancialEvent.tenant_id==self.ctx.tenant_id,m.FinancialEvent.id.in_(run_ids))).one()
        providers=list(self.db.scalars(select(m.FinancialEvent.provider_id).where(m.FinancialEvent.tenant_id==self.ctx.tenant_id,m.FinancialEvent.id.in_(run_ids)).distinct().limit(101)))
        if len(providers)>100:raise InvalidOperation('Report provider coverage exceeds budget')
        counts=dict(self.db.execute(select(m.ReconciliationResult.classification,func.count()).where(m.ReconciliationResult.tenant_id==self.ctx.tenant_id,
            m.ReconciliationResult.reconciliation_run_id==data.reconciliation_run_id).group_by(m.ReconciliationResult.classification)).all())
        settlement_ids=select(m.SettlementEventAllocation.settlement_batch_id).where(m.SettlementEventAllocation.tenant_id==self.ctx.tenant_id,m.SettlementEventAllocation.financial_event_id.in_(run_ids)).distinct()
        totals=self.db.execute(select(m.SettlementBatch.currency,m.SettlementBatch.currency_exponent,func.sum(m.SettlementBatch.net_amount_minor)).where(m.SettlementBatch.tenant_id==self.ctx.tenant_id,m.SettlementBatch.id.in_(settlement_ids)).group_by(m.SettlementBatch.currency,m.SettlementBatch.currency_exponent)).all()
        if len({c for c,e,v in totals})!=len(totals):raise InvalidOperation('Mixed source currency precision; narrow report scope')
        checks=self.rows(m.FinancialVerificationResult,m.FinancialVerificationResult.reconciliation_run_id==data.reconciliation_run_id,limit=100)
        event_ids=list(self.db.scalars(run_ids.limit(201)))
        anomaly_summary={}
        if len(event_ids)<=200:
            anomaly_summary=dict(self.db.execute(select(m.Anomaly.severity,func.count()).where(m.Anomaly.tenant_id==self.ctx.tenant_id,
                m.Anomaly.related_ids.has_any(array([str(v) for v in event_ids],type_=Text))).group_by(m.Anomaly.severity)).all())
        limitations=['Matching counts are persisted classifications at run completion; later review history is available through transaction details.',
            'Settlement totals sum persisted net statement amounts within each currency; they are not a new financial verification.']
        if len(event_ids)>200:limitations.append('Anomaly scope exceeds 200 events; anomaly summary omitted rather than partially counted.')
        if self.truncated:limitations.append('Detailed evidence sections truncated: '+','.join(sorted(self.truncated)))
        result=o.Report(operation=data.operation,run=summary,provider_ids=providers,start=periods[0],end=periods[1],
            total_transactions=self.count(m.RunInputEvent,m.RunInputEvent.reconciliation_run_id==data.reconciliation_run_id),
            matched_transactions=counts.get('matched',0),unmatched_transactions=counts.get('unmatched',0),ambiguous_transactions=counts.get('ambiguous',0),
            settlement_totals_by_currency={c:int(v) for c,e,v in totals},integrity_checks=[self.check(c) for c in checks],
            anomaly_summary=anomaly_summary,open_discrepancies=self.count(m.Discrepancy,m.Discrepancy.reconciliation_run_id==data.reconciliation_run_id,m.Discrepancy.status.in_(['open','investigating'])),
            evidence=summary.evidence+[o.EvidenceRef(kind='financial_check',id=c.id) for c in checks],limitations=limitations)
        if data.operation=='generate':
            artifact=m.MCPReportArtifact(id=uuid4(),tenant_id=self.ctx.tenant_id,reconciliation_run_id=data.reconciliation_run_id,
                request_key=data.request_key,request_hash=digest,report=result.model_dump(mode='json'),report_hash=fingerprint(result.model_dump(mode='json')),actor_id=self.ctx.actor_id)
            self.db.add(artifact);self.db.flush();result=result.model_copy(update={'artifact_id':artifact.id})
        return result

    def resource_run(self,data):
        return self.run_summary(data.reconciliation_run_id)
