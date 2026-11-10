# Stage 3: Data ingestion engine

## Boundary and repository structure

Stage 3 accepts source evidence and makes it durably available for a future consumer. A completed event job means ingestion handoff readiness, **not normalization, financial validation, matching, or reconciliation**. No FinancialEvent is created by this layer. Stage 2 RawEvent, Tenant, Provider and tenant foreign keys are reused unchanged. No live PayPal or Visa integration exists.

| Location | Responsibility |
| --- | --- |
| `backend/app/models/ingestion.py` | Workflow, delivery, identity, outbox, replay and attempt records |
| `backend/migrations/versions/0006_ingestion.py` | Additive tables, indexes, composite tenant/provider foreign keys and evidence guards |
| `backend/app/ingestion/service.py` | Unified transactional acceptance, identity and capacity admission |
| `backend/app/ingestion/payloads.py` | CSV and decimal-preserving JSON structural parsers and fingerprints |
| `backend/app/ingestion/verification.py` | Verification interface and explicit ReconX HMAC protocol |
| `backend/app/ingestion/worker.py` | Dispatcher, leased worker, retries, checkpoint recovery and replay |
| `backend/app/ingestion/limits.py` | Bound incoming request size before multipart spooling |
| `backend/app/api/ingestion.py` | Versioned ingestion, webhook and protected operations APIs |
| `backend/app/schemas/ingestion.py` | Typed requests and public views excluding source bodies and secrets |
| `backend/tests/test_ingestion.py` | Parser, API, PostgreSQL concurrency, recovery and fault tests |

## End-to-end architecture

```mermaid
flowchart TD
  CSV[CSV upload] --> API[Authenticated import API]
  JSON[JSON file or body] --> API
  API --> Import[Immutable file + import job + outbox transaction]
  Import --> IW[Checkpointed import worker]
  WH[Webhook] --> Verify[Provider verification + structural validation]
  Verify --> Accept[Unified acceptance service]
  IW --> Accept
  Accept --> Identity[Source-specific identity + SHA-256 fingerprint]
  Identity --> TX[Transaction: registry + immutable RawEvent + delivery + job + outbox]
  Identity --> Dup[Existing identity: append delivery + increment count]
  TX --> Dispatch[Outbox dispatcher]
  Dispatch --> Queue[(PostgreSQL durable queued jobs)]
  Dispatch -. optional wakeup .-> Redis[(Redis)]
  Queue --> Worker[Leased worker]
  Redis -. hint .-> Worker
  Worker --> Ready[Completed: evidence ready for future Stage 4]
  Worker --> Recovery[Retry / recovery / dead letter]
```

## Storage and transactions

The migration adds eight tables, all with UUID identities and tenant-scoped relationships:

- **IngestionJob:** state, provider, source type, correlation ID, lifetime attempts, per-replay retry budget, generation, checkpoint, lease and processing timestamps.
- **ImportJob:** immutable original filename, SHA-256 file checksum, source bytes, parser options and format; mutable row counters and import status. Start/completion timestamps are available on its parent job.
- **EventRegistry:** provider/external identity, deterministic identity key, semantic payload hash, raw evidence/job references, first/last receipt, delivery count and processing state.
- **IngestionDelivery:** append-only accepted, duplicate, conflicting or rejected source submission; exact webhook body or import row representation, metadata, correlation and row reference.
- **OutboxEvent:** unique `(tenant_id, job_id, generation)`, availability, publication and consumption state.
- **IngestionError:** append-only row/attempt failure code, safe message and retry classification.
- **ReplayRecord:** append-only operator, reason, request key and generation.
- **ProcessingAttempt:** attempt start/end, generation and outcome; interrupted and capacity-wait attempts remain visible.

RawEvent evidence is protected by Stage 2 immutability guards. Additional triggers prohibit delivery/error/replay mutation and changes to import source bytes/options/identity. Composite foreign keys prevent tenant/provider mismatches. Registry identity has a PostgreSQL unique constraint on `(tenant_id, provider_id, identity_key)`; raw-event and job links are also unique. Admission and identity advisory transaction locks serialize competing insertion before creating evidence. The global admission lock favors correctness over peak write throughput.

Acceptance commits raw evidence, registry, accepted delivery, job and outbox together. Duplicates append a delivery and update the existing registry in the same transaction. A stable ID with a changed payload produces a persisted `conflict` delivery and HTTP 409, without replacing the original evidence. Existing Stage 2 evidence for an external event ID can be attached if its payload agrees; a conflicting older raw event is rejected.

## CSV workflow

