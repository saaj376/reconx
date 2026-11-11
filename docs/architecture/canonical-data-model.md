# ReconX canonical financial data model — Stage 2

This is the implemented PostgreSQL architecture. Stage 2 adds persistence and explicit relationships; it does not ingest, normalize, match, detect anomalies, compute settlements, execute reconciliations, or investigate with AI.

## Entity and schema overview

All 19 entities use UUID primary keys, created timestamps, and explicit foreign keys. Timestamps are timezone-aware. Every tenant-owned row requires a tenant UUID; only two defined system lifecycle audit actions may omit it. Deletions are RESTRICT rather than cascading away evidence.

| Table | Responsibility and identity |
| --- | --- |
| tenants | Organization boundary; globally unique lowercase slug, display name, settings and administrative status |
| providers | Tenant-owned versioned source definition; unique `(tenant, lowercase name, configuration_version)`; no credential/configuration blob |
| raw_events | Immutable JSONB payload, optional exact UTF-8 wire body, SHA-256 digest and ingestion provenance; external event IDs unique per tenant/provider version |
| canonical_payments | Explicit lifecycle identity anchor; UUID assigned only when a caller deliberately creates one, never inferred from weak matches |
| payment_references | Multiple provider/order identifiers for a canonical payment; unique `(tenant, provider, reference_type, provider_reference)` |
| event_payment_references | Explicit many-to-many association between events and references; composite keys require the same canonical payment |
| financial_events | Immutable normalized observations, original amount string, exact decimal, optional minor units, currency/exponent, raw evidence and optional lifecycle parent |
| settlement_batches | Provider batch reference and explicit gross/fee/tax/refund/adjustment/net components; no universal net formula is assumed |
| settlement_event_allocations | Partial event magnitudes assigned to a named settlement component |
| payouts | Provider payout and opaque destination reference; no direct batch FK that would impose a one-to-one relationship |
| payout_allocations | Explicit partial allocations between many payouts and many batches |
| ledger_journals | Atomic, single-currency transaction identity and balanced journal boundary |
| ledger_entries | Auditable debit/credit source lines, optionally tied to raw evidence; exactly one positive side per line |
| reconciliation_runs | Immutable versioned run manifest, reference, caller-recorded outcome and timestamps; no execution engine |
| run_input_events | Explicit immutable manifest membership, anchoring actual event IDs rather than a mutable query |
| match_groups | Immutable manually recorded outcome/evidence and policy version within one run |
| match_group_events | Run-scoped partial event allocations and left/right membership for 1:1, 1:N and N:M groups |
| discrepancies | Manually recorded category/severity and optional same-currency delta, linked to a run and optional group; evidence immutable, assignment/status updates audited |
| audit_events | Append-only system/service/user action history; optional direct financial-event FK and generic target UUID |

Provider IDs identify configuration snapshots, not a global PayPal/Visa registry. A new version receives a new UUID. Duplicate checks are scoped to that snapshot; future ingestion must explicitly resolve logical source identities across configuration versions. No credentials belong in provider names, adapter names, tenant settings, destination references, or audit fields.

## Relationships and cardinality

A tenant owns many source definitions and financial records. A provider definition owns many raw observations, each of which may produce multiple distinct financial events. A canonical payment has many lifecycle events and many provider references; the event/reference junction verifies that both identify the same payment. An event optionally references an earlier lifecycle event in the same tenant. This parent is a structural link, not a matching decision.

Events and settlement batches have many-to-many partial allocations. Batches and payouts also have many-to-many partial allocations. Journals contain multiple ledger lines. Runs contain explicit input events and multiple match groups; every group member must be in that run's input manifest. Events can participate in multiple groups with partial amounts, capped within each run, and can be re-evaluated in a different historical run. A run/group may have multiple discrepancies. Audit entries optionally link directly to a financial event; all audited entities also have a generic target reference.

ORM relationships are view-only projections of explicit ID-based writes. Services own persistence operations; assigning a relationship cannot silently move a row to another tenant. Composite foreign keys are the final integrity boundary.

## Actual ER diagram

