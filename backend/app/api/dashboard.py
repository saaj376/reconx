"""Read-only dashboard projections. Domain decisions remain in their engines."""

from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from app import models as m
from app.api.access import development_context
from app.database.session import get_db
from app.services.persistence import TenantContext

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/overview")
def overview(
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)
):
    # These are observations, not authoritative engine classifications.
    tenant = db.get(m.Tenant, ctx.tenant_id)

    def count(model):
        return db.scalar(
            select(func.count())
            .select_from(model)
            .where(model.tenant_id == ctx.tenant_id)
        )

    event = m.FinancialEvent
    groups = db.execute(
        select(
            event.currency,
            event.currency_exponent,
            event.event_type,
            func.count(),
            func.sum(event.amount_minor),
            func.count(event.amount_minor),
        )
        .where(event.tenant_id == ctx.tenant_id)
        .group_by(event.currency, event.currency_exponent, event.event_type)
        .order_by(event.currency, event.currency_exponent, event.event_type)
    ).all()
    as_of = datetime.now(timezone.utc)
    day = func.date_trunc("day", func.timezone("UTC", event.occurred_at))
    daily = db.execute(
        select(day, func.count())
        .where(
            event.tenant_id == ctx.tenant_id,
            event.occurred_at >= as_of - timedelta(days=30),
        )
        .group_by(day)
        .order_by(day)
    ).all()
    latest = db.scalar(
        select(func.max(event.ingested_at)).where(event.tenant_id == ctx.tenant_id)
    )
    incomplete = db.scalar(
        select(func.count())
        .select_from(event)
        .where(
            event.tenant_id == ctx.tenant_id,
            (event.amount_minor.is_(None)) | (event.currency_exponent.is_(None)),
        )
    )
    return {
        "tenant": {"id": str(ctx.tenant_id), "name": tenant.display_name},
        "actor": ctx.actor_id,
        "as_of": as_of.isoformat(),
        "timezone": "UTC",
        "last_ingestion": latest.isoformat() if latest else None,
        "counts": {
            name: count(model)
            for name, model in [
                ("events", event),
                ("providers", m.Provider),
                ("reconciliation_runs", m.ReconciliationRun),
                ("settlements", m.SettlementBatch),
                ("payouts", m.Payout),
                ("discrepancies", m.Discrepancy),
            ]
        },
        "amounts": [
            {
                "currency": c,
                "exponent": e,
                "event_type": t,
                "records": n,
                "missing_amount_records": n - known,
                "observed_minor": str(total)
                if total is not None and e is not None and known == n
                else None,
            }
            for c, e, t, n, total, known in groups
        ],
        "activity": [{"date": d.isoformat(), "records": n} for d, n in daily],
        "coverage": {
            "missing_precision_records": incomplete,
            "provider_completeness": "unknown",
            "limitations": [
                "Observed lifecycle amounts are not revenue or settled funds.",
                "Provider reporting coverage must be verified independently.",
                "Counts do not imply reconciliation, financial verification or trust approval.",
            ],
        },
    }


@router.get("/search")
def search(
    q: str,
    ctx: TenantContext = Depends(development_context),
    db: Session = Depends(get_db),
):
    from uuid import UUID
    from fastapi import HTTPException
    from sqlalchemy import or_

    if not 3 <= len(q) <= 100:
        raise HTTPException(
            422, "Provide an exact reference or canonical UUID (3–100 characters)"
        )
    event = m.FinancialEvent
    clauses = [event.source_reference == q]
    try:
        identifier = UUID(q)
        clauses.extend(
            [event.id == identifier, event.canonical_payment_id == identifier]
        )
    except ValueError:
        pass
    rows = db.scalars(
        select(event)
        .where(event.tenant_id == ctx.tenant_id, or_(*clauses))
        .order_by(event.occurred_at.desc(), event.id)
        .limit(10)
    ).all()
    return {
        "items": [
            {
                "id": str(row.id),
                "reference": row.source_reference,
                "type": row.event_type,
            }
            for row in rows
        ],
        "coverage": "Exact reference / UUID search; at most ten lifecycle events",
    }


@router.get("/operations")
def operations(
    ctx: TenantContext = Depends(development_context), db: Session = Depends(get_db)
):
    as_of = datetime.now(timezone.utc)

    def statuses(model):
        return dict(
            db.execute(
                select(model.status, func.count())
                .where(model.tenant_id == ctx.tenant_id)
                .group_by(model.status)
            ).all()
        )

    calls = list(
        db.scalars(
            select(m.InvestigationCall)
            .where(
                m.InvestigationCall.tenant_id == ctx.tenant_id,
                m.InvestigationCall.created_at >= as_of - timedelta(hours=24),
            )
            .order_by(m.InvestigationCall.created_at.desc())
            .limit(1001)
        )
    )
    complete = len(calls) <= 1000
    calls = calls[:1000]
    cache = {
        state: sum(c.usage.get("static_cache_status") == state for c in calls)
        for state in ("hit", "miss", "unavailable")
    }
    return {
        "as_of": as_of.isoformat(),
        "timezone": "UTC",
        "jobs": {
            "ingestion": statuses(m.IngestionJob),
            "provider_sync": statuses(m.ProviderSync),
            "reconciliation": statuses(m.ReconciliationExecution),
            "integrity": statuses(m.FinancialVerificationRun),
            "assessment": statuses(m.AssessmentJob),
            "investigation": statuses(m.Investigation),
        },
        "ai_24h": {
            "sampled_calls": len(calls),
            "complete": complete,
            "input_tokens": sum(c.usage.get("input_tokens", 0) for c in calls),
            "output_tokens": sum(c.usage.get("output_tokens", 0) for c in calls),
            "cached_input_tokens": sum(
                c.usage.get("cached_input_tokens", 0) for c in calls
            ),
            "static_template_cache": cache,
            "failed_calls": sum(c.status == "FAILED" for c in calls),
        },
        "alerts": {
            "delivery_configured": False,
            "limitations": [
                "Counts are tenant-scoped observations; alert delivery and production thresholds require operator configuration."
            ],
        },
    }
