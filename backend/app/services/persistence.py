"""Tenant-scoped persistence only. Callers own the transaction and must commit or roll back.

No matching, ingestion, normalization, or settlement computation occurs here.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Any, TypeVar
from uuid import UUID
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from app import models as m
from app.database.base import Base
from app.schemas.tenant import TenantCreate
from app.schemas.audit_event import AuditEventCreate


@dataclass(frozen=True)
class TenantContext:
    """Trusted context constructed by an operator or server-side access dependency."""

    tenant_id: UUID
    actor_id: str


class RecordNotFound(Exception):
    """A record is absent from the trusted tenant's scope."""


class InvalidOperation(Exception):
    """Persistence operation violates a public domain contract."""


T = TypeVar("T", bound=Base)


def set_actor(db: Session, actor: str) -> None:
    db.execute(
        text("SELECT set_config('reconx.actor_id', :actor, true)"), {"actor": actor}
    )


def provision_tenant(db: Session, data: TenantCreate, actor_id: str) -> m.Tenant:
    """Operator-only provisioning; never called from a public tenant creation endpoint."""
    set_actor(db, actor_id)
    tenant = m.Tenant(**data.model_dump())
    db.add(tenant)
    db.flush()
    return tenant


class Persistence:
    """Explicit tenant predicates on every read and server-assigned tenant on every write."""

    def __init__(self, db: Session, context: TenantContext):
        self.db = db
        self.context = context

    def _scope(self, model: type[T]):
        column = model.id if model is m.Tenant else model.tenant_id
        return column == self.context.tenant_id

    def get(self, model: type[T], record_id: UUID) -> T:
        row = self.db.scalar(
            select(model).where(self._scope(model), model.id == record_id)
        )
        if row is None:
            raise RecordNotFound()
        return row

    def list(
        self,
        model: type[T],
        limit: int = 50,
        offset: int = 0,
        filters: dict[str, Any] | None = None,
    ) -> tuple[list[T], int]:
        if not 1 <= limit <= 100 or offset < 0:
            raise InvalidOperation("Invalid pagination")
        clauses = [self._scope(model)]
        # Callers may only supply registered columns, never tenant or actor scope.
        for key, value in (filters or {}).items():
            if key not in FILTERS.get(model, set()):
                raise InvalidOperation("Unsupported filter")
            clauses.append(getattr(model, key) == value)
        total = (
            self.db.scalar(select(func.count()).select_from(model).where(*clauses)) or 0
        )
        rows = list(
            self.db.scalars(
                select(model)
                .where(*clauses)
                .order_by(model.created_at, model.id)
                .limit(limit)
                .offset(offset)
            )
        )
        return rows, total

    def create(self, model: type[T], data: BaseModel) -> T:
        if model in (
            m.Tenant,
            m.AuditEvent,
            m.LedgerEntry,
            m.RunInputEvent,
            m.MatchGroupEvent,
        ):
            raise InvalidOperation("Use the dedicated atomic persistence operation")
        set_actor(self.db, self.context.actor_id)
        values = data.model_dump()
        if "tenant_id" in values or "actor_id" in values or "id" in values:
            raise InvalidOperation("Identity is server assigned")
        values["tenant_id"] = self.context.tenant_id
        lines = values.pop("entries", None)
        inputs = values.pop("input_event_ids", None)
        members = values.pop("members", None)
        if model is m.RawEvent:
            body = values.get("original_body")
            try:
                if body is not None:
                    if json.loads(body) != values["payload"]:
                        raise InvalidOperation("Original body and payload disagree")
                    material = body
                    values["hash_method"] = "wire_utf8_sha256"
                else:
                    material = json.dumps(
                        values["payload"],
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                    values["hash_method"] = "canonical_json_sha256"
            except (ValueError, TypeError):
                raise InvalidOperation(
                    "Payload must contain valid JSON values"
                ) from None
            values["payload_hash"] = sha256(material.encode("utf-8")).hexdigest()
        row = model(**values)
        self.db.add(row)
        self.db.flush()
        if model is m.LedgerJournal:
            for entry in lines or []:
                self.db.add(
                    m.LedgerEntry(
                        **entry,
                        tenant_id=self.context.tenant_id,
                        journal_id=row.id,
                        transaction_reference=row.transaction_reference,
                        currency=row.currency,
                        currency_exponent=row.currency_exponent,
                    )
                )
        elif model is m.ReconciliationRun:
            for event_id in inputs or []:
                self.db.add(
                    m.RunInputEvent(
                        tenant_id=self.context.tenant_id,
                        reconciliation_run_id=row.id,
                        financial_event_id=event_id,
                    )
                )
        elif model is m.MatchGroup:
            run = self.get(m.ReconciliationRun, row.reconciliation_run_id)
            if row.matching_policy_version != run.policy_version:
                raise InvalidOperation("Match and run policy versions must agree")
            for member in members or []:
                self.db.add(
                    m.MatchGroupEvent(
                        **member,
                        tenant_id=self.context.tenant_id,
                        match_group_id=row.id,
                        reconciliation_run_id=row.reconciliation_run_id,
                    )
                )
        self.db.flush()
        return row

    def update(self, model: type[T], record_id: UUID, data: BaseModel) -> T:
        allowed = {
            m.Tenant: {"display_name", "status"},
            m.Provider: {"status"},
            m.Discrepancy: {"status", "assigned_to"},
        }
        values = data.model_dump(exclude_unset=True)
        if model not in allowed or not set(values).issubset(allowed[model]):
            raise InvalidOperation("Historical financial records cannot be updated")
        row = self.get(model, record_id)
        set_actor(self.db, self.context.actor_id)
        for key, value in values.items():
            if value is None and key != "assigned_to":
                raise InvalidOperation("Required fields cannot be null")
            setattr(row, key, value)
        if model is m.Discrepancy:
            row.resolved_at = (
                datetime.now(timezone.utc)
                if row.status in ("resolved", "dismissed")
                else None
            )
        self.db.flush()
        return row

    def append_audit(self, data: AuditEventCreate) -> m.AuditEvent:
        """Append an internal service audit record; no public audit-write API exists."""
        set_actor(self.db, self.context.actor_id)
        values = data.model_dump()
        metadata = values.pop("metadata")
        row = m.AuditEvent(
            **values,
            tenant_id=self.context.tenant_id,
            actor_id=self.context.actor_id,
            actor_type="service",
            event_metadata=metadata,
        )
        self.db.add(row)
        self.db.flush()
        return row

    def residual(self, model: type[T], record_id: UUID) -> int:
        """Unallocated native-currency magnitude; never mixes currencies or rounds values."""
        row = self.get(model, record_id)
        if model is m.Payout:
            column, capacity = m.PayoutAllocation.payout_id, row.amount_minor
        elif model is m.SettlementBatch:
            column, capacity = (
                m.PayoutAllocation.settlement_batch_id,
                row.net_amount_minor,
            )
        else:
            raise InvalidOperation("Residual is supported for payouts and settlements")
        used = self.db.scalar(
            select(
                func.coalesce(func.sum(m.PayoutAllocation.allocated_amount_minor), 0)
            ).where(
                m.PayoutAllocation.tenant_id == self.context.tenant_id,
                column == record_id,
            )
        )
        return capacity - int(used)


FILTERS = {
    m.Provider: {"name"},
    m.RawEvent: {"provider_id", "provider_event_id", "payload_hash"},
    m.FinancialEvent: {
        "provider_id",
        "raw_event_id",
        "canonical_payment_id",
        "event_type",
    },
    m.PaymentReference: {"provider_id", "canonical_payment_id", "provider_reference"},
    m.EventPaymentReference: {"financial_event_id", "payment_reference_id"},
    m.SettlementBatch: {"provider_id", "external_batch_reference"},
    m.SettlementEventAllocation: {"settlement_batch_id", "financial_event_id"},
    m.Payout: {"provider_id", "external_payout_reference"},
    m.PayoutAllocation: {"payout_id", "settlement_batch_id"},
    m.LedgerEntry: {"journal_id", "account_reference", "transaction_reference"},
    m.LedgerJournal: {"transaction_reference"},
    m.MatchGroup: {"reconciliation_run_id", "match_status"},
    m.Discrepancy: {"reconciliation_run_id", "match_group_id", "status"},
    m.ReconciliationRun: {"run_reference", "status"},
    m.AuditEvent: {"target_id", "financial_event_id", "target_type"},
}
