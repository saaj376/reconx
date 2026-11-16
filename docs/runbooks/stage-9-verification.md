# Stage 9 verification report

Verified 2026-11-16. Stage 9 is implemented and verified for the documented **local STDIO development
scope**. An official MCP SDK host connects to an independent server process and queries scoped
ReconX records. This is not production readiness, remote multi-user OAuth or live-provider certification.
Stage 10 / LangGraph / autonomous LLM investigation has not been started.

## Delivered

- Official MCP Python SDK **1.26.0**, target protocol **2025-11-25**, separate module and absolute-path
  STDIO entry points. Existing SDK protocol negotiation remains intact.
- Ten typed tools: `get_transactions`, `get_transaction_details`, `get_authorization_discrepancies`,
  `reconcile_transactions`, `reconcile_payouts`, `detect_fee_anomalies`,
  `detect_duplicate_transactions`, `get_settlement_health`, `investigate_discrepancy`,
  `generate_reconciliation_report`.
- Four resource families: providers, settlements by UTC date, open discrepancies and run summaries
  (two static resources and two templates).
- Five static prompts: payment discrepancy investigation, settlement variance, fee anomaly review,
  provider health and daily report preparation. UUID/date arguments prevent instruction interpolation.
- Shared authenticated Intelligence facade for MCP and read-only REST evidence access. Existing
  matching projection was extracted unchanged; existing ingestion/normalization/matching/financial/
  trust/anomaly/provider algorithms remain intact. No provider HTTP call is issued by an MCP tool.
- Server-controlled active tenant and shared REST/STDIO local credential checks; role/scope enforcement,
  strict inputs, bounded signed cursors, explicit controlled execution and request UUIDs.
- Existing Stage 5/6 background jobs; immutable bounded report artifacts under additive migration
  `0013_mcp_reports`. No policy edit, override, replay, ledger/source edit or money-movement tool.
- Admission/outcome append-only audit, sanitized errors, correlation UUIDs, related references,
  process-local rate/concurrency/query/output/deadline budgets and operational health/readiness/metrics.
- Typed allowlists exclude raw payment payloads, notes, account destinations, credentials and free-form
  explanations. Financial verification results remain persisted backend statuses, never an MCP inference.

## Verification evidence

| Check | Actual result |
| --- | --- |
| Complete backend suite with real PostgreSQL and Redis | **571 passed, 9 live PayPal tests skipped**, 56.50 s |
| MCP/security suite | **50 passed**, 7.985 s; includes final precision and summary-scope checks |
| Shared-auth regression selection | 56 passed (49 MCP + existing public API/webhook checks) |
| Frontend Vitest | **13 passed**, 3 files |
| Frontend TypeScript/Vite build | Passed |
| Local migration upgrade | `0013_mcp_reports` applied |
| Local `alembic check` | No new upgrade operations detected |
| Fresh upgrade/downgrade/re-upgrade, metadata/FK/index checks | Passed in full backend suite |
| Official SDK memory sessions | All tools, all resource families and all prompts discovered/invoked |
| Independent real STDIO subprocess from `/tmp` | Negotiated 2025-11-25 and retrieved scoped PostgreSQL records |
| Invalid startup credential | Exits before protocol session; no token/traceback/stdout leakage |
| Cancellation/repeated controlled request | One durable job; client/server remain usable |
| Whitespace check | `git diff --check` passed |

Full regression ran before the final source-total guard and summary-scope refinement; the final
MCP suite tests that guard and reruns every Stage 9 contract/client/security case. Aggregates group by
currency and exponent and reject incompatible precision rather than adding different minor units.

Artifacts: [full backend JUnit](../../reports/tests/stage-9-backend.xml),
[MCP/security JUnit](../../reports/tests/stage-9-mcp.xml). A pre-existing Starlette/httpx deprecation
warning remains; it did not cause failures. Earlier implementation issues (date type shadowing, audit
reserved-key rejection, empty PostgreSQL array typing, existing policy-manifest reuse and subprocess
working-directory setup) were corrected without weakening original financial or audit assertions.

