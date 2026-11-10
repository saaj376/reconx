# Stage 4: Normalization and validation

## Boundary and implemented structure

Stage 4 deterministically transforms immutable RawEvent evidence into the existing Stage 2 FinancialEvent model. It does not reconcile event lifecycles, match payments, calculate settlements, detect anomalies, call provider APIs or use AI. Provider names do not imply live integrations.

```text
backend/app/normalization/
  types.py                    Pure result, finding and version contracts
  base_adapter.py             Adapter interface, declarative adapter, safe nested field paths
  registry.py                 Provider/schema/version registration and conflict protection
  adapters/__init__.py        Generic, synthetic PayPal/Visa, internal ledger contracts
  amount_normalizer.py        Decimal, sign, precision, overflow and no-rounding rules
  currency_normalizer.py      Versioned, explicitly supported ISO subset
  timestamp_normalizer.py     ISO timestamps, original offsets and UTC event times
  status_normalizer.py        Versioned status mapping and event compatibility
  identifier_extractor.py     Namespaced source references and missing-reference warnings
  engine.py                   Pure structural/financial/temporal/semantic decisions
  service.py                  Pinned jobs, atomic canonical writes, history, quarantine review
  dispatcher.py               Stage 3 handoff sweep, durable worker and bounded retries
backend/app/models/normalization.py
backend/app/schemas/normalization.py
backend/app/api/normalization.py
backend/migrations/versions/0007_normalization.py
backend/migrations/versions/0008_normalization_guards.py
backend/tests/test_normalization.py
datasets/fixtures/normalization/  Synthetic inputs and verified currency-source manifest
```

Small validation layers live in the pure engine and dedicated normalizers rather than empty validator wrappers. Each component is independently exercised by tests. `BaseAdapter` exposes schema detection, mapped field extraction and a serializable versioned definition containing event, amount, currency, time, status, reference and sign policies. The worker executes the **pinned definition**, so it need not resolve a mutable registry again.

```mermaid
flowchart TD
  Ingestion[Stage 3 completed event registry] --> Dispatcher[Normalization dispatcher sweep]
  Manual[Authorized raw event or batch request] --> Job[Version-pinned durable job]
  Dispatcher --> Job
  Raw[(Immutable RawEvent store)] --> Worker[Worker transaction and source lock]
  Job --> Worker
  Worker --> Provider[Provider adapter identity]
  Provider --> Schema[Source schema and pinned mapping]
  Schema --> Transform[Canonical field transformation]
  Transform --> Validate[Structural / financial / temporal / semantic rules]
  Validate -->|accepted or warnings| Canonical[(Stage 2 FinancialEvent)]
  Validate -->|quarantined or rejected| Quarantine[(Quarantine + validation findings)]
  Canonical --> History[Immutable normalization attempt + existing audit log]
  Quarantine --> History
```

## Provider registry and schemas

A registry key is `(Provider.adapter_type, payload schema, mapping version)`. Duplicate registrations are rejected. `Provider.configuration_version` continues to identify the Stage 2 source configuration; it is not silently reused as a normalization mapping version. Mapping versions are chosen explicitly by the operator, or `v1` by the automatic dispatcher. An unsupported provider/schema/version produces a quarantined attempt rather than a guessed mapping.

| Adapter | Schema | Versions | Fields / scope |
| --- | --- | --- | --- |
| `generic` | `generic-v1` | `v1`, `v2` | Flat CSV/JSON contract below; absent schema_version explicitly defaults to this contract |
| `paypal` | `paypal-synthetic-v1` | `v1` | Required synthetic schema tag and `synthetic_event` object; illustrative only |
| `visa` | `visa-synthetic-v1` | `v1` | Required synthetic schema tag and `synthetic_record` object; illustrative only |
| `internal_ledger` | `ledger-v1` | `v1` | Required schema tag and `entry` object; signed major-unit ledger observations |

The PayPal and Visa wrappers and fields are **ReconX-owned synthetic fixtures, not documented PayPal/Visa API schemas**. Real provider payloads without these explicit schema tags are unsupported. No credentials, live coverage or provider signature algorithms are added.

The common mapped field names are `event_type`, `amount`, `currency`, `occurred_at`, `status`, `event_id`, `transaction_id`, `order_id`, `payment_reference`, `parent_transaction_id`, `settlement_batch_id`, `payout_id`, and `ledger_reference`. Generic v2 additionally defines the explicit illustrative alias `SALE -> capture`, demonstrating a corrected mapping without changing raw evidence. It is never guessed in v1.