Only plain `.csv` filenames are accepted; slash, backslash, NUL and oversized names are rejected. Files never become filesystem paths or executable content. UTF-8/BOM, unique nonempty headers, optional required/allowed columns, strict quoting and per-row field counts are checked. Values remain strings, including amount formatting and currency case. A row's payload is its header/value object; the entire original file remains available in protected PostgreSQL storage.

Field-count errors reject only that row. Broken multiline quoting makes subsequent record boundaries unknowable: retain the file, report the malformed row, and stop parsing that remainder for operator repair. Header and file-level errors reject the submission or terminate its job. Python CSV's field-size guard also bounds individual parsed fields.

Import source bytes are bounded by `INGESTION_MAX_UPLOAD_BYTES`. CSV rows are iterated and committed in `INGESTION_CHUNK_ROWS` groups with outcomes, counters and checkpoint atomically. On retry, parsing skips the committed checkpoint. This bounds transaction size; source bytes remain in memory, and each resumed chunk scans preceding rows. It is not an unlimited streaming/object-storage importer.

## JSON workflow

Supports a nonempty object, array of events, or an object with a configured top-level `records_key` array. Decimal numbers are parsed/serialized without binary floating-point conversion. Duplicate keys, invalid UTF-8, nonfinite numbers, invalid syntax and empty/oversized arrays are rejected. Non-object or empty-object members produce individual rejected outcomes. No provider-specific mapping or financial interpretation occurs.

Whole-file original bytes are retained. Individual JSON row bodies are deterministic representations; whitespace at row level is not preserved. JSON files are parsed in memory within the upload/batch bounds. Webhook original UTF-8 bodies remain in delivery evidence, with BOM stripping only where Stage 2 raw-body hashing requires it.

```mermaid
sequenceDiagram
  participant Client
  participant API
  participant DB as PostgreSQL
  participant Worker
  Client->>API: CSV multipart / JSON body or file
  API->>API: Bound size, validate filename and initial structure
  API->>DB: Commit source bytes + import job + outbox
  API-->>Client: 202 job reference
  Worker->>DB: Claim job and durable lease
  loop Bounded row chunks
    Worker->>Worker: Parse rows, preserve values, fingerprint
    Worker->>DB: Registry + raw + delivery + child outbox OR row error
    Worker->>DB: Commit counters and checkpoint with rows
  end
  Worker->>DB: Complete import, with warnings if rows rejected
```

## Event identity and duplicate rules

Identity is deliberately source-specific:

1. Configured provider event ID, if present.
2. Configured stable business ID, when the operator knows it uniquely identifies an event.
3. For imports, exact file checksum plus row number: reimporting the same bytes deduplicates that row, while two identical rows at different positions remain distinct.
4. Verified transport identity when the verification protocol supplies one.
5. Payload fingerprint **only when explicitly enabled by policy**.
6. Otherwise a new submission UUID: identical payloads alone do not prove duplicate financial events.

Keys are SHA-256 hashes of the rule namespace and identity. Fingerprints sort object keys and preserve decimal values; they do not trim strings or normalize financial fields. Different decimal spellings may have distinct fingerprints. Edited/reformatted files without stable event identifiers are new sources. IDs supplied in body tenant fields never select the tenant.

## Webhook verification and acknowledgment

`POST /api/v1/webhooks/{provider_id}` resolves provider and tenant from server-owned database records. Inactive providers/tenants are rejected. Unknown or missing verifier policies fail closed. The `WebhookVerifier` interface supports future provider algorithms without claiming compatibility with PayPal or Visa.

The built-in `reconx_hmac_sha256` is an explicit **ReconX protocol**. Send `X-ReconX-Timestamp` (Unix seconds) and `X-ReconX-Signature` (hex HMAC-SHA256 over `timestamp + '.' + original_body`). Its environment-referenced secret must have at least 32 characters. Default age tolerance is 300 seconds, capped at 900. Valid signed transport identities are retained in registry identity when no stronger source identity exists. Old signed requests fail timestamp validation; repeated valid deliveries reuse identity. Re-signing a record without stable identity can represent a new event.

Example `.env` policy (replace UUID; keep secret values out of policy JSON and all `VITE_` settings):

```dotenv
WEBHOOK_POLICIES={"provider-uuid":{"mandatory":true,"verifier":"reconx_hmac_sha256","secret_env":"RECONX_GENERIC_SECRET","event_id_field":"event_id","max_age_seconds":300}}
RECONX_GENERIC_SECRET=<random-secret-of-at-least-32-characters>
```

Compose loads `.env` into the backend and ingestion processes, so referenced secret variables are available there. Native processes must export them. Optional `business_id_field` and `fingerprint_identity` are server-controlled policies. `mandatory=false` without a verifier is permitted only in development/test. Do not enable fingerprint identity unless source semantics justify it.

