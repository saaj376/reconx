# Provider adapters and PayPal Sandbox

Stage 8 implementation; live acceptance is pending. See the [verification report](runbooks/stage-8-verification.md).
Stage 9 has not been started. This implementation does not connect to production PayPal or initiate money movement.

## Architecture

`app/connectors/base.py` defines acquisition capabilities and the read-only adapter contract.
`registry.py` resolves provider adapters. The PayPal client uses the official Sandbox REST origin;
production/custom origins and redirects are rejected. Visa declares no operational capabilities.
CSV, JSON and internal-ledger registry entries direct callers to the existing authorized Stage 3
file-ingestion boundary. File parsing, deterministic normalization and reconciliation are not duplicated.

Connection records reference `env:PAYPAL_SANDBOX`. Secrets are `SecretStr` settings loaded from
process environment/root `.env`, never database columns, API fields or frontend storage. There is
one server-managed credential slot, globally assigned to one tenant/provider connection. Additional
accounts require additional server-managed secret references and a resolver; clients cannot supply
arbitrary environment names. Rotating credentials means updating the local environment and restarting
backend/worker processes. The provider core remains independent of PayPal response field names.

The existing opt-in development operator authorization remains mandatory for management and evidence
APIs. Tenant identity is server-configured, not selected by a request body/header. No production
identity/RBAC is claimed. The webhook uses a server-configured connection UUID and official remote
signature verification rather than the operator bearer token.

`ProviderConnection` tracks source, tenant, environment, status, capabilities and synchronization
watermark. `ProviderSync` is the durable queue/checkpoint. `ProviderSourcePage` preserves the complete
original response body, decoded payload, endpoint, retrieval time, requested range and adapter version.
`ProviderWebhookAudit` preserves verification outcomes and wire hashes, including failed verification.
Migration `0012_provider_connections` adds these four tables and immutability triggers on evidence/audit.
Existing financial-source tables and earlier migrations remain unchanged.

## Capability matrix

Capabilities describe adapter implementations; they do not certify account entitlement or live access.
OAuth success proves credential validity, not permission for every Reporting endpoint.

| Provider / operation | Implemented path | Live status |
| --- | --- | --- |
| PayPal OAuth | POST `/v1/oauth2/token`, client credentials | Pending credentials |
| Transaction Search | GET `/v1/reporting/transactions`, bounded pagination | Pending credentials/activity |
| Orders | GET `/v2/checkout/orders/{id}` | Pending existing order ID; raw evidence only |
| Authorizations | GET `/v2/payments/authorizations/{id}` | Pending existing authorization ID |
| Captures | GET `/v2/payments/captures/{id}` | Pending existing capture ID |
| Refunds | GET `/v2/payments/refunds/{id}` | Pending existing refund ID; no refund initiation |
| Balances | GET `/v1/reporting/balances` | Pending reporting access; raw evidence only |
| Webhook verification | POST `/v1/notifications/verify-webhook-signature` | Pending registered webhook and actual signed delivery |
| Balance/net and daily summaries | Official endpoints reviewed; not enabled | Sandbox product/scopes unverified |
| Settlement reporting | Not declared | No complete native settlement source established |
| Payout retrieval | Not declared | Not integrated |
| Visa | No capabilities | No selected official product or credentials |
| CSV/JSON/internal ledger | Existing authorized ingestion and normalization | Regression-tested |