RawEvent.schema_version remains the ingestion envelope version (often `source-v1`). Provider schema detection uses payload.schema_version and the registered adapter contract; these are distinct version namespaces.

```mermaid
flowchart LR
  Provider[Provider.adapter_type] --> Registry[Registry: adapter + schema + mapping version]
  Generic[Generic flat contract] --> Registry
  PayPal[PayPal synthetic contract] --> Registry
  Visa[Visa synthetic contract] --> Registry
  Ledger[Internal ledger contract] --> Registry
  Registry --> Manifest[Immutable definition snapshot + SHA-256]
  Manifest --> Mapper[Nested field mapping]
  Mapper --> Core[Provider-independent pure engine]
  Registry -->|no supported mapping| Unsupported[Quarantine: mapping_unavailable]
```

## Canonical field mapping and examples

Generic input (also represented in `generic.csv`):

```json
{
  "event_type": "CAPTURE", "amount": "001.2300", "currency": "usd",
  "occurred_at": "2026-11-10T12:30:00+05:30", "status": "CAPTURED",
  "event_id": "synthetic-event-1", "transaction_id": "synthetic-txn-1",
  "order_id": "synthetic-order-1"
}
```

Selected normalized output:

```json
{
  "event_type": "capture", "original_event_type": "CAPTURE",
  "original_amount": "001.2300", "amount_decimal": "1.2300", "amount_minor": 123,
  "currency": "USD", "currency_exponent": 2, "rounding_policy": "reject_inexact",
  "occurred_at": "2026-11-10T07:00:00+00:00",
  "original_timestamp": "2026-11-10T12:30:00+05:30", "source_timezone": "UTC+05:30",
  "timestamp_semantics": "capture_time", "lifecycle_status": "captured", "original_status": "CAPTURED",
  "source_reference": "synthetic-txn-1",
  "identifiers": {
    "provider_event_id": "synthetic-event-1", "provider_transaction_id": "synthetic-txn-1",
    "merchant_order_id": "synthetic-order-1"
  },
  "adapter": "generic", "adapter_version": "1", "mapping_version": "v1",
  "mapping_schema_version": "generic-v1", "engine_version": "1.0.0",
  "policy_version": "strict-v1", "currency_metadata_version": "reconx-iso-subset-v1"
}
```

The canonical FinancialEvent stores the exact Decimal/minor amount, original amount, event type, richer lifecycle status, source reference, occurred_at, ingestion received_at and a provenance-derived schema revision. The immutable NormalizationAttempt stores the full normalized output, original event/status/time strings, references, mapping/engine/policy/currency versions, definition checksum and output checksum. These fields do not require rebuilding Stage 2 tables.

All 16 existing event types are supported. `FEE_TAX`/`fee_tax` explicitly map to Stage 2's existing `tax_on_fee` spelling. Unknown types block canonical storage. No parent_event_id, global payment identity or transaction ordering is inferred from a textual lifecycle reference.

## Financial precision and currency metadata

Amounts accept plain decimal strings, exact Decimal values and integers. Binary float, booleans, NaN/Infinity, whitespace/grouping, scientific notation and malformed strings fail validation. Original decimal strings preserve spelling, including leading/trailing zeros. JSON numeric tokens may already have been canonicalized by JSONB/Decimal; their exact source body/file remains retained. Prefer strings when lexical representation matters. Parsing and minor-unit multiplication use Decimal with an isolated sufficiently large context; global Decimal context changes cannot round the result.

Generic/synthetic mappings require nonnegative magnitudes; adjustment events allow signed values. Internal ledger mappings explicitly permit signed observations. No debit/credit, refund polarity or net amount is inferred. Negative zero is rejected by unsigned mappings. Minor units must be exact and fit signed BIGINT. Nonzero precision below the currency exponent is quarantined. Extra trailing zeros are allowed because no value is rounded. The only rounding policy is `reject_inexact`.

