# Stage 2 verification and completion report

Stage 2 implements canonical financial persistence on the existing Stage 1 infrastructure. No Stage 3 ingestion functionality is included.

## Architecture delivered

19 typed SQLAlchemy entities: Tenant, Provider, RawEvent, CanonicalPayment, PaymentReference, EventPaymentReference, FinancialEvent, SettlementBatch, SettlementEventAllocation, Payout, PayoutAllocation, LedgerJournal, LedgerEntry, ReconciliationRun, RunInputEvent, MatchGroup, MatchGroupEvent, Discrepancy, AuditEvent.

Models are organized by entity family under `backend/app/models/`. Request/read schemas are separate under `backend/app/schemas/`. Trusted context and persistence operations live in `backend/app/services/persistence.py`; typed APIs are in `backend/app/api/entities.py`, with development access in `backend/app/api/access.py`. Operator provisioning is `backend/app/cli.py`.

See [canonical architecture and ER diagram](../architecture/canonical-data-model.md) and the root README for endpoint operations, filters and setup commands.

## Verification procedure

The backend suite uses actual PostgreSQL 17 and the full Alembic migration chain in randomly named isolated schemas. No SQLite substitute is used. Individual tests roll back their changes; committed concurrency/API test fixtures are confined to the test schema, which is dropped afterward. Fresh migration and downgrade/re-upgrade checks use a separate disposable schema.

- Typed mapper registration; 19 entity tables, UUID keys, tenant nullability, BIGINT money, NUMERIC precision and aware timestamps.
- All 16 event types and all eight discrepancy categories represented.
- Entity creation, required fields, uniqueness, actual FK/index presence and migration/model comparison.
- Canonical lifecycle events, provider references, direct evidence and audit relationships.
- One-to-many and many-to-many settlement, payout and match relationships, partial allocations and residuals.
- Exact maximum BIGINT values, exponent 0/2/3, arbitrary-precision decimals and float/NaN rejection.
- Cross-tenant FK rejection and tenant-scoped reads; unknown precision/currency/exponent mismatch allocation rejection.
- Duplicate, zero, negative and excessive allocation rejection; simultaneous transactions competing for settlement capacity.
- Raw payload/wire-body preservation, computed SHA-256 and provider-event duplicate detection.
- Balanced atomic journals; database-level rejection of unbalanced journals and invalid line directions.
- Append-only evidence and audit records; UPDATE, DELETE and TRUNCATE denied under an ordinary non-owner role; trigger disabling denied.
- Internal safe audit append and rejection of nested credential metadata or unauthorized system scope.
- Frozen run manifests and group memberships, complete snapshots, run policy consistency and rejection of stale-isolation allocation writes.
- Development access fail-closed behavior, bearer credentials, no tenant self-assignment, pagination, filtering, entity API roundtrips, sanitized conflicts and transaction recovery.
- Original Stage 1 API/health/CORS/configuration tests retained.

## Remaining boundaries

The development entity API is disabled by default and is not production authentication/authorization. Composite tenant keys are relationship protection, not database row-level security. Currency code syntax is enforced; a versioned current/historical ISO catalogue and provider-specific exponent policies remain future work. Provider identity is a tenant-owned configuration snapshot; cross-version ingestion idempotency requires explicit source resolution later.

No FX operation or cross-currency summing is implemented. Negative net settlement batches and reverse payout allocation semantics need an explicit future extension. Complex financial corrections use new evidence/results; no allocation reversal workflow is invented in this stage. Allocation writes require READ COMMITTED. Generic audit target UUIDs have no polymorphic FK; financial-event history has an explicit composite FK. Audit key screening cannot identify a credential deliberately disguised as an innocent free-text value, so internal audit callers must supply only safe facts/references. Database owners/superusers remain able to change schema protections; use a separate non-owner runtime role for production.

The existing frontend remains a responsive placeholder shell; financial entity management is provided through the backend development API, not new dashboard pages. The existing upstream Starlette/httpx test-client deprecation notice is non-blocking.

Final executed test counts and runtime verification follow below.

## Final executed results

| Check | Result |
| --- | --- |
| Full backend suite with real PostgreSQL (`RUN_DB_TESTS=1`) | **119 passed**, one upstream test-client deprecation warning |
| Default backend suite without PostgreSQL opt-in | **23 passed, 96 explicitly skipped** |
| Frontend tests | **11 passed** |
| Frontend TypeScript/Vite production build | Passed |
| Fresh schema, rollback to foundation, re-upgrade | Passed in disposable test schemas |
| Model/migration comparison | No differences detected |
| Running database `alembic check` | No new upgrade operations detected |
| Running migration revision | `0005_snapshot_completeness` (head) |
| Docker Compose rebuild and health | Backend, frontend and PostgreSQL all healthy |
| Python 3.12 container ORM registry | All mappings configure successfully |
| Health, database readiness, system metadata, Swagger and OpenAPI | HTTP 200 |
| CORS and existing frontend SPA routes | Passed |
| Running entity API without opt-in | HTTP 404 with explicit disabled message |
| Stage 1 foundation migration | Unchanged |
| Source whitespace verification | `git diff --check` passed |

Backend tests ran on Python 3.14.4; the rebuilt backend starts and configures its full model registry on Python 3.12. Frontend uses the original Node/React/Vite stack. No new runtime dependencies, infrastructure services or external provider integrations were added. A temporary formatter was used without adding it to application dependencies.

The review instance remains available on the Stage 1 alternate local ports: frontend <http://localhost:55173>, backend/Swagger <http://localhost:58000/docs>, PostgreSQL port 55432. The temporary credential/environment file is `/tmp/reconx-verification.env`, outside the repository. Entity APIs remain disabled; enable them deliberately using the README instructions and a provisioned local tenant.

## Acceptance criteria

| Requirement | Status |
| --- | --- |
| All core entities and logically organized typed SQLAlchemy models | PASS |
| UUID keys, required fields, foreign keys, constraints and indexes | PASS |
| Tenant ownership and tenant-consistent relationships | PASS |
| Original source evidence preserved and immutable | PASS |
| All specified financial event types | PASS |
| Safe minor-unit/decimal representation and explicit precision | PASS |
| Settlement-event and payout-settlement partial allocations | PASS |
| Match-group, discrepancy and historical run relationships | PASS |
| Append-only audit records for ordinary application roles | PASS |
| Forward migrations, fresh installation and safe disposable rollback tests | PASS |
| Model, tenant isolation and financial-integrity tests | PASS |
| Stage 1 infrastructure regression checks | PASS |
| Documentation, endpoint reference and actual ER diagram | PASS |

No failing tests or unverified acceptance criteria remain. The documented production security, catalogue, FX and correction-workflow boundaries are deliberate scope limits, not hidden implementations.

**Stage 2 complete. Stage 3 has not begun.**