The diagram below is derived from the mapped foreign keys. Optional parent references use `o|`; all collections are zero-to-many. No hypothetical ingestion, FX, MCP, or AI tables are included.

```mermaid
erDiagram
    tenants {
        uuid id PK
    }
    canonical_payments {
        uuid id PK
        uuid tenant_id FK
    }
    ledger_journals {
        str currency
        int currency_exponent
        uuid id PK
        uuid tenant_id FK
    }
    providers {
        uuid id PK
        uuid tenant_id FK
    }
    reconciliation_runs {
        str policy_version
        uuid id PK
        uuid tenant_id FK
    }
    match_groups {
        uuid reconciliation_run_id FK
        str match_status
        uuid id PK
        uuid tenant_id FK
    }
    payment_references {
        uuid canonical_payment_id FK
        uuid provider_id FK
        uuid id PK
        uuid tenant_id FK
    }
    payouts {
        uuid provider_id FK
        int amount_minor
        str currency
        int currency_exponent
        uuid id PK
        uuid tenant_id FK
    }
    raw_events {
        uuid provider_id FK
        uuid id PK
        uuid tenant_id FK
    }
    settlement_batches {
        uuid provider_id FK
        str currency
        int currency_exponent
        uuid id PK
        uuid tenant_id FK
    }
    discrepancies {
        uuid match_group_id FK
        uuid reconciliation_run_id FK
        str currency
        int currency_exponent
        uuid id PK
        uuid tenant_id FK
    }
    financial_events {
        uuid provider_id FK
        uuid raw_event_id FK
        str event_type
        int amount_minor
        numeric amount_decimal
        str currency
        int currency_exponent
        uuid canonical_payment_id FK
        uuid parent_event_id FK
        uuid id PK
        uuid tenant_id FK
    }
    ledger_entries {
        uuid journal_id FK
        uuid raw_event_id FK
        str currency FK
        int currency_exponent FK
        uuid id PK
        uuid tenant_id FK
    }
    payout_allocations {
        uuid payout_id FK
        uuid settlement_batch_id FK
        int allocated_amount_minor
        str currency FK
        int currency_exponent FK
        uuid id PK
        uuid tenant_id FK
    }
    audit_events {
        uuid tenant_id FK
        uuid financial_event_id FK
        uuid id PK
    }
    event_payment_references {
        uuid financial_event_id FK
        uuid payment_reference_id FK
        uuid canonical_payment_id FK
        uuid id PK
        uuid tenant_id FK
    }
    run_input_events {
        uuid reconciliation_run_id FK
        uuid financial_event_id FK
        uuid id PK
        uuid tenant_id FK
    }
    settlement_event_allocations {
        uuid settlement_batch_id FK
        uuid financial_event_id FK
        int allocated_amount_minor
        str currency FK
        int currency_exponent FK
        uuid id PK
        uuid tenant_id FK
    }
    match_group_events {
        uuid match_group_id FK
        uuid reconciliation_run_id FK
        uuid financial_event_id FK
        int allocated_amount_minor
        str currency FK
        int currency_exponent FK
        uuid id PK
        uuid tenant_id FK
    }
    tenants ||--o{ canonical_payments : "tenant_id"
    tenants ||--o{ ledger_journals : "tenant_id"
    tenants ||--o{ providers : "tenant_id"
    tenants ||--o{ reconciliation_runs : "tenant_id"
    reconciliation_runs ||--o{ match_groups : "reconciliation_run_id"
    tenants ||--o{ match_groups : "tenant_id"
    canonical_payments ||--o{ payment_references : "canonical_payment_id"
    providers ||--o{ payment_references : "provider_id"
    tenants ||--o{ payment_references : "tenant_id"
    providers ||--o{ payouts : "provider_id"
    tenants ||--o{ payouts : "tenant_id"
    providers ||--o{ raw_events : "provider_id"
    tenants ||--o{ raw_events : "tenant_id"
    providers ||--o{ settlement_batches : "provider_id"
    tenants ||--o{ settlement_batches : "tenant_id"
    match_groups o|--o{ discrepancies : "match_group_id, reconciliation_run_id"
    reconciliation_runs ||--o{ discrepancies : "reconciliation_run_id"
    tenants ||--o{ discrepancies : "tenant_id"
    canonical_payments o|--o{ financial_events : "canonical_payment_id"
    financial_events o|--o{ financial_events : "parent_event_id"
    providers ||--o{ financial_events : "provider_id"
    raw_events ||--o{ financial_events : "raw_event_id, provider_id"
    tenants ||--o{ financial_events : "tenant_id"
    ledger_journals ||--o{ ledger_entries : "journal_id, currency, currency_exponent"
    raw_events o|--o{ ledger_entries : "raw_event_id"
    tenants ||--o{ ledger_entries : "tenant_id"
    payouts ||--o{ payout_allocations : "payout_id, currency, currency_exponent"
    settlement_batches ||--o{ payout_allocations : "settlement_batch_id, currency, currency_exponent"
    tenants ||--o{ payout_allocations : "tenant_id"
    financial_events o|--o{ audit_events : "financial_event_id"
    tenants o|--o{ audit_events : "tenant_id"
    financial_events ||--o{ event_payment_references : "financial_event_id, canonical_payment_id"
    payment_references ||--o{ event_payment_references : "payment_reference_id, canonical_payment_id"
    tenants ||--o{ event_payment_references : "tenant_id"
    financial_events ||--o{ run_input_events : "financial_event_id"
    reconciliation_runs ||--o{ run_input_events : "reconciliation_run_id"
    tenants ||--o{ run_input_events : "tenant_id"
    financial_events ||--o{ settlement_event_allocations : "financial_event_id, currency, currency_exponent"
    settlement_batches ||--o{ settlement_event_allocations : "settlement_batch_id, currency, currency_exponent"
    tenants ||--o{ settlement_event_allocations : "tenant_id"
    financial_events ||--o{ match_group_events : "financial_event_id, currency, currency_exponent"
    match_groups ||--o{ match_group_events : "match_group_id, reconciliation_run_id"
    run_input_events ||--o{ match_group_events : "reconciliation_run_id, financial_event_id"
    tenants ||--o{ match_group_events : "tenant_id"
    matching_policy_versions {
        uuid id PK
        uuid tenant_id FK
        str name
        str version
        str definition_hash
    }
    reconciliation_executions {
        uuid id PK
        uuid tenant_id FK
        uuid reconciliation_run_id FK
        uuid policy_id FK
        str status
        str snapshot_hash
    }
    match_candidates {
        uuid id PK
        uuid tenant_id FK
        uuid reconciliation_run_id FK
        str decision
        jsonb evidence
        jsonb allocation_plan
    }
    reconciliation_results {
        uuid id PK
        uuid tenant_id FK
        uuid reconciliation_run_id FK
        uuid financial_event_id FK
        str classification
        bigint remaining_minor
    }
    match_allocations {
        uuid id PK
        uuid tenant_id FK
        uuid reconciliation_run_id FK
        uuid match_group_id FK
        uuid candidate_id FK
        uuid source_event_id FK
        uuid target_event_id FK
        bigint allocated_amount_minor
        str currency
        int currency_exponent
    }
    matching_review_decisions {
        uuid id PK
        uuid tenant_id FK
        uuid candidate_id FK
        uuid match_group_id FK
        str action
        str actor_id
    }
    reconciliation_issue_occurrences {
        uuid id PK
        uuid tenant_id FK
        uuid reconciliation_run_id FK
        uuid discrepancy_id FK
    }
    tenants ||--o{ matching_policy_versions : owns
    tenants ||--o{ reconciliation_executions : owns
    matching_policy_versions ||--o{ reconciliation_executions : pins
    reconciliation_runs ||--o| reconciliation_executions : executes
    reconciliation_runs ||--o{ match_candidates : evaluates
    reconciliation_runs ||--o{ reconciliation_results : classifies
    financial_events ||--o{ reconciliation_results : input
    match_candidates ||--o{ match_allocations : plans
    match_groups ||--o{ match_allocations : contains
    financial_events ||--o{ match_allocations : source
    financial_events ||--o{ match_allocations : target
    match_candidates ||--o{ matching_review_decisions : reviewed
    match_groups |o--o{ matching_review_decisions : accepted_group
    discrepancies ||--o{ reconciliation_issue_occurrences : recurs
    reconciliation_runs ||--o{ reconciliation_issue_occurrences : detects
```