```mermaid
sequenceDiagram
  participant Source
  participant API
  participant Verifier
  participant DB as PostgreSQL
  Source->>API: Signed original JSON bytes
  API->>DB: Resolve provider and active tenant
  API->>Verifier: Body + signature + timestamp + server policy
  Verifier-->>API: Verified transport identity or reject
  API->>API: Parse structural JSON, determine source identity
  API->>DB: Transactional raw + registry + delivery + outbox
  DB-->>API: Commit successful
  API-->>Source: 202 accepted / 200 duplicate / 409 conflict
```

Invalid payloads return 422; invalid signature/timestamp returns 401; missing verification configuration or temporary infrastructure failure returns 503; oversized bodies return 413. No success response precedes commit. Authentication failures and pre-admission invalid bodies are deliberately not stored as trusted financial evidence and are outside persisted delivery metrics.

## Outbox, queue and concurrency

PostgreSQL is the durable background queue, an equivalent architecture to a broker-backed task queue. Redis Pub/Sub is only an optional wakeup hint; no correctness depends on Redis message persistence. Dispatcher publication is the transactional transition of the outbox to `published` and job to `queued`. Only after commit is a Redis hint sent. A crash before commit rolls back publication; a crash afterward leaves a claimable durable job. There is no broker publish/DB-commit loss window.

Dispatcher and worker claims use `FOR UPDATE SKIP LOCKED`; stale generations are consumed without execution. Claims persist an attempt, lease and consumed outbox atomically. Workers fence stale attempts with current state and attempt number. Concurrent dispatcher locking skips busy jobs to avoid lock inversion. One worker container runs one job at a time; scale deliberately with `docker compose up -d --scale worker=2` for bounded concurrency of two. Each worker has a separate heartbeat thread so long imports keep liveness updated.

`INGESTION_MAX_PENDING` bounds event jobs and import jobs in separate pools (at most twice that limit overall), avoiding admission starvation. Imports encountering full event capacity commit prior row progress and defer without consuming the transient-failure retry budget; child event jobs can drain. Terminal/history/evidence storage is not bounded by queue capacity and needs an operational retention/archive policy.

```mermaid
flowchart LR
  Pending[Pending outbox] --> Dispatch[Dispatcher transaction]
  Dispatch --> Published[Published outbox + queued job]
  Published --> Claim[Worker durable claim + lease + attempt]
  Claim --> Consumed[Consumed outbox + processing job]
  Consumed --> Chunk[Commit checkpoint or handoff readiness]
  Chunk --> Completed[Completed job + finished attempt]
  Dispatch -. after commit .-> Hint[Redis wakeup]
  Hint -. optional .-> Claim
```

## Retry, dead letter and Recovery Manager

Database/interface/connection/timeout/OS failures are retryable; payload and permanent processing failures are terminal. Bounded exponential delay uses jitter in `[0.5, 1]` times the capped delay, with configurable base, cap and maximum attempts. Attempts/errors are durable and exception details are sanitized. Import row validation errors are tracked separately without retrying valid committed rows.

Recovery sweeps find expired processing leases under skip-locked row locks. They record interrupted attempts and schedule the next outbox generation or dead-letter after exhaustion. A worker holds the job lock while committing a chunk, preventing recovery from reclaiming live work in that transaction. If PostgreSQL is unavailable during failure recording, the committed lease survives for later recovery. Pending outbox rows are naturally redispatched by the next dispatcher sweep.

Authorized replay requires a terminal job, reason and client-generated UUID `request_key`. The original identity/source, row checkpoint and lifetime attempt count stay unchanged. Replay increments generation, resets the bounded retry budget, creates a ReplayRecord and new outbox atomically. Repeating the same request key returns the original replay record. Completed imports retain their checkpoint; replay resumes pending work rather than importing already committed rows again. Reimport an original file to create a separate import/delivery history. Failed child events are replayed using their own event/job endpoint.

```mermaid
flowchart TD
  Processing --> Success[Completed]
  Processing --> Failure{Failure classification}
  Failure -->|Permanent or exhausted| DL[Dead letter + terminal reason]
  Failure -->|Transient, budget available| Retry[Retry pending + jittered availability]
  Retry --> Outbox[New outbox generation]
  Outbox --> Processing
  Expired[Expired worker lease] --> Failure
  DL --> Operator[Authorized replay: reason + request key]
  Operator --> History[Append replay record; retain identity and evidence]
  History --> Outbox
```

## API reference and tenant scope

All paths use `/api/v1`. Import/operational/replay endpoints use the existing opt-in single-tenant development bearer token. Cross-tenant object references return 404; caller tenant headers are rejected. This is a development/operator boundary, not production RBAC or multi-user authentication. Webhooks use their provider verifier instead of the operator token.

