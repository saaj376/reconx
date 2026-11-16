"""Bounded tenant-scoped evidence projections shared by REST and MCP. No financial algorithms."""
import base64
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from hmac import compare_digest, new
import json
import re
from uuid import UUID
from sqlalchemy import select, or_, func, Text
from sqlalchemy.dialects.postgresql import array
from app import models as m
from app.services.persistence import Persistence, InvalidOperation
from app.mcp_server.schemas import outputs as o


def safe_reference(value):
    return value if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_:./-]{1,255}',value) else None


def identifiers(values):
    result=[]
    for value in values if isinstance(values,list) else []:
        try:result.append(UUID(str(value)))
        except (ValueError,TypeError):pass
    return result[:200]


def minor(value,unit='minor'):
    if value is None or unit!='minor':return None
    value=Decimal(value)
    return int(value) if value.is_finite() and value==value.to_integral_value() else None


class Evidence:
    def __init__(self,db,context,*,cursor_key:bytes,as_of=None):
        self.db,self.ctx,self.key=db,context,cursor_key
        self.as_of=as_of or datetime.now(timezone.utc)
        self.persistence=Persistence(db,context)
        self.truncated=set()

    def get(self,model,identifier):return self.persistence.get(model,identifier)

    def query(self,model,*clauses):
        return select(model).where(model.tenant_id==self.ctx.tenant_id,*clauses)

    def rows(self,model,*clauses,limit=100,section=None):
        rows=list(self.db.scalars(self.query(model,*clauses).order_by(model.created_at,model.id).limit(limit+1)))
        if len(rows)>limit:self.truncated.add(section or model.__tablename__)
        return rows[:limit]

    def count(self,model,*clauses):
        return self.db.scalar(select(func.count()).select_from(model).where(model.tenant_id==self.ctx.tenant_id,*clauses)) or 0

    def page(self,model,data,clauses=(),namespace=''):
        material=data.model_dump(mode='json',exclude={'cursor','page_size'})
        scope=sha256(json.dumps([str(self.ctx.tenant_id),namespace,material],sort_keys=True).encode()).hexdigest()
        last=None;as_of=self.as_of
        if data.cursor:
            try:
                raw,sig=data.cursor.split('.')
                if not compare_digest(new(self.key,raw.encode(),'sha256').hexdigest(),sig):raise ValueError()
                token=json.loads(base64.urlsafe_b64decode(raw+'='*(-len(raw)%4)))
                if token['scope']!=scope:raise ValueError()
                last=UUID(token['id']);as_of=datetime.fromisoformat(token['as_of'])
                if as_of.tzinfo is None or as_of>self.as_of:raise ValueError()
            except (ValueError,KeyError,TypeError,UnicodeError):raise InvalidOperation('Invalid or incompatible pagination cursor') from None
        stmt=self.query(model,*clauses,model.created_at<=as_of)
        if last:stmt=stmt.where(model.id>last)
        rows=list(self.db.scalars(stmt.order_by(model.id).limit(data.page_size+1)))
        more=len(rows)>data.page_size;rows=rows[:data.page_size];cursor=None
        if more and rows:
            token={'id':str(rows[-1].id),'as_of':as_of.isoformat(),'scope':scope}
            raw=base64.urlsafe_b64encode(json.dumps(token,separators=(',',':')).encode()).decode().rstrip('=')
            cursor=raw+'.'+new(self.key,raw.encode(),'sha256').hexdigest()
        return rows,cursor

    def transaction(self,row):
        attempt=self.db.scalar(self.query(m.NormalizationAttempt,m.NormalizationAttempt.canonical_event_id==row.id)
            .order_by(m.NormalizationAttempt.attempt_number.desc()).limit(1))
        references=(attempt.output or {}).get('identifiers',{}) if attempt else {}
        references={k:v for k,v in references.items() if k in ('provider_transaction_id','provider_event_id','payment_reference','parent_transaction_reference','settlement_batch_reference','payout_reference','internal_ledger_reference','merchant_order_id') and safe_reference(v)}
        result=self.db.scalar(self.query(m.ReconciliationResult,m.ReconciliationResult.financial_event_id==row.id)
            .order_by(m.ReconciliationResult.created_at.desc(),m.ReconciliationResult.id.desc()).limit(1))
        # Reuse the REST projection so later reviewed allocations have identical effective status.
        if result:
            from app.services.matching_projection import result_view
            state=result_view(self.db,result).effective_classification
        else:state=None
        return o.Transaction(transaction_id=row.id,event_type=row.event_type,provider_id=row.provider_id,
            amount_minor=row.amount_minor,currency=row.currency,currency_exponent=row.currency_exponent,
            transaction_status=row.lifecycle_status,event_timestamp=row.occurred_at,source_record_id=row.raw_event_id,
            source_reference=safe_reference(row.source_reference),related_references=references,
            reconciliation_status=state,reconciliation_run_id=result.reconciliation_run_id if result else None)

    def get_transactions(self,data):
        clauses=[]
        if data.provider_id:self.get(m.Provider,data.provider_id);clauses.append(m.FinancialEvent.provider_id==data.provider_id)
        if data.transaction_id:self.get(m.FinancialEvent,data.transaction_id);clauses.append(m.FinancialEvent.id==data.transaction_id)
        for attr,value,op in [('occurred_at',data.start,'ge'),('occurred_at',data.end,'lt'),
            ('lifecycle_status',data.transaction_status,'eq'),('currency',data.currency,'eq'),
            ('amount_minor',data.minimum_minor,'ge'),('amount_minor',data.maximum_minor,'le')]:
            if value is not None:clauses.append(getattr(getattr(m.FinancialEvent,attr),'__'+op+'__')(value))
        if data.payment_reference:
            raw_matches=select(m.NormalizationAttempt.canonical_event_id).where(m.NormalizationAttempt.tenant_id==self.ctx.tenant_id,
                m.NormalizationAttempt.output['identifiers']['payment_reference'].astext==data.payment_reference)
            linked=select(m.EventPaymentReference.financial_event_id).join(m.PaymentReference,
                (m.PaymentReference.id==m.EventPaymentReference.payment_reference_id)&(m.PaymentReference.tenant_id==m.EventPaymentReference.tenant_id)).where(
                    m.PaymentReference.tenant_id==self.ctx.tenant_id,m.PaymentReference.provider_reference==data.payment_reference)
            clauses.append(or_(m.FinancialEvent.id.in_(raw_matches),m.FinancialEvent.id.in_(linked)))
        rows,cursor=self.page(m.FinancialEvent,data,clauses,'transactions')
        return o.TransactionPage(items=[self.transaction(r) for r in rows],next_cursor=cursor)

    def check(self,row):
        # Persisted Stage 6 values are already minor-unit calculations. Never recompute a variance.
        return o.Check(id=row.id,verification_run_id=row.verification_run_id,reconciliation_run_id=row.reconciliation_run_id,
            rule_id=row.rule_id,rule_version=row.rule_version,code=row.code,status=row.status,
            expected_minor=minor(row.expected_amount,row.amount_unit),observed_minor=minor(row.observed_amount,row.amount_unit),
            difference_minor=minor(row.difference,row.amount_unit),currency=row.currency,currency_exponent=row.currency_exponent,
            financial_event_ids=identifiers(row.financial_event_ids),settlement_id=row.settlement_id,payout_id=row.payout_id,journal_id=row.journal_id)

    def discrepancy(self,row):
        checks=self.rows(m.FinancialDiscrepancyEvidence,m.FinancialDiscrepancyEvidence.discrepancy_id==row.id,limit=20)
        candidate_ids=identifiers(row.evidence.get('source_event_ids',[])+row.evidence.get('target_event_ids',[]))
        ids=list(self.db.scalars(select(m.FinancialEvent.id).where(m.FinancialEvent.tenant_id==self.ctx.tenant_id,m.FinancialEvent.id.in_(candidate_ids)).limit(100)))
        return o.Finding(id=row.id,classification=row.discrepancy_type or row.category,severity=row.severity,status=row.status,
            reconciliation_run_id=row.reconciliation_run_id,related_transaction_ids=ids,
            difference_minor=row.amount_delta_minor,currency=row.currency,rule_id=row.rule_id,rule_version=row.rule_version,
            detection_method='persisted_discrepancy',evidence=[o.EvidenceRef(kind='financial_check',id=c.result_id) for c in checks])

    def anomaly(self,row):
        known=list(self.db.scalars(select(m.FinancialEvent.id).where(m.FinancialEvent.tenant_id==self.ctx.tenant_id,
            m.FinancialEvent.id.in_(identifiers(row.related_ids))).limit(100)))
        evidence=self.rows(m.AnomalyEvidence,m.AnomalyEvidence.anomaly_id==row.id,limit=20)
        return o.Finding(id=row.id,classification=row.category,severity=row.severity,status=row.status,
            related_transaction_ids=known,rule_id=row.rule_id,rule_version=row.rule_version,detection_method=row.method,
            evidence=[o.EvidenceRef(kind='anomaly_evidence',id=e.id) for e in evidence],
            indicators=['PERSISTED_CANDIDATE_NOT_A_FINANCIAL_DECISION'])

    def settlement(self,row):
        return o.Settlement(id=row.id,provider_id=row.provider_id,currency=row.currency,currency_exponent=row.currency_exponent,
            gross_minor=row.gross_amount_minor,fees_minor=row.fee_amount_minor,refunds_minor=row.refund_amount_minor,
            adjustments_minor=row.adjustment_amount_minor,reserves_minor=row.reserve_amount_minor,net_minor=row.net_amount_minor,
            status=row.status,source_record_id=row.raw_event_id)

    def payout(self,row):
        return o.Payout(id=row.id,currency=row.currency,amount_minor=row.amount_minor,status=row.status,source_record_id=row.raw_event_id)

    def dimensions(self,event_ids):
        if len(event_ids)>100:self.truncated.add('trust_evaluations')
        evaluations=list(self.db.scalars(self.query(m.TrustEvaluation,m.TrustEvaluation.financial_event_id.in_(event_ids))
            .distinct(m.TrustEvaluation.financial_event_id).order_by(m.TrustEvaluation.financial_event_id,
                m.TrustEvaluation.evaluated_at.desc(),m.TrustEvaluation.id.desc()).limit(100)))
        latest={r.financial_event_id:r for r in evaluations}
        by_id={e.id:e for e in latest.values()}
        dims=self.rows(m.TrustDimensionResult,m.TrustDimensionResult.evaluation_id.in_(by_id),limit=500)
        return [o.Dimension(evaluation_id=r.evaluation_id,financial_event_id=by_id[r.evaluation_id].financial_event_id,
            classification=by_id[r.evaluation_id].classification,dimension=r.dimension,score=r.score,status=r.status) for r in dims]

    def detail(self,data):
        row=self.get(m.FinancialEvent,data.transaction_id)
        lifecycle=[]
        if row.canonical_payment_id:
            lifecycle=self.rows(m.FinancialEvent,m.FinancialEvent.canonical_payment_id==row.canonical_payment_id,limit=50)
        elif row.parent_event_id:
            parent=self.get(m.FinancialEvent,row.parent_event_id)
            lifecycle=self.rows(m.FinancialEvent,or_(m.FinancialEvent.id==parent.id,m.FinancialEvent.parent_event_id==parent.id),limit=50)
        else:
            # Only explicitly stored typed links are used; never match lifecycle by amount.
            attempt=self.db.scalar(self.query(m.NormalizationAttempt,m.NormalizationAttempt.canonical_event_id==row.id).limit(1))
            refs=(attempt.output or {}).get('identifiers',{}) if attempt else {}
            resource=refs.get('provider_transaction_id')
            if resource:
                raw_ids=select(m.NormalizationAttempt.raw_event_id).where(m.NormalizationAttempt.tenant_id==self.ctx.tenant_id,
                    m.NormalizationAttempt.provider_id==row.provider_id,or_(
                        m.NormalizationAttempt.output['identifiers']['parent_transaction_reference'].astext==resource,
                        m.NormalizationAttempt.output['identifiers']['provider_transaction_id'].astext==refs.get('parent_transaction_reference')))
                lifecycle=self.rows(m.FinancialEvent,m.FinancialEvent.provider_id==row.provider_id,m.FinancialEvent.raw_event_id.in_(raw_ids),limit=50)
        ids={row.id,*[e.id for e in lifecycle]}
        links=self.rows(m.SettlementEventAllocation,m.SettlementEventAllocation.financial_event_id.in_(ids),limit=100)
        settlements=self.rows(m.SettlementBatch,m.SettlementBatch.id.in_({l.settlement_batch_id for l in links}))
        payout_links=self.rows(m.PayoutAllocation,m.PayoutAllocation.settlement_batch_id.in_({s.id for s in settlements}))
        payouts=self.rows(m.Payout,m.Payout.id.in_({p.payout_id for p in payout_links}))
        groups=self.rows(m.MatchGroupEvent,m.MatchGroupEvent.financial_event_id.in_(ids))
        checks=self.rows(m.FinancialVerificationResult,m.FinancialVerificationResult.financial_event_ids.has_any(array([str(i) for i in ids],type_=Text)),limit=100)
        anomalies=self.rows(m.Anomaly,m.Anomaly.related_ids.has_any(array([str(i) for i in ids],type_=Text)),limit=50)
        return o.Detail(transaction=self.transaction(row),lifecycle=[self.transaction(e) for e in lifecycle if e.id!=row.id],
            settlements=[self.settlement(s) for s in settlements],payouts=[self.payout(p) for p in payouts],
            match_group_ids=sorted({g.match_group_id for g in groups}),checks=[self.check(c) for c in checks],
            findings=[self.anomaly(a) for a in anomalies],trust_dimensions=self.dimensions(ids),
            evidence=[o.EvidenceRef(kind='raw_event',id=row.raw_event_id)]+[o.EvidenceRef(kind='financial_event',id=i) for i in sorted(ids)],
            truncated_sections=sorted(self.truncated))