## Financial representation and currency integrity

- All minor-unit values use PostgreSQL BIGINT and strict Python integers; booleans/floats are rejected by request contracts. Values up to the signed 64-bit limit are tested without precision loss.
- Financial events always retain `original_amount` and unconstrained PostgreSQL NUMERIC `amount_decimal`, returned as a decimal string in JSON. Neither original spelling nor numeric precision is reconstructed from binary floats.
- Known exponent: `amount_minor` and `currency_exponent` are both required and `amount_decimal * 10^exponent = amount_minor` must hold exactly. Unknown/nonstandard precision: both minor amount and exponent are NULL, while the exact decimal remains mandatory. Such events cannot be allocated in integer minor units until precision is explicitly established in a later record.
- Exponents are explicit integers from 0 through 18; no two-decimal default exists. ISO 4217 alphabetic code syntax is required. This stage validates code shape, not a current/historical ISO catalogue or provider-specific exponent policy; callers must supply appropriate currency metadata. A currency catalogue can be introduced with explicit versioning in a later stage.
- Financial event amounts may be signed. Allocation eligibility is the absolute native-currency magnitude, with direction retained in event type and amount. Allocation rows must be strictly positive. Settlement gross, fee, tax, refund and net totals and payout amounts are nonnegative; adjustment components may be signed.
- Allocation foreign keys include currency AND exponent on both parents. Match groups cannot mix currency/exponent pairs. There are no FX conversions or cross-currency arithmetic paths in this stage.
- Settlement components are independent declared source values. The model does not invent a provider-independent settlement equation. Negative net batches and outgoing/reverse payout allocation semantics require an explicit future model extension.