| Method | Path | Input / result |
| --- | --- | --- |
| POST | `/ingestion/csv` | Multipart `provider_id`, `file`, optional JSON `options` with required/allowed columns; 202 JobView |
| POST | `/ingestion/json` | Query `provider_id`, optional `records_key`; JSON body or multipart `file`; 202 JobView |
| GET | `/ingestion/jobs` | Filter status, provider_id, source_type |
| GET | `/ingestion/jobs/{id}` | Job with import counters, checkpoint and timestamps |
| GET | `/ingestion/jobs/{id}/errors` | Safe row/attempt error history |
| GET | `/ingestion/jobs/{id}/events` | Accepted/duplicate/conflicting event references |
| GET | `/ingestion/jobs/{id}/attempts` | Processing attempt history |
| POST | `/webhooks/{provider_id}` | Verified JSON; Accepted with event_id, job_id, outcome |
| GET | `/ingestion/events` | Filter status, provider_id |
| GET | `/ingestion/events/{id}` | Registry view, no raw source |
| GET | `/ingestion/events/{id}/deliveries` | Delivery metadata, no raw source |
| POST | `/ingestion/jobs/{id}/replay` | `{request_key: UUID, reason: string}`; 202 ReplayView |
| POST | `/ingestion/events/{id}/replay` | Same replay contract |
| GET | `/ingestion/dead-letter` | Terminal jobs |
| GET | `/ingestion/health` | Database/Redis/worker health |
| GET | `/ingestion/metrics` | Persisted delivery counts, failures, retries, average latency, depth, import completion rate |
| GET | `/ingestion/queue-status` | State counts, Redis availability, heartbeat and latest success |

All collection endpoints use `limit` (1–100, default 50), `offset` and `{items,total,limit,offset}`. Errors use the existing `{error:{code,message}}` structure. Structured application logs include event/job/correlation IDs without bodies, credentials or infrastructure exception text. Heartbeat health indicates at least one worker process is alive; it does not prove every replica or job is healthy. Queue depth excludes currently processing jobs. Latency is receipt-to-completion, not a histogram.

## Operations and failure scenarios

1. Copy `.env.example` to `.env`, set a private PostgreSQL password, then run `docker compose up -d --build --wait`. The one-shot `migrate` service applies migrations before background processes start. Existing PostgreSQL volumes retain their credentials: do not change passwords or delete evidence volumes to resolve startup failures.
2. Provision a tenant and configure the Stage 2 development token as described in README. Create an active provider through the existing provider API. Recreate backend and background services after changing configuration.
3. Submit an import, inspect its job/errors/events, and check queue metrics. Inspect logs with `docker compose logs worker dispatcher recovery`.
4. Redis outage: polling continues against PostgreSQL; monitor `redis_available`, restore Redis, and do not replay already completed events just to restore notifications.
5. Worker crash: restart worker; recovery waits for lease expiry, then retries from the last committed checkpoint. Do not manually rewrite registry identity or raw evidence.
6. Database outage: webhook callers receive 503 and retry; committed outboxes/leases recover after database returns. An ambiguous client disconnect after commit is safe to resend when stable source identity is present.
7. Dead letters: inspect errors/attempts, fix the infrastructure or source policy, then POST replay with a reason and a stable request key. Immutable malformed files require a corrected new import.
8. Saturated queue: receive 503 with Retry-After for new event/import admission; duplicate known deliveries are still recorded. Increase capacity only after assessing worker/database resources.
9. Backup PostgreSQL source evidence and workflow tables together. Restrict database access and encrypt infrastructure storage/backups. Public workflow APIs do not expose source bytes; privileged database access is needed for audit extraction.

Native operation: run `alembic upgrade head` from `backend`, start Redis, then run `python -m app.ingestion.worker dispatcher`, `worker`, and `recovery` in separate processes alongside Uvicorn. Export referenced webhook secrets in those processes.

## Validation and limits

See [Stage 3 verification](../runbooks/stage-3-verification.md) for executed checks. Tests use isolated PostgreSQL schemas, real Redis connectivity, and deterministic injected dependency/crash failures. They verify transactional rollback, concurrent duplicate deliveries, immutable source evidence, partial imports and checkpoints, retry exhaustion, stale worker fencing, replay idempotency, operator tenant isolation, and no acknowledgment on commit failure.

Remaining operational limits: bounded in-memory uploads/JSON parsing, repeated CSV checkpoint scans, no object storage/retention automation, no production authentication/RBAC/RLS or provider-specific verifier, no automatic provider backfill, and no normalization consumer. Terminal source/file parse errors require operator repair. Redis interruption is safe because it is not the durable queue. Fault injection is not a network-partition or host-power-loss certification. Stage 4 remains unimplemented.
