# Stage 4 completion report

Verified 2026-11-10. Stage 5 has not been started.

## Delivered implementation

Stage 4 reuses the existing Tenant, Provider, RawEvent, FinancialEvent, PaymentReference, EventPaymentReference and AuditEvent models. Stage 3 reception/queue behavior remains intact; a separate durable normalization sweep consumes completed ingestion handoffs.

The implementation includes:

- A pure deterministic engine, immutable declarative adapter contracts and a provider/schema/mapping-version registry with conflict/default-schema ambiguity checks.
- Generic CSV/JSON mapping v1, explicit generic v2 `SALE -> capture` mapping, internal ledger mapping, and clearly labeled synthetic PayPal/Visa fixtures. No real provider coverage or credentials are claimed.
- All 16 existing canonical event types, including the explicit FEE_TAX alias to Stage 2 tax_on_fee.
- Exact Decimal amount parsing, original amount strings, 0/2/3-decimal currency handling, isolated Decimal contexts, sign policies, no rounding, and signed-BIGINT boundary checks.
- A 13-currency versioned metadata subset verified against SIX List One published 2026-09-17, with source publication/retrieval dates and SHA-256 retained in fixtures.
- ISO timestamp parsing with original timestamp/offset/semantics, UTC occurred_at and original received_at as ingested_at; ambiguous timestamps block storage.
- Conservative status mapping and namespaced identifiers; no inferred parent/payment identities. Explicit existing payment references must match tenant, provider, type and source value before linking.
- Structural, financial, temporal and semantic findings; accepted, accepted_with_warnings, quarantined and rejected outcomes.
- Append-only attempts, findings, mapping definitions and review decisions. Quarantine supports review and reprocessing without changing source evidence or bypassing rules.
- Protected, paginated normalization, provider mapping/schema, validation, quarantine and data-quality APIs listed in the architecture document.
- PostgreSQL-backed bounded job admission, skip-locked workers, transactional restart recovery, jittered bounded infrastructure retries and safe new requests after terminal worker failures.

The [architecture document](../architecture/normalization-architecture.md) contains the repository structure, full API list, four Mermaid diagrams, field mapping examples, validation policy, audit semantics and operational instructions. README contains setup and request examples.

## Database changes

`0007_normalization` adds seven tables: provider_mapping_versions, currency_metadata, normalization_jobs, normalization_attempts, validation_findings, quarantined_records and quarantine_reviews. It expands FinancialEvent.lifecycle_status while retaining all prior values. It does not rewrite existing raw/financial evidence.

`0008_normalization_guards` tightens accepted/failed output consistency, provider/reference and review/source relationships, and quarantine creation. It adds validation_failed review history. It accepts either SQL NULL or the earlier JSON-null encoding for absent failed outputs, preserving older immutable attempts rather than changing them.

Composite foreign keys, unique request/attempt constraints, source locks and database triggers protect tenant/provider consistency, immutable versions, chronological per-source attempt numbering, canonical references and quarantine resolution. Prior migrations remain unchanged. Fresh upgrades, downgrade/upgrade on disposable schemas and ORM/schema agreement passed. Downgrade fails safely if immutable Stage 4-only statuses or review actions would be invalid under older constraints.

## Executed verification

| Check | Result |
| --- | --- |
| Full backend suite with real PostgreSQL and Redis enabled | **264 passed**, 0 skipped, 1 warning; 45.11 seconds |
| Dedicated Stage 4 suite | **94 passed**, 0 skipped; 7.95 seconds |
| Frontend tests | **11 passed**, 2 files |
| TypeScript / production Vite build | Passed |
| Fresh migration upgrade/downgrade/upgrade and metadata checks | Passed within full regression suite |
| `docker compose exec backend alembic check` | No new upgrade operations detected |
| `docker compose up -d --build --wait` | Passed; migration exited 0, normalizer and Stage 3 background processes running |
| API/database/frontend container health | Healthy |
| `git diff --check` | Passed |
| End-to-end synthetic ingestion-to-normalization smoke | Passed with real PostgreSQL/Redis and separate Compose ingestion/normalization processes |

Backend integration command, from `backend/`:

```bash
.venv/bin/python -c 'from dotenv import load_dotenv; load_dotenv("../.env", override=True); import os; os.environ["RUN_DB_TESTS"]="1"; import pytest; raise SystemExit(pytest.main(["-q"]))'
```

The suite uses disposable schemas in the configured local database. No production data or credentials were used. The remaining warning is Starlette's httpx TestClient deprecation notice. Docker also reports that buildx is absent; its classic builder successfully built the images.

## End-to-end smoke evidence

The smoke used FastAPI TestClient for authorized requests against the real database, while the separate running Compose dispatcher, ingestion worker and normalizer processed the jobs. It did not call processing functions directly or mock the background queue.

Four synthetic source records entered a Stage 3 JSON import:

1. Valid capture with original `001.2300`, lower-case usd and +05:30 timestamp: accepted, minor amount 123, UTC event time 07:00.
2. USD amount `1.001`: quarantined for inexact precision.
3. Timezone-naive timestamp: quarantined.
4. Generic v1 `SALE` type: quarantined for unsupported event type.