## Tenant isolation and development access

All tenant-owned relationships use composite foreign keys beginning with tenant_id. Some also include provider_id, canonical_payment_id, run ID, currency and exponent to reject inconsistent links. Raw-to-financial evidence must belong to the same provider version. Database access services apply a trusted tenant predicate to every read and assign tenant identity on every write. List filtering explicitly rejects tenant selectors and unsupported columns.

Entity APIs are disabled by default. Enabling them requires `ENVIRONMENT=development` or `test`, a server-configured `DEV_TENANT_ID`, and a `DEV_API_TOKEN` of at least 32 characters. Requests use `Authorization: Bearer ...`. The tenant is never obtained from a request body, query parameter, or header. Tenant creation is operator-only via CLI; the tenant endpoint exposes only the configured tenant. Inactive tenants and incorrect credentials are denied. No token is embedded in the frontend.

This is a single-tenant local development boundary, not production authentication, authorization or database row-level security. A database user with SELECT privileges can query multiple tenants directly; composite keys prevent inconsistent relationships, not privileged reads. Production requires authentication, principal-to-tenant membership authorization, least-privilege database roles, TLS and operational controls.

## Allocation architecture and concurrency

Settlement-event allocations are unique per batch/event pair, payout allocations per payout/batch pair, and match memberships per group/event pair. Duplicate pairs require an explicit future correction workflow rather than overwriting history. Allocations are insert-only, with no deletion or silent reallocation.

Simple constraints reject zero/negative amounts and currency/exponent or tenant mismatch. PostgreSQL BEFORE triggers lock eligible parent rows and validate aggregate sums transactionally:

| Allocation | Capacity checks |
| --- | --- |
| settlement_event_allocations | Total across batches <= absolute event amount; total for each batch component <= that component magnitude; providers must agree |
| payout_allocations | Total per payout <= payout amount; total per batch <= batch net; providers must agree |
| match_group_events | Total per event per run <= absolute event amount; each membership is in the run manifest |

Allocation writes require READ COMMITTED, PostgreSQL's configured default. A guard explicitly rejects other isolation levels so a repeatable-read snapshot cannot validate against stale aggregates. Parent locks and SUM checks are exercised by simultaneous transactions in tests. Larger future multi-allocation transactions must acquire parent locks consistently and retry deadlocks/serialization failures; no background retry engine is introduced here.

