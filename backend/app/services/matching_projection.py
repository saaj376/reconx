"""Effective matching status projection shared by REST and evidence clients."""
from sqlalchemy import select
from app import models as m
from app.schemas.matching import ResultView

def result_view(db,row):
    allocations=db.scalars(select(m.MatchAllocation).where(m.MatchAllocation.tenant_id==row.tenant_id,
        m.MatchAllocation.reconciliation_run_id==row.reconciliation_run_id,
        (m.MatchAllocation.source_event_id==row.financial_event_id)|(m.MatchAllocation.target_event_id==row.financial_event_id))).all()
    used=sum(a.allocated_amount_minor for a in allocations)
    last_review=db.scalar(select(m.ReviewDecision).join(m.MatchCandidate,m.MatchCandidate.id==m.ReviewDecision.candidate_id).where(
        m.ReviewDecision.tenant_id==row.tenant_id,m.MatchCandidate.tenant_id==row.tenant_id,
        m.MatchCandidate.reconciliation_run_id==row.reconciliation_run_id,
        m.MatchCandidate.source_event_ids.contains([str(row.financial_event_id)])|m.MatchCandidate.target_event_ids.contains([str(row.financial_event_id)]))
        .order_by(m.ReviewDecision.created_at.desc(),m.ReviewDecision.id.desc()).limit(1))
    state=('matched' if used==row.eligible_minor else 'partially_matched') if used else row.classification
    if not used and last_review and last_review.action in ['reject','defer']:
        state='pending_review'
    data={key:getattr(row,key) for key in ResultView.model_fields if not key.startswith('effective_')}
    return ResultView(**data,effective_classification=state,effective_allocated_minor=used,effective_remaining_minor=row.eligible_minor-used)

