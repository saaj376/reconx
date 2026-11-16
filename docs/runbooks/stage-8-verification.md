# Stage 8 implementation and verification report

Initial implementation verification: 2026-11-16. Updated testing status: **2026-11-17 IST**.
**Stage 8 live acceptance is not complete.** Actual Sandbox OAuth works; Transaction
Search and balances return HTTP 403. Webhook ID and the native Sandbox connection are
configured. The public receiver is reachable; simulator events are rejected by signature
verification. No genuine signed Sandbox event has been accepted yet.

Later stages are tracked separately in [implementation status](../implementation-status.md).
See the [current PayPal test procedure and results](paypal-sandbox-testing.md).

## Implemented and exercised

- Reusable read-only adapter/capability registry; Visa foundation declares zero live capabilities.
- Official PayPal Sandbox OAuth client credentials, bounded process-local token cache, expiry refresh
  and one 401 refresh; production/custom origins and redirects rejected.
- Transaction Search date windows, explicit pagination, status/page-size adapter parameters, immutable
  source-page evidence and source endpoint/retrieval metadata. Read-only Orders, authorizations,
  captures, refunds and balances retrieval. No money-movement endpoints.
- Tenant-scoped connection APIs, async PostgreSQL sync queue, page/checkpoint atomicity, bounded
  retry/rate-limit scheduling, pause/resume, disconnect/reconnect and original-record explorer.
- Official remote webhook signature verification request, invalid/malformed/unavailable audit,
  durable acknowledgments, duplicate/conflicting delivery handling and retained wire evidence.
- Native version-pinned mapping schemas separate from synthetic fixtures; exact money, supplied
  fees only, lifecycle/reference preservation, missing-field and unknown-code quarantine.
- Cross-source resource lifecycle identity prevents API/webhook copies creating another financial
  effect; conflicting resource values remain quarantined with evidence. Pending/completed/refund
  events remain separate, regardless of arrival order.
- React `/providers` page uses actual protected APIs for connections, OAuth test, sync controls/history
  and raw/canonical/reconciliation/financial/trust/anomaly inspection. Credentials are entered only
  in the local backend environment, never browser state or database. Operator token stays in memory.
- Existing Stages 3–7 executed against real PostgreSQL/Redis with labelled HTTP contract fixtures:
  raw persistence -> queue -> normalization -> deterministic unmatched reconciliation -> existing
  financial verification -> five trust dimensions -> existing rule/statistical anomaly engine.
  No independent ledger/settlement was fabricated to force a successful financial result.

## Actual checks

| Check | Result |
| --- | --- |
| Full backend regression, real PostgreSQL/Redis | **521 passed, 9 live tests skipped**, 53.909 s |
| Final provider database suite after explorer fix and additional lifecycle/tenant checks | **8 passed** |
| Isolated adapter HTTP/normalization contracts | **20 passed** |
| Frontend Vitest | **13 passed**, 3 files |
| Frontend TypeScript/Vite production build | Passed |
| Fresh upgrade, downgrade/re-upgrade, schema/FK/index synchronization | Passed in full backend suite |
| Local development DB upgrade | `0012_provider_connections (head)` |
| Local `alembic check` | No new upgrade operations detected |
| Docker Compose build/start | Passed; API/frontend/dependencies ready, existing workers and provider-sync running |
| HTTP `/providers`, `/health`, `/health/database`, `/openapi.json` | 200 |
| Unauthenticated provider management | 404 under the currently disabled development API, as designed |
| OpenAPI provider-management and PayPal-webhook routes | Present |
| Whitespace check | `git diff --check` passed |

The final full suite includes the explorer query correction, asynchronous signature-verification
handoff, delayed lifecycle ordering, source immutability, cross-tenant foreign-key rejection and the
live-smoke orchestration using explicitly labelled contract acquisition. The final eight-case provider
DB suite also passed independently. Reports: [full backend JUnit](../../reports/tests/stage-8-backend.xml),
[provider DB JUnit](../../reports/tests/stage-8-provider-sync.xml).

A pre-existing Starlette/httpx deprecation warning remains. Docker used its classic builder because
buildx is unavailable. Neither caused failed checks. Earlier audit-era tests with old hardcoded table
counts were updated from 59 to 63 application tables (64 including Alembic); financial assertions were
not weakened. Initial sandbox-restricted attempts could not access the database; the reported passing
runs used the actual local PostgreSQL/Redis configuration loaded without printing credentials.

## Live API evidence — explicitly pending

| Official endpoint | Actual live call made? | Returned actual records? |
| --- | --- | --- |
| POST `/v1/oauth2/token` | Actual Sandbox call succeeded | OAuth verified |
| GET `/v1/reporting/transactions` | Actual call returned HTTP 403 | Permission denied; no records or live pagination verified |
| GET `/v2/checkout/orders/{id}` | No | Not established |
| GET `/v2/payments/authorizations/{id}` | No | Not established |
| GET `/v2/payments/captures/{id}` | No | Not established |
| GET `/v2/payments/refunds/{id}` | No | Not established |
| GET `/v1/reporting/balances` | Actual call returned HTTP 403 | Permission denied; balance data unavailable |
| POST `/v1/notifications/verify-webhook-signature` | Simulator reached receiver and was rejected | Genuine signed-delivery acceptance not established |
| GET `/v1/reporting/get-balance-net-summary` | No; not enabled | Unsupported until access/schema verified |
| GET `/v1/reporting/get-daily-summary` | No; not enabled | Unsupported until access/schema verified |

