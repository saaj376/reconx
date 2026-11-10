"""Typed entity endpoints with a shared tenant-scoped persistence boundary."""

from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app import models as m
from app.api.access import development_context
from app.database.session import get_db
from app.schemas.common import Page
from app.schemas.tenant import TenantRead, TenantPatch
from app.schemas.provider import ProviderCreate, ProviderRead, ProviderPatch
from app.schemas.raw_event import RawEventCreate, RawEventRead
from app.schemas.financial_event import FinancialEventCreate, FinancialEventRead
from app.schemas.payment_reference import (
    CanonicalPaymentCreate,
    CanonicalPaymentRead,
    PaymentReferenceCreate,
    PaymentReferenceRead,
    EventPaymentReferenceCreate,
    EventPaymentReferenceRead,
)
from app.schemas.settlement import (
    SettlementCreate,
    SettlementRead,
    SettlementAllocationCreate,
    SettlementAllocationRead,
)
from app.schemas.payout import (
    PayoutCreate,
    PayoutRead,
    PayoutAllocationCreate,
    PayoutAllocationRead,
)
from app.schemas.ledger import LedgerJournalCreate, LedgerJournalRead, LedgerEntryRead
from app.schemas.match_group import MatchGroupCreate, MatchGroupRead
from app.schemas.discrepancy import DiscrepancyCreate, DiscrepancyRead, DiscrepancyPatch
from app.schemas.reconciliation_run import (
    ReconciliationRunCreate,
    ReconciliationRunRead,
)
from app.schemas.audit_event import AuditEventRead
from app.services.persistence import (
    Persistence,
    TenantContext,
    FILTERS,
    InvalidOperation,
)

router = APIRouter(tags=["development entity management"])


def register(path: str, model, read_schema, create_schema=None, patch_schema=None, *, read_routes=True):
    """Keep route schemas concrete while sharing identical pagination/transaction mechanics."""

    def list_records(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
        context: TenantContext = Depends(development_context),
        db: Session = Depends(get_db),
    ):
        allowed = FILTERS.get(model, set())
        filters = {}
        for key, value in request.query_params.items():
            if key in ("limit", "offset"):
                continue
            if key not in allowed:
                raise InvalidOperation(
                    "Unsupported filter; tenant selection is server configured"
                )
            column = model.__table__.c[key]
            try:
                filters[key] = UUID(value) if column.type.python_type is UUID else value
            except ValueError:
                raise InvalidOperation("Invalid identifier filter") from None
        items, total = Persistence(db, context).list(model, limit, offset, filters)
        return {
            "items": [read_schema.model_validate(item) for item in items],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def get_record(
        record_id: UUID,
        context: TenantContext = Depends(development_context),
        db: Session = Depends(get_db),
    ):
        return read_schema.model_validate(
            Persistence(db, context).get(model, record_id)
        )

    if read_routes:
        router.add_api_route(
            path,
            list_records,
            methods=["GET"],
            response_model=Page[read_schema],
            name=f"list_{model.__tablename__}",
        )
        router.add_api_route(
            path + "/{record_id}",
            get_record,
            methods=["GET"],
            response_model=read_schema,
            name=f"get_{model.__tablename__}",
        )
    if create_schema:

        def create_record(
            payload: create_schema,
            context: TenantContext = Depends(development_context),
            db: Session = Depends(get_db),
        ):
            row = Persistence(db, context).create(model, payload)
            result = read_schema.model_validate(row)
            db.commit()  # Includes deferred ledger constraints and audit events atomically.
            return result

        router.add_api_route(
            path,
            create_record,
            methods=["POST"],
            status_code=201,
            response_model=read_schema,
            name=f"create_{model.__tablename__}",
        )
    if patch_schema:

        def update_record(
            record_id: UUID,
            payload: patch_schema,
            context: TenantContext = Depends(development_context),
            db: Session = Depends(get_db),
        ):
            row = Persistence(db, context).update(model, record_id, payload)
            result = read_schema.model_validate(row)
            db.commit()
            return result

        router.add_api_route(
            path + "/{record_id}",
            update_record,
            methods=["PATCH"],
            response_model=read_schema,
            name=f"update_{model.__tablename__}",
        )


register("/tenants", m.Tenant, TenantRead, patch_schema=TenantPatch)
register("/providers", m.Provider, ProviderRead, ProviderCreate, ProviderPatch)
register("/raw-events", m.RawEvent, RawEventRead, RawEventCreate)
register(
    "/financial-events", m.FinancialEvent, FinancialEventRead, FinancialEventCreate
)
register(
    "/canonical-payments",
    m.CanonicalPayment,
    CanonicalPaymentRead,
    CanonicalPaymentCreate,
)
register(
    "/payment-references",
    m.PaymentReference,
    PaymentReferenceRead,
    PaymentReferenceCreate,
)
register(
    "/event-payment-references",
    m.EventPaymentReference,
    EventPaymentReferenceRead,
    EventPaymentReferenceCreate,
)
register("/settlements", m.SettlementBatch, SettlementRead, SettlementCreate)
register(
    "/settlement-allocations",
    m.SettlementEventAllocation,
    SettlementAllocationRead,
    SettlementAllocationCreate,
)
register("/payouts", m.Payout, PayoutRead, PayoutCreate)
register(
    "/payout-allocations",
    m.PayoutAllocation,
    PayoutAllocationRead,
    PayoutAllocationCreate,
)
register("/ledger", m.LedgerEntry, LedgerEntryRead)
# The write operation is an atomic journal; individual lines cannot be posted independently.
register("/ledger-journals", m.LedgerJournal, LedgerJournalRead, LedgerJournalCreate)
register("/match-groups", m.MatchGroup, MatchGroupRead, MatchGroupCreate, read_routes=False)
register(
    "/discrepancies",
    m.Discrepancy,
    DiscrepancyRead,
    DiscrepancyCreate,
    DiscrepancyPatch,
    read_routes=False,
)
register(
    "/reconciliation-runs",
    m.ReconciliationRun,
    ReconciliationRunRead,
    ReconciliationRunCreate,
)
register("/audit-events", m.AuditEvent, AuditEventRead)