The initial metadata abstraction is a deliberately limited 13-currency subset: AUD, CAD, CHF, EUR, GBP, INR and USD (2), JPY and KRW (0), BHD, KWD, OMR and TND (3). These were verified against [SIX's ISO 4217 List One](https://www.six-group.com/dam/download/financial-information/data-center/iso-currrency/lists/list-one.xml), published 2026-09-17. The source URL, retrieval date, publication date and full-source SHA-256 are retained in `currency-metadata.json`. CurrencyMetadata persists the version, code, exponent and source; mapping snapshots also pin the values. Codes are case-normalized only; aliases, unknown codes and ambiguous precision fail closed.

The metadata version denotes the reviewed snapshot, not historical currency validity at an event's date. Full ISO coverage, historical effective-date selection, and provider-specific exponent exceptions are not claimed. A provider override requires an explicitly sourced/versioned adapter and metadata policy; no undocumented exception is supplied.

## Timestamp and status interpretation

ISO 8601 timestamps must have a date, `T`, seconds and an explicit `Z` or numeric `HH:MM` offset. Invalid dates, invalid offset components, missing timezones, missing times and precision finer than microseconds are rejected/quarantined without truncating data. Original timestamp and source offset stay in the attempt output; occurred_at is UTC. FinancialEvent.ingested_at is copied from RawEvent.received_at, separate from the normalization attempt timestamp.

The generic contract assigns authorization, capture, refund, settlement and payout timestamp meanings by event type. Other generic events and synthetic providers use explicitly declared provider event creation semantics. Internal ledger timestamps mean ledger posting time. No custom provider date format is guessed; add a versioned parser before supporting another format.

Statuses are explicit versioned mappings for pending, processing, authorized, captured, completed, failed, cancelled, reversed, partially_refunded, refunded, disputed and unknown. The migration expands the existing lifecycle-status constraint while retaining every old value, including `recorded`. Unknown/missing statuses yield `unknown` and a warning; they do not imply payment success. Conflicting authorized/captured/refunded/disputed statuses and event types quarantine. The original provider status remains in the immutable output. This is source interpretation, not lifecycle reconciliation.

## References and payment identity

Identifiers remain original bounded strings in distinct namespaces with provider context supplied by the attempt. Source reference prefers an explicit transaction ID, event ID, payment reference, then ledger reference; if none exists, the record quarantines. Missing order and relevant parent references produce warnings, not fabricated IDs.

Normalization never creates CanonicalPayment from weak evidence. An operator may supply an existing `payment_reference_id` when scheduling a job. It must belong to the same tenant/provider, have a supported type (`transaction`, `event`, `payment`, `ledger`) and exactly match that typed source identifier. This explicit context is pinned in the job/provenance; accepted storage can then reuse Stage 2 EventPaymentReference and the existing canonical payment anchor. Automatic jobs have no payment identity. Reprocessing quarantine does not silently introduce one.

## Validation decisions

Every finding has a rule ID/version, safe error code, severity, field, explanation, creation timestamp, raw-event ID and attempt ID. APIs add the attempt's validation status. The rules endpoint documents the active policy. The pure transformation output/checksum excludes wall-clock timestamps and generated IDs.

| Layer | Blocking checks | Nonblocking checks |
| --- | --- | --- |
| Structural | Nonempty object, mandatory fields, supported schema, field types | None |
| Financial | Known currency, finite exact amount, sign convention, precision and overflow | None |
| Temporal | Explicit timezone, valid date/offset/precision and declared semantics | None |
| Semantic | Explicit event mapping, status compatibility, identifier types and source reference | Unknown/missing status, absent order/parent references |

Accepted records have no warnings and receive an aggregate `all_checks_passed` info finding. Accepted-with-warnings records pass every mandatory rule. Unsupported mappings/schemas and unsafe financial/temporal/semantic interpretation quarantine. Missing mandatory structure rejects. Both quarantined and rejected records are retained in the quarantine workflow for review; neither creates a FinancialEvent. Authentication remains at Stage 3/API authorization, not reinterpreted from payload fields.

```mermaid
flowchart TD
  Input[Raw payload + pinned definition] --> Structure{Required structure present?}
  Structure -->|no| Rejected[Rejected + immutable findings]
  Structure -->|yes| Schema{Supported schema and mapping?}
  Schema -->|no| Quarantined[Quarantined + immutable findings]
  Schema -->|yes| Checks[Amount / currency / timestamp / event / status / references]
  Checks --> Errors{Blocking errors?}
  Errors -->|yes| Quarantined
  Errors -->|no| Warnings{Warnings?}
  Warnings -->|yes| AcceptedWarnings[Accepted with warnings + canonical event]
  Warnings -->|no| Accepted[Accepted + canonical event]
```

## Database, versioning and reproducibility

Migration `0007_normalization` adds seven tables; `0008_normalization_guards` strengthens reference/review/outcome integrity without changing deployed history:

- **ProviderMappingVersion:** tenant/provider, adapter/schema/mapping version, immutable definition and SHA-256. Reusing a version with changed content is rejected.
- **CurrencyMetadata:** shared immutable code/exponent/version/source reference data, not tenant financial evidence.
- **NormalizationJob:** raw/provider/mapping, request UUID, operator/reason, optional explicit payment reference, pinned engine/policy/currency versions, retry state and completion timestamp.
- **NormalizationAttempt:** one result per job, monotonically increasing per-raw attempt number, outcome, canonical ID, previous attempt, exact output/hash and provenance. Raw source locks serialize concurrent attempts.
- **ValidationFinding:** append-only rule results bound to the attempt's tenant/raw/provider.
- **QuarantinedRecord:** immutable attempt/source reference with mutable review workflow status.
- **QuarantineReview:** append-only authorized review/reprocess/validated decisions with actor, reason and related job.

Composite foreign keys enforce tenant/provider/source consistency. Unique constraints enforce job request idempotency, attempt numbering and one result per job. Evidence triggers prohibit mutation/deletion/truncation of mapping, currency, attempts, findings and review history. Job inputs and quarantine source links cannot be rewritten. A database guard requires a newer accepted attempt before setting quarantine to resolved. Canonical-event links must match the attempt's source/provider. Existing Stage 2 raw/financial immutability and audit triggers remain active.

Same raw payload + mapping definition/version + engine/policy/currency versions produce the same output/hash. Explicit payment-reference context is additional pinned linkage provenance. A new request key creates a new historical attempt; a repeated request key reuses its job. Accepted reruns under identical provenance reuse the canonical event. Changed mappings/versions create new immutable canonical revisions and preserve old events. Reuse checks the previous output to detect changes under an unchanged version. Audit records compare output hashes and link previous attempts. No historical event is overwritten or automatically declared the current financial truth.

Downgrade is supported on disposable schemas. It fails rather than rewriting source evidence if Stage 4-only lifecycle statuses remain; never casually downgrade a financial-evidence database.

## Quarantine and reprocessing

Review supports only `acknowledge` and `needs_mapping`; there is no mark-valid bypass. Review leaves the failed attempt intact. Reprocess requires an authorized reason, mapping version and request key; it schedules another job against the same immutable raw event. Successful validation resolves historical quarantine records and appends `validated` review history. Failed reprocessing creates another quarantine/attempt, returns the prior record to reviewed status, and appends a validation_failed decision while retaining all earlier failures.

```mermaid
sequenceDiagram
  participant Operator
  participant API
  participant DB as PostgreSQL
  participant Worker
  Operator->>API: Inspect quarantine + findings
  Operator->>API: Review: acknowledge / needs_mapping + reason
  API->>DB: Append review, preserve failed attempt
  Operator->>API: Reprocess with new mapping version + request UUID + reason
  API->>DB: Pin new job + append reprocess decision
  Worker->>DB: Lock job and raw source
  Worker->>Worker: Rerun every applicable rule from pinned manifest
  alt All blocking checks pass
    Worker->>DB: Canonical revision + new attempt + findings + audit
    Worker->>DB: Resolve prior quarantine + validated review
  else Still invalid
    Worker->>DB: New failed attempt + quarantine, preserve original failures
  end
```

## Durable dispatch and failure recovery

A separate `normalizer` process sweeps completed Stage 3 EventRegistry handoffs without a normalization job. Unique request identity and transactional admission prevent duplicate automatic scheduling. Only active providers/tenants are admitted. Source rows predating Stage 3 are explicitly schedulable through the API. The automatic sweep intentionally uses v1; corrected versions require authorized reprocessing.

Jobs are PostgreSQL-backed, bounded by `NORMALIZATION_MAX_PENDING`. One worker processes one job at a time; scale explicitly for bounded concurrency. Workers use skip-locked claims and hold the job/source locks for the short deterministic transaction. Canonical storage, attempt, findings, quarantine changes, audit and job completion commit together. Process death rolls back and leaves the job pending, so no long-lived processing lease is required. Infrastructure exceptions schedule bounded jittered retries; exhaustion/permanent worker failures mark the job failed with a sanitized code and audit entry. Submit a new request key after fixing failed-job infrastructure. Database failure during failure recording leaves pending work recoverable.

No Redis message carries the durable normalization job. The Stage 3 Redis/queue design remains unchanged. This dispatcher is an idempotent durable sweep of the persisted Stage 3 handoff rather than a new external broker.

## API reference

All endpoints below have prefix `/api/v1` and use the existing opt-in, tenant-scoped development bearer token. Unknown/cross-tenant objects return 404. Caller-supplied tenant headers and unrestricted administrative actions are not accepted. Production multi-user RBAC/RLS remains future hardening.

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/normalization/events/{raw_event_id}` | Schedule raw source; request_key required; mapping_version defaults v1; optional reason/payment_reference_id; 202 JobView |
| POST | `/normalization/batches` | Same parameters plus 1–100 unique raw_event_ids; atomic admission; 202 jobs |
| GET | `/normalization/jobs` | Filter provider_id/status; paginated jobs |
| GET | `/normalization/jobs/{job_id}` | Pinned versions, retry status and safe error code |
| GET | `/normalization/events/{event_id}` | Attempt detail for canonical event ID or exact attempt ID |
| GET | `/normalization/history/{raw_event_id}` | Paginated attempts in per-source attempt-number order |
| GET | `/normalization/providers` | Tenant providers and registered contracts |
| GET | `/normalization/providers/{provider_id}/mappings` | Paginated immutable definitions already pinned by jobs |
| GET | `/normalization/providers/{provider_id}/schemas` | Supported deployed adapter contracts |
| GET | `/normalization/validation-rules` | Active rule IDs, versions and descriptions |
| GET | `/normalization/validation-results/{event_id}` | Paginated findings for canonical event's latest attempt, or an exact attempt ID |
| GET | `/quarantine` | Filter provider_id/status/category (structural, financial, temporal, semantic) |
| GET | `/quarantine/{record_id}` | Source reference, exact failed attempt and findings |
| GET | `/quarantine/{record_id}/reviews` | Paginated authorized resolution history |
| POST | `/quarantine/{record_id}/reprocess` | New version-pinned job; request key/mapping version/reason |
| POST | `/quarantine/{record_id}/review` | acknowledge or needs_mapping + reason; no manual validity override |
| GET | `/data-quality/summary` | Historical outcome counts, pending/failed jobs, unresolved quarantine |
| GET | `/data-quality/providers` | Paginated provider/outcome counts |
| GET | `/data-quality/errors` | Paginated rule/code/severity counts, optional provider_id |

Collection endpoints use limit 1–100 (default 50), offset and `{items,total,limit,offset}`. Errors retain `{error:{code,message}}`. Data-quality counters include historical attempts, not only the most recent result per raw record; unknown-status warnings remain distinguishable from blocking errors. Logs/audit contain IDs and safe codes, not source payloads or credentials.

## Operations and limits

Run `docker compose up -d --build --wait`. The existing migration service upgrades through 0008 before the normalizer starts. Inspect `docker compose logs normalizer`, protected jobs, quarantine and data-quality endpoints. For native execution, migrate and run `.venv/bin/python -m app.normalization.dispatcher` from backend. `--once` performs one bounded dispatch/work pass. One process has concurrency one; use `docker compose up -d --scale normalizer=2` deliberately.

Deploy mapping changes as new adapter/schema/mapping versions. Restart workers/API to load code; existing jobs keep their stored manifests. Old engine versions are not silently executed by incompatible new workers; maintain compatible implementations or explicitly create new-version jobs. Do not edit raw payloads, mapping rows or prior attempts to repair a source.

Known limits: explicitly supported currency subset, no historical currency-date logic, ISO timestamps only, no undocumented provider precision exceptions, illustrative branded mappings, development operator authentication, globally serialized admission, and no active-revision selector across canonical corrections. Consumers must not sum all historical normalized revisions. No Stage 5 consumer or reconciliation algorithm is supplied. Source retention and production deployment hardening remain the Stage 3 operational responsibilities.

See [Stage 4 verification](../runbooks/stage-4-verification.md) for actual test and smoke-check results.