Residuals remain derivable as eligible native amount minus recorded allocations. The service provides payout and settlement residual queries; no mutable cached unmatched amount can drift from history. Event settlement and per-run match residuals can be queried from their respective independent junctions. Settlement allocations and reconciliation allocations represent different dimensions and do not consume each other's capacity.

## Ledger integrity

A journal is posted atomically with at least two lines. Exactly one side per line is positive; currency/exponent matches the journal and transaction references agree. Deferred PostgreSQL constraint triggers require total debit = total credit at commit, even for direct SQL inserts. No journal can commit empty or unbalanced. Service requests validate the same condition early for useful HTTP errors. Currency conversion journals require a future explicit design; they are not simulated by summing incompatible currencies.

## Immutability and audit history

Raw records, normalized observations, lifecycle references, allocations, journals/lines, input manifests, runs, match groups and memberships are append-only. UPDATE, DELETE and TRUNCATE are rejected by database triggers. Provider definitions can only change status; a new configuration requires a new version. Discrepancy status, assignment and resolution timestamp can change, while original evidence and deltas remain fixed. New source observations or a new run are required to record corrected financial evidence/results.

Run inputs, match members and ledger lines must be created in the same top-level transaction as their parent. An immutable server-stamped transaction identity prevents late membership insertion and works across savepoints. Deferred guards require nonempty run manifests and match memberships, and group/run policy versions must agree.

Persistence changes generate audit rows in the same transaction through database triggers, including direct SQL changes. Audit states intentionally contain record identifiers and statuses, not raw provider payloads or request bodies. Actor identity is a transaction-local server-set value; out-of-service writes are attributed to `database`. Financial-event audit rows carry an explicit tenant-consistent FK. The internal append service can add explicitly safe audit records; no public audit-write endpoint exists. Nested credential/card-security keys are rejected from audit state/metadata. Key screening is not a guarantee against a secret deliberately hidden under an innocuous name: internal callers must supply only safe references and facts.

Generic audit target IDs intentionally have no polymorphic FK; the direct financial-event link is constrained. Audit events with NULL tenant are restricted to system actors recording `system.startup` or `system.shutdown`. Ordinary database roles cannot rewrite or truncate audit history and cannot disable its triggers. Owners/superusers can change schema protections; use a distinct non-owner application role in production. Hashes establish consistency of stored evidence, not provider authenticity or a cryptographic audit chain.

Raw JSONB retains structured provider payloads; optional original_body preserves exact UTF-8 JSON formatting. The service validates body/payload agreement and computes SHA-256 from exact wire text when provided, otherwise from deterministic sorted compact JSON. Repeated payload hashes are indexed rather than globally unique: identical payloads without a shared provider event ID may represent distinct observations. Duplicate provider event IDs conflict within a provider version. Original raw processing_status remains `received`; mutable ingestion workflow state belongs to Stage 3, which has not been implemented.

## Indexing

All tenant-required entities have `(tenant_id, id)` uniqueness for composite references and `(tenant_id, created_at, id)` indexes for deterministic pagination. Unique natural keys support provider versions, raw event identities, external batch/payout references, ledger journal references and run references. Additional indexes cover raw payload digests, financial occurred timestamps and canonical-payment lookup, ledger journal lookup, discrepancy status/severity, and audit target/event lookup. Allocation uniqueness indexes start with tenant and their owning parent. More workload-specific covering, reverse-membership or JSONB indexes should be justified by measured query plans in later stages.

## Migrations and verification

`0001_foundation` remains unchanged. The forward chain is:

1. `0002_canonical`: creates 19 canonical/entity/junction tables and their foreign keys, indexes and check/unique constraints.
2. `0003_integrity`: installs database immutability, audit, allocation and deferred ledger guards.
3. `0004_snapshot_guards`: adds stable top-level transaction stamps and fixes heterogeneous trigger field access; rejects mixed-currency match memberships.
4. `0005_snapshot_completeness`: server-stamps snapshots, requires complete manifests/memberships, checks policy versions and enforces allocation isolation.

```bash
cd backend
alembic upgrade head
alembic current
alembic check
RUN_DB_TESTS=1 .venv/bin/python -m pytest -q
```