The current official [Reporting schema](https://developer.paypal.com/api/transaction-search/v1/schema.json)
lists `get-balance-net-summary` and `get-daily-summary` with separate reporting scopes and `from_date` /
`to_date` parameters. They are not enabled without confirmed Sandbox access and a usable schema.
Balances and accounting summaries cannot be promoted into settlement/payout evidence. No settlement
batch, bank receipt, fee agreement, ledger journal or payout is invented from a balance response.

## Setup

1. Open the [PayPal Sandbox applications dashboard](https://developer.paypal.com/dashboard/applications/sandbox).
   Create/select a Sandbox REST app associated with the intended Sandbox business account.
   Ensure Transaction Search/Reporting access is enabled for that app/account. Changes may take time
   to become available. Use existing sandbox activity; ReconX never creates payments/refunds/payouts.
2. Fill in the placeholders already added to local root `.env`. Keep this file private and uncommitted.
   Use Sandbox credentials, not live credentials. Restart processes after changes.
3. Start dependencies and apply migrations:

   ```bash
   docker compose up -d postgres redis
   cd backend
   .venv/bin/alembic upgrade head
   ```

4. Provision a tenant if one does not exist:

   ```bash
   .venv/bin/python -m app.cli provision-tenant --slug sandbox-ops --name 'Sandbox operations'
   ```

   Configure `DEV_API_ENABLED=true`, the returned `DEV_TENANT_ID`, and a unique `DEV_API_TOKEN`
   of at least 32 characters in `.env`. Reuse an existing authorized tenant if already configured.
   Development access is prohibited outside development/test environments.
5. Start the API and workers using Compose:

   ```bash
   docker compose up -d --build --wait
   ```

   For local processes, start Uvicorn, the existing ingestion dispatcher/worker/normalizer and
   `python -m app.ingestion.worker provider-sync`. Reconciliation, financial-integrity and assessment
   worker modes remain available. A sync is asynchronous and does not itself invent a reconciliation
   target or authorize an ML model. The live smoke below exercises those stages explicitly.
6. Create a native source using protected `POST /api/v1/providers`:

   ```json
   {"name":"paypal-sandbox","provider_type":"paypal","adapter_type":"paypal","configuration_version":1}
   ```

   Do not reuse a synthetic/test provider: this boundary rejects synthetic sources for live connections.
7. Open `/providers`, enter the existing development operator token, and create a connection with the
   provider UUID. The token stays in React memory; it is not written to local/session storage.
   Client credentials are entered in local `.env`, not sent through the browser or stored in PostgreSQL.
   Test connectivity, then queue a sync. Empty dates request an incremental run; explicit dates define
   an initial/historical run. Inspect sync counters, checkpoints and source records in the same page.
8. Add the returned connection UUID as `PAYPAL_WEBHOOK_CONNECTION_ID`. Register a publicly reachable
   HTTPS listener for `/api/v1/webhooks/paypal` in the same Sandbox REST app. Set the actual registered
   webhook ID as `PAYPAL_WEBHOOK_ID`, then restart API/worker processes. A public listener/reverse proxy
   is an operator deployment step; localhost alone is not reachable by PayPal.

## Environment variables

| Variable | Meaning |
| --- | --- |
| `PAYPAL_CLIENT_ID` | Sandbox REST client ID; treated as a secret |
| `PAYPAL_CLIENT_SECRET` | Sandbox REST client secret |
| `PAYPAL_BASE_URL` | Exactly `https://api-m.sandbox.paypal.com` |
| `PAYPAL_WEBHOOK_ID` | Webhook ID registered to the Sandbox application |
| `PAYPAL_WEBHOOK_CONNECTION_ID` | Server-controlled connection UUID for webhook tenant routing |
| `PROVIDER_SYNC_MAX_PENDING` | Global pending/running sync admission budget, default 100 |
| `DEV_API_ENABLED`, `DEV_API_TOKEN`, `DEV_TENANT_ID` | Existing development authorization |
| Existing PostgreSQL/Redis settings | Durable queue, migration and worker dependencies |

Do not prefix credentials with `VITE_`. Compose supplies backend and worker settings through existing
`env_file: .env`. The source API responses may include personal financial data and are available only
under the existing authorized operator boundary. Transport logs are limited to warnings; provider error
bodies/headers are never copied into public error messages or sync error details.

## APIs

All paths below start with `/api/v1`. All management operations require the existing bearer token.
Responses omit credential references and secret values. Full request/response schemas are in `/docs`.

| Method | Path | Behavior |
| --- | --- | --- |
| POST / GET | `/provider-connections` | Create / list authorized connections |
| GET / PATCH | `/provider-connections/{id}` | Inspect / rename configuration |
| POST | `/provider-connections/{id}/test` | OAuth validation; webhook configuration indicator |
| POST | `/provider-connections/{id}/disconnect` | Disconnect; pause pending/running syncs |
| POST | `/provider-connections/{id}/reconnect` | Reconfigure connection; paused jobs require explicit resume |
| POST | `/provider-connections/{id}/sync` | Queue acquisition; request UUID required |
| GET | `/provider-connections/{id}/syncs` | Paginated sync history |
| POST | `/provider-connections/{id}/syncs/{sync_id}/pause` | Pause at a committed page boundary |
| POST | `/provider-connections/{id}/syncs/{sync_id}/resume` | Resume paused/failed job at checkpoint |
| GET | `/provider-connections/{id}/syncs/{sync_id}/pages` | Paginated original response evidence |
| GET | `/provider-connections/{id}/records` | Paginated raw/canonical/matching/financial/trust/anomaly explorer |
| POST | `/webhooks/paypal` | Remote signature verification and durable ingestion |

Example transaction synchronization:

```json
{"request_key":"<new UUID>","start":"2026-11-01T00:00:00Z","end":"2026-11-02T00:00:00Z","kind":"transactions"}
```

For lifecycle retrieval set `kind` to `order`, `authorization`, `capture` or `refund` and provide
`resource_id`. For balances use `kind: "balances"` without a resource ID. Original orders/balances
are persisted as source pages with a warning counter because they are not a single canonical financial
event. No write operation to Orders, Payments or Payouts exists in this adapter.

## Synchronization and recovery

Ranges must be increasing, timezone-aware, historical and at most 31 days. Transaction Search requests
`fields=all`, `balance_affecting_records_only=N`, page size 100 and explicit page numbers. The adapter
also supports page sizes 1–500 and documented status codes D/P/S/V. Invalid/oversized pagination fails
explicitly; it does not silently truncate. Reporting results can lag activity by hours. Initial default
range is one day ending three hours before now. Incremental runs overlap the successful end watermark
by three hours to catch late updates. For very old watermarks, explicitly catch up in <=31-day windows.

A worker locks the connection and one job with `SKIP LOCKED`, fetches one bounded response and commits
page evidence, Stage 3 registry/outbox, counters and next-page checkpoint atomically. No HTTP request
performs a large synchronous sync. A process death rolls back its entire current page; another worker
can resume immediately after PostgreSQL releases the lock. Completed pages remain committed. OAuth
expiry is tracked with a safety margin, cached in bounded process-local credential slots shared across page clients and refreshed once on a 401.
Only read-only fetches and signature verification are sent; there are no money-movement retries.

Timeouts, transport errors, 429, upstream 5xx and temporary database/admission errors retry with bounded
backoff, honoring bounded numeric `Retry-After`. Each page gets at most five attempts; failures preserve
the checkpoint and safe error code. Auth/permission/schema failures are terminal until explicitly
resumed after repair. `failed` counts failed attempts, not confirmed lost financial records. `accepted`
and `duplicates` count primary source records; fee components are separate ingestion observations and
do not inflate those primary-record counters. Rejected/unusable primary records remain in source pages.
Unsupported normalization is visible in quarantine, separately from acquisition acceptance counters.

Repeated identical API records use a deterministic source identity and preserve delivery history.
Changed response content creates a new immutable observation. Native normalization mappings additionally
serialize provider-resource/event-type/lifecycle-status identity: repeated financial observations across
API/webhook sources are quarantined with `duplicate_resource_observation`; conflicting amounts/currencies
are quarantined with `conflicting_resource_observation`. Their raw evidence remains available. Pending
and completed lifecycle states are distinct observations; failed/pending states remain ineligible under
existing reconciliation rules. Independent refunds have their own resource IDs. No arrival order overwrites
canonical history. Transaction Search does not promise a fixed upstream snapshot: use closed reporting
windows and repeat overlapping runs; deduplication is not a claim of completeness for mutable page sets.

## Webhooks

The listener sends the parsed event, configured webhook ID and five supported PayPal transmission
headers to the official `/v1/notifications/verify-webhook-signature` endpoint. It never downloads a
caller-supplied certificate URL locally. No invented HMAC/CRC algorithm is used.
Missing metadata, malformed payloads and invalid signatures return 400; temporary verification failures
return 503 so PayPal can retry. Accepted events return 202 only after commit; identical duplicates return
200, identity/content conflicts return 409. A successful remote verification is audited separately from
schema acceptance. Original wire content/hash is retained in immutable delivery evidence; the RawEvent
contains a pinned schema envelope. Source pages retain the exact HTTP response for API acquisition.

Native v2 mappings cover `PAYMENT.CAPTURE.COMPLETED`, `.PENDING`, `.DECLINED`, `.REFUNDED`,
`PAYMENT.AUTHORIZATION.CREATED` and `.VOIDED`. The documented legacy `.DENIED` name is recognized,
but incompatible legacy v1 resource structures fail normalization rather than being interpreted as v2.
`CUSTOMER.DISPUTE.CREATED` / `.UPDATED` and other unsupported events are retained and quarantined;
a dispute is not automatically a financial chargeback. Delayed/out-of-order deliveries preserve source
time and receive time; they do not overwrite later observations. Existing Stage 3 replay and Stage 4
quarantine/reprocess APIs retain audit history and do not create duplicate canonical revisions.

## Normalization

Native schemas are distinct from `paypal-synthetic-v1`. Declarative definitions and resource-identity
policy are pinned in existing mapping manifests. All money uses existing exact Decimal/minor-unit
validation. Binary floats, unsupported currency precision and missing mandatory fields fail closed.

| Source | Canonical interpretation |
| --- | --- |
| Reporting T0006 / T0007 | Capture observation, original signed amount preserved |
| Reporting T1107 | Refund observation, original signed amount preserved |
| Other reporting codes | Quarantine pending explicit reviewed mapping |
| v2 authorization/capture/refund resource | Distinct authorization/capture/refund event; original resource ID retained |
| Explicit `fee_amount` / `seller_receivable_breakdown.paypal_fee` | Separate processing-fee observation with derived-component provenance |
| Missing fee/net/gross | Remain absent; no subtraction, inference or invented zero |
| Order | Source evidence; no promotion of order total to captured money |
| Balance | Source evidence; no settlement/payout/ledger creation |
| Dispute notification | Source evidence/quarantine; no automatic chargeback |

Provider event ID, transaction/resource ID, related order and supplied parent references are preserved
with their own namespaces. The API-acquisition event identity is a local versioned observation identity,
not an invented PayPal webhook ID. Full payloads retain payer/merchant details and original financial
strings even when no canonical field exists. Refund parent fields are used only when explicitly present;
no parent is guessed from matching amounts or arrival order. Raw source time, ingestion time, adapter
version, schema and manifest hash remain available through existing normalization provenance/history.

## Existing financial intelligence

The acquisition path ends at the existing Stage 3 durable queue. The normalizer dispatches completed
ingestion records as before. Reconciliation requires explicit source/target selection and existing policy;
no balance or repeated provider observation serves as an invented independent target. Financial integrity
requires the original Stage 6 evidence. Trust retains its five dimensions and financial gates. API records
currently retain conservative batch provenance under the unchanged Stage 7 evaluator; OAuth does not
silently turn them into HIGH_TRUST. Real verified webhooks use existing authenticated webhook provenance.
Rule/statistical detection executes the existing Stage 7 engine, including insufficient-population results.
ML inference requires a suitable population, labelled release evaluation and explicitly activated version;
this stage does not train or activate a model on a small Sandbox sample to force a success result.

## Verification commands

From the repository root (runner loads `.env` without printing secrets):

```bash
RUN_DB_TESTS=1 backend/.venv/bin/python backend/tests/run_stage8.py -q
npm --prefix frontend test
npm --prefix frontend run build
```

Isolated HTTP contract fixtures are explicitly labelled and never presented as live evidence. Live tests
use real network calls and fail for configured invalid credentials/permissions rather than substituting
mock data:

```bash
RUN_PAYPAL_LIVE=1 PAYPAL_REQUIRE_RECORDS=1 \
  backend/.venv/bin/python backend/tests/run_stage8.py tests/test_paypal_live.py -q
```

Optional test environment values: `PAYPAL_TEST_START`, `PAYPAL_TEST_END` (aware ISO timestamps),
`PAYPAL_TEST_ORDER_ID`, `PAYPAL_TEST_AUTHORIZATION_ID`, `PAYPAL_TEST_CAPTURE_ID`,
`PAYPAL_TEST_REFUND_ID`, `PAYPAL_TEST_CONNECTION_ID` (also set `RUN_DB_TESTS=1` for the live pipeline).
Missing resource IDs skip only those resource-specific tests. A 200 empty search proves access, not
actual-record acceptance. `PAYPAL_REQUIRE_RECORDS=1` requires nonempty actual data.

For live signature validation set `PAYPAL_TEST_SIGNED_WEBHOOK_FILE` to a private local JSON file with
`event` (actual delivered event) and `headers` (actual PayPal transmission headers). Do not commit this
file or copy personal financial records into public reports. A simulator notification is not a replacement
for proof from an actual signed Sandbox delivery associated with the configured webhook.

The explicit live pipeline smoke (from `backend/`) persists actual source data and executes the existing
financial services without creating a counterparty:

```bash
.venv/bin/python -m app.connectors.live_smoke <connection UUID> \
  --start 2026-11-01T00:00:00+00:00 --end 2026-11-02T00:00:00+00:00
```

It requires at least one real normalized record, limits selection to 2000 events, and reports counts and
run IDs. Use existing Stages 5–7 APIs for independent-ledger matching and complete source-specific
verification. An optional `--model-version-id` executes inference only for an already authorized active
model version and compatible population. No financial-success status is forced.

## Visa foundation

Visa authentication and data access depend on the selected official product and project entitlement.
The [official API overview](https://developer.visa.com/resources/working-with-visa-apis) describes Sandbox,
Certification and Production environments. Product-specific two-way TLS or API-key/shared-secret
requirements must be selected from that product's official contract; no universal Visa financial API is
invented. No selected product/access exists in this checkout, so the registry foundation has zero
capabilities and rejects authentication/retrieval. No merchant acquiring, settlement, payout or issuer
record integration is claimed. Configure product ID, approved Sandbox endpoint, required certificates
and keys only after the relevant official product is identified; add documented contract fixtures then.

## Official references

- [PayPal OAuth](https://developer.paypal.com/api/rest/authentication/)
- [Transaction Search and balances](https://developer.paypal.com/api/transaction-search/v1/)
- [Reporting OpenAPI contract](https://developer.paypal.com/api/transaction-search/v1/schema.json)
- [Payments v2](https://developer.paypal.com/api/payments/v2/)
- [Orders v2](https://developer.paypal.com/api/checkout-orders/v2/)
- [Webhook integration and verification](https://developer.paypal.com/api/rest/webhooks/rest/)
- [Webhook event names, including v1/v2 distinction](https://developer.paypal.com/api/rest/webhooks/event-names/)
- [Transaction event codes](https://developer.paypal.com/docs/transaction-search/transaction-event-codes/)