HTTP mock transport is used only by labelled isolated contracts. Database webhook tests use a stubbed
verification result. Neither is presented as actual PayPal authenticity or provider-data evidence.
The nine opt-in live tests remain skipped under normal regression execution. When configured, live tests
use the real HTTP client and do not substitute fixtures for authentication/permission failures.

## Remaining acceptance work

1. Credentials are configured; obtain effective Reporting permission and existing Sandbox activity.
2. A separate native Sandbox tenant/provider/connection now exists. Enable local dashboard access only when needed.
3. Run actual OAuth, nonempty transaction retrieval and live pagination (requires >1 record).
4. Retrieve existing order/authorization/capture/refund IDs and test balances under account entitlements.
5. Listener, webhook ID and connection routing are configured. Generate and verify a genuine
   signed Sandbox delivery; then repeat delivery and inspect durable results.
6. Run `app.connectors.live_smoke` on actual Sandbox source records and record persisted Stages 3–7
   results. Financial status may correctly remain incomplete/unmatched without independent evidence.
7. Run ML inference only if a suitable population and an explicitly activated, evaluated model exist.
8. Record actual account-specific unavailable APIs and returned fields; revise the matrix with evidence.

See [setup and commands](../provider-adapters.md). Required local configuration is already represented
by placeholders in `.env` and `.env.example`: `PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET`,
`PAYPAL_BASE_URL=https://api-m.sandbox.paypal.com`, `PAYPAL_WEBHOOK_ID` and
`PAYPAL_WEBHOOK_CONNECTION_ID`. Existing `DEV_API_*`, PostgreSQL and Redis settings also apply.

## Known limitations

- One environment-backed Sandbox credential slot; no arbitrary secret-reference input or database
  secret vault. Credentials rotate through environment/process restart. No production identity/RBAC.
- Connection test proves OAuth only. Static adapter capabilities are not proof of account permission.
- No complete settlement, payout, bank receipt or native accounting-summary integration. Balance
  data is retained as source evidence and cannot certify settlement. Visa has no chosen official product.
- Reporting mapping is deliberately narrow (T0006/T0007 captures, T1107 refunds). Other codes require
  reviewed explicit mappings. Legacy v1 resource structures and disputes are not invented v2 financial
  events. Missing references/fields remain missing or quarantined.
- Cross-source duplicate resource observations are conservatively quarantined; they do not silently
  enrich or replace the first canonical event. Signed amounts are preserved, so opposite-sign source
  representations may be flagged for review rather than silently merged.
- Sync acquisition counters are separate from downstream normalization acceptance. Rejected payloads,
  orders and balances remain in source pages; financial events are not manufactured from them.
- Provider pagination is not a fixed upstream snapshot. Use closed ranges, reporting latency allowance,
  overlapping sync and explicit catch-up ranges. No upstream completeness guarantee is claimed.
- The smoke executes existing services with explicit scope. Normal sync queues ingestion/normalization;
  it does not automatically invent matching targets, activate models or claim HIGH_TRUST for API batches.
- No actual fraud accuracy, live financial verification, browser automation or production certification
  is claimed. No transfers/refunds/payout initiation, MCP server or LLM functionality was introduced.

## Created and modified files

See the [complete Stage 8 file manifest](../../reports/stage-8-files.md). Local `.env` was extended only
with missing blank Sandbox placeholders, preserving existing configuration; it remains untracked.

## Stage 12 live recheck

Actual Sandbox OAuth succeeded. Actual Transaction Search and balances returned
HTTP 403 / `provider_permission_denied`; no actual records were accepted.
Live signature/lifecycle/pipeline checks remain unverified. Detailed results:
`reports/readiness/paypal-live-results.json` and `reports/tests/stage-12-paypal-live.xml`.

## Webhook connectivity and simulator check — 2026-11-17 IST

The tunnel was corrected from port 80 (public HTTP 502) to port 8000 (public `/health`
HTTP 200). PayPal's registered listener matches the configured webhook ID. Simulator
POSTs reach `/api/v1/webhooks/paypal` and return HTTP 400 with
`Invalid PayPal webhook signature`. Database inspection found seven `INVALID` audit
entries for the configured connection and no `VERIFIED` entries. This proves receiver
reachability and rejection, not genuine event acceptance or financial processing.

The simulator is incompatible with this receiver's official remote verification method;
do not disable verification or treat simulator data as real financial records. See the
[current testing guide](paypal-sandbox-testing.md) for genuine-event acceptance steps.
