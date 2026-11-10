"""A verified matching relationship is never implicitly a financially verified run."""
from sqlalchemy import select
from sqlalchemy.orm import object_session

def latest_financial_status(instance):
    from app.models.integrity import FinancialVerificationRun
    db=object_session(instance)
    if db is None: return 'PENDING'
    row=db.scalar(select(FinancialVerificationRun).where(FinancialVerificationRun.tenant_id==instance.tenant_id,
        FinancialVerificationRun.reconciliation_run_id==instance.reconciliation_run_id,FinancialVerificationRun.scope=='reconciliation')
        .order_by(FinancialVerificationRun.created_at.desc(),FinancialVerificationRun.id.desc()).limit(1))
    return row.verification_status if row and row.status=='completed' else 'PENDING' if not row or row.status=='queued' else 'NOT_VERIFIABLE'