Authorized review and v2 reprocessing accepted the fourth record, resolved its quarantine and retained the original failed attempt/source. Repeating the same reprocess request key reused the job. Final assertions confirmed **four unchanged raw events and two canonical financial events**, original amount spelling, exact minor units and UTC times.

The labeled synthetic audit tenant `2d318657-f293-4d0e-abdc-2c5ecdce8201` was retained in the isolated development database. Local services use frontend 5173, API 8000, PostgreSQL 5433 and Redis 6380, retaining the separate Stage 3 development volume. Default API operator access remains disabled until configured; smoke credentials were generated only in process memory.

## Financial safety and fault checks

| Scenario | Verified outcome |
| --- | --- |
| Integer, decimal, zero/two/three-decimal currency amounts | Exact Decimal/minor-unit output and preserved source strings |
| NaN, Infinity, float, malformed syntax, grouping/scientific notation, excess precision | Blocked; no rounded canonical amount |
| Positive/negative BIGINT boundaries and reduced global Decimal precision | Exact result or safe overflow rejection |
| Explicit offsets, UTC, invalid dates, absent timezone, invalid offsets, submicrosecond precision | Original timestamp retained; valid UTC transformation or blocked record |
| All event types, FEE_TAX alias, unsupported type/schema/status | Explicit mapping only; unknown statuses remain unknown, blocking mismatches quarantine |
| Same source and versions run repeatedly | Identical output/hash, new immutable attempt, same canonical event |
| Changed mapping version | New historical canonical revision and provenance; old event unchanged |
| Six concurrent identical requests | One durable job |
| Four concurrent distinct attempts on one raw source | Sequential attempt numbers; one reused canonical revision |
| Interrupted worker transaction | Job remains pending; another worker completes it |
| Commit failure after canonical/attempt flush | All effects roll back; retry creates one accepted canonical result |
| Retry exhaustion | Failed job with safe code; new authorized request recovers without duplicate effects |
| One-slot normalization queue | Dispatcher admits/drains work without rolling back every admission |
| Valid reprocessing after corrected mapping | New attempt, previous failures preserved, quarantine resolved with audit history |
| Reprocessing still-invalid source | New failed attempt/quarantine, prior review returned to reviewed with validation_failed history |
| Manual mark-valid attempt | API rejects action; database resolution requires a newer accepted validation attempt |
| Cross-tenant reads/scheduling and atomic batch failure | 404 without leakage; batch admission rolls back |
| Raw, mapping, job-input and attempt mutation | Database rejects changes |
| Stage 1–3 regressions | Passed in the same full suite |

Injected infrastructure/shutdown failures exercise real PostgreSQL transactions and rollback. They are not a certification of host-power-loss, physical network partitions or production failover.

During incremental testing, the scheduler's first tenant lookup incorrectly assumed Tenant had tenant_id; it was corrected. Synthetic-provider fixtures initially tried to mutate immutable provider identity, then duplicated a provider name; they were corrected to create separate valid configurations. The strengthened failure-output guard exposed SQL NULL versus JSON-null handling, including an initial rejected migration run; the compatibility fix preserved historical immutable rows and the subsequent full upgrade/test/stack runs passed. No failed tests were skipped or disabled.

## Acceptance status and remaining limits

All Stage 4 acceptance items passed within the implemented contracts: four adapter families, canonical mappings, exact amounts/currency exponents, original source values, timestamp/status/reference handling, validation, quarantine, versioned/reproducible history, immutability, Stage 1–3 regressions, Stage 4 tests, documentation and diagrams.

Material limits and unresolved deployment decisions:

- PayPal/Visa mappings are illustrative synthetic contracts, not live or documented API payload support. New provider coverage needs separately reviewed/versioned contracts.
- Currency support is the explicit 13-code current-metadata subset. Full/historical ISO coverage and provider-specific exponent exceptions need sourced metadata versions; unsupported currency/precision quarantines.
- Monetary strings preserve spelling. For JSON numeric tokens, JSONB/Decimal may already have canonicalized lexical spelling; exact original JSON body/file evidence is retained. Use strings when lexical amount representation matters.
- Timestamp support is the strict explicit-offset ISO contract; provider-specific formats and historical timezone assumptions are not guessed.
- All mappings, policies and engine versions are code-deployed. There is no unrestricted editable mapping API or automatic rerun after a deployment. Older engine implementations must remain available if old jobs need execution.
- Changed versions retain multiple canonical revisions. Stage 4 does not select an active financial truth or reconcile lifecycle ordering; downstream consumers must not sum historical revisions as independent events. That decision belongs to later authorized work.
- Operational access reuses the existing single-tenant development token; production authentication, operator RBAC, RLS, secret-management and retention infrastructure remain future hardening.
- Admission is globally serialized for correctness. Jobs and sources are processed in short bounded transactions; larger throughput and per-replica observability need deployment tuning. Data-quality totals include historical attempts.
- Normalization is delivered through backend APIs and workers. The existing frontend shell was regression-tested; no normalization management UI was requested or added.

Stage 4 is complete for these documented, verified contracts. No reconciliation algorithms, settlement calculations, anomaly detection, AI normalization or Stage 5 implementation was added.