Run those against the root `.env` database configuration. Tests create random isolated PostgreSQL schemas, apply the actual migration chain, and roll back individual cases. They never drop the configured database. The migration test uses another disposable schema to test fresh initialization, rollback to `0001_foundation` and re-upgrade. It verifies model/schema synchronization and actual FK/index presence. Rollback removes financial tables and protections: use it only in disposable environments or with a reviewed backup/restore plan; never downgrade a database holding evidence casually.

PostgreSQL trigger behavior and composite ORM join configuration follow [PostgreSQL's trigger documentation](https://www.postgresql.org/docs/current/trigger-definition.html) and [SQLAlchemy's composite relationship guidance](https://docs.sqlalchemy.org/en/20/orm/join_conditions.html).

## Updated backend organization

```text
backend/app/
├── models/
│   ├── base.py, enums.py, tenant.py, provider.py, raw_event.py
│   ├── financial_event.py, payment_reference.py
│   ├── settlement.py, payout.py, ledger.py
│   ├── match_group.py, discrepancy.py, reconciliation_run.py, audit_event.py
│   └── __init__.py
├── schemas/
│   ├── common.py, system.py, tenant.py, provider.py, raw_event.py
│   ├── financial_event.py, payment_reference.py, settlement.py, payout.py, ledger.py
│   └── match_group.py, discrepancy.py, reconciliation_run.py, audit_event.py
├── services/persistence.py
├── api/access.py, entities.py, router.py, health.py
├── core/config.py, exceptions.py
├── database/base.py, session.py
└── cli.py
backend/migrations/versions/
├── 0001_foundation.py
├── 0002_canonical_canonical_financial_data_model.py
├── 0003_integrity.py
├── 0004_snapshot_guards.py
└── 0005_snapshot_completeness.py
backend/tests/
├── conftest.py
├── test_system.py
└── test_canonical.py
```

Frontend and all reserved Stage 1 module boundaries remain intact.


Stage 5 adds immutable matching policies, evaluations, pair allocations, review decisions and discrepancy occurrences around the existing runs/groups. See [reconciliation engine](../reconciliation-engine.md) for global capacity semantics, background execution and versioned evidence.


## Stage 6 schema extensions

The current schema contains 46 application tables (plus alembic_version), including five financial verification tables: financial_verification_policies, fee_policies, financial_verification_runs, financial_verification_results and financial_discrepancy_evidence. The [standalone ER diagram](canonical-data-model.mmd) includes them and source/reversal relationships. All tenant links use the existing composite key design. No duplicate FinancialEvent, settlement, payout, journal, reserve ledger or discrepancy entity is created.

Migration 0010 adds immutable source-document links and nullable reversal/chargeback/reserve amounts to settlements, explicit payout adjustments/reversal provenance, journal posting/reversal state and line-to-event lineage. Default journal state is recorded; NULL source components remain unknown. Versioned policy/check/evidence inputs are append-only. Mutable run execution fields do not permit changing pinned snapshots. Financial result NUMERIC values explicitly use minor-unit denomination, while source minor amounts remain BIGINT. Full details: [Stage 6 financial integrity](../financial-integrity.md).


## Stage 7 assessment and model history

Forward migration 0011_trust_anomaly adds 13 tables around the existing evidence: assessment policies/jobs, trust evaluations/dimensions, data-quality results, anomaly baselines/signals/evidence/reviews and model registrations/versions/evaluations/deployments. The current schema has 59 application entities (60 tables including alembic_version). Existing financial models and previous migrations remain unchanged. The [standalone ER diagram](canonical-data-model.mmd) includes all Stage 7 relationships.

Tenant composite FKs and unique request/configuration/history keys preserve isolation and idempotency. Configuration, source snapshots, completed jobs, evaluations, baselines, model artifacts and review/deployment history are immutable. Anomaly status changes require a new same-transaction review. Monotonic review/deployment numbers preserve ordering across equal timestamps. No source financial, matching, financial verification or discrepancy row is mutated by these services. See [Trust Engine](../trust-engine.md) and [anomaly detection](../anomaly-detection.md).