## Security/failure cases actually exercised

- Every financial tool validates its registered output schema and returns server-resolved tenant scope.
- Tenant A cannot retrieve Tenant B's canonical record/provider or use a foreign-tenant cursor.
- Extra tenant/actor/policy/SQL/URL/path fields are absent from all allowlisted input schemas.
- Reader scope cannot invoke controlled tools; request/generate requires authorization and UUID.
- Repeated execution/artifact requests reuse durable IDs; incompatible request-key reuse fails.
- Failed background jobs remain failed when inspected or retried with the original key.
- Query/statement deadlines, excessive page/input counts, rate and output limits fail safely.
- Artifact output-budget failure rolls back artifact writes; audit admission failure prevents dispatch.
- Audit artifacts are protected by database immutability and secret-protection triggers.
- Invalid/expired local credentials are rejected without leaking the credential or tenant scope.
- Malicious provider text containing instructions and a secret-looking field remains raw evidence and
  is excluded from MCP projections; unexpected sensitive output fields fail typed validation.
- Internal failures return safe errors and do not prevent subsequent valid calls.
- REST/MCP projections match using the same service and shared authentication checks.
- Operational liveness remains available when readiness fails.
- Actual SDK cancellation does not abandon an in-flight transactional operation; idempotent retry
  returns the single accepted job. This does not claim that cancellation revokes an accepted job.

## Design decisions and practical limits

STDIO credentials and roles are trusted local process configuration, not remotely supplied identity
claims. Only development/test authentication is supported. Remote financial MCP HTTP is disabled:
HTTPS, protected-resource authorization discovery, issuer/audience verification and per-user tenant/RBAC
mapping require a future standards-compliant deployment. No custom token passthrough is implemented.

Every authenticated invocation is tenant-audited. A request with no authenticated tenant cannot be
inserted into tenant audit history without fabricating scope; it produces redacted security logs and
metrics instead. No audit table constraint was relaxed to accommodate anonymous records.

Detection tools retrieve existing persisted findings; they do not start new unbounded detection tasks.
Investigation assembles evidence and identifies missing source relationships; it provides no LLM causal
explanation. Payout verification uses existing Stage 6 jobs and preserves NOT_VERIFIABLE/PENDING/FAILED
as appropriate. Ledger/variance aggregates remain null unless explicitly represented by authoritative
per-currency checks; none are invented from account balances or unrelated ledger lines.

Health counts disclose recorded occurrence history. Reports label run-completion matching counts;
transaction details reuse the current effective matching projection. Detailed sections are capped and
explicitly disclose truncation. Signed cursors bind tenant, filters, resource and initial as-of. Limits and
metrics are process-local and do not claim distributed quota or outage-SLA guarantees. Deadline guards
bound database statements and bounded service loops; the SDK decoded-input cap is not a pre-parser
STDIO line-size limit. No browser/UI redesign, new database or model-provider integration was added.

Stage 8 live PayPal acceptance is still pending and its nine live tests are deliberately skipped without
credentials and provider evidence. Stage 9 client tests use labelled synthetic sources in real isolated
PostgreSQL schemas; they are not actual Sandbox data.

## Setup and files

See [setup, client example, catalogues and security](../mcp-server.md),
[implementation assessment/plan](../stage-9-implementation-plan.md),
[client configuration example](../examples/mcp-client.example.json) and
[complete created/modified file manifest](../../reports/stage-9-files.md).

Defaults: `MCP_ENABLED=false`, local reader with `reconx:read`, no remote transport. Configure the existing
`DEV_API_*` tenant/credential and privately supply `MCP_ACCESS_TOKEN` before connecting a host.
No actual token or tenant was placed in a tracked client example. The server needs no LLM/provider key.

**Stage 9 stops here. Stage 10 has not begun and requires explicit user authorization.**
