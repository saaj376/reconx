# Stage 9 architecture assessment and implementation plan

## Assessment before implementation

The repository already contains tenant-owned canonical source/event/settlement/payout/ledger models,
PostgreSQL durable ingestion, normalization, reconciliation, financial verification and assessment jobs,
versioned evidence and append-only AuditEvent history. Stage 8 adds read-only PayPal Sandbox
acquisition and provider connections; its live credential/record/webhook acceptance remains pending.
The MCP package is currently reserved. Authentication is the opt-in local development operator;
there is no production identity provider, multi-user OAuth deployment or investigation service.

Reuse Persistence/scoped reads, Stage 5 create_run/enqueue, Stage 6 create_verification and persisted
Stage 7 findings/dimensions. Evidence investigation/reporting is bounded assembly of existing results,
not a new financial/investigation algorithm. Matching/payout verification must remain background jobs.
Provider payload text is untrusted and will not be exposed by default. No provider HTTP requests,
source mutation, replay, policy changes, match overrides or LLM calls belong in MCP.

## Plan

1. Pin official Python MCP SDK 1.26.0 and its supported 2025-11-25 protocol contract. Inspect installed
   SDK interfaces and use its actual client/session facilities in tests.
2. Implement a separate STDIO entry point in the reserved app/mcp_server package. Authenticate the
   local process using the existing development credential, resolve the tenant server-side, revalidate
   each call, and enforce server-held roles/scopes plus explicit authorization for execution/artifacts.
   Do not expose remote HTTP MCP until standards-compliant OAuth/protected-resource deployment exists.
3. Add a shared authenticated application facade for bounded evidence projections and requests. REST
   and MCP both use it; existing financial algorithms and workers remain unchanged. Use typed inputs,
   output models, strict allowlists, keyset cursors, query/response budgets and statement deadlines.
4. Register ten requested tools, four resources/templates and five static evidence-oriented prompts.
   All responses identify scope, as-of, evidence, completeness, limitations and next safe action.
5. Use existing append-only audit infrastructure for attempts/authorization/outcomes; admission audit
   must succeed before any operation. Keep job/artifact writes and success audit atomic. Persist bounded
   report artifacts idempotently with a new additive table/migration. Add JSON metrics and correlation IDs.
6. Expose only loopback operational health/readiness/metrics independent of the financial REST process;
   STDIO stdout is reserved exclusively for protocol messages. Bound concurrency and per-actor rate.
7. Test every tool/schema, SDK discovery/resources/prompts, actual STDIO client connection, PostgreSQL
   tenant boundaries, execution restrictions/idempotency, pagination, redaction/injection, deadlines,
   cancellation, job failures, audit immutability and financial service parity.
8. Run all regressions, migrations and frontend checks; document client configuration, security,
   operational limits, actual results, files and limitations. Stop after Stage 9; no Stage 10/LangGraph.

## Security boundary

STDIO runs under a trusted local OS account. Its environment is configuration, not remote user claims.
MCP_ACCESS_TOKEN is never accepted as a tool argument or forwarded to providers. Existing DEV_API_TOKEN
and DEV_TENANT_ID establish the local identity; role/scopes/optional expiration are server configuration.
An expired/invalid credential, disabled tenant, unsupported transport, excess records, unknown field or
unavailable audit store fails closed. Remote issuer/audience verification is not claimed for opaque local
credentials; HTTP deployment is disabled rather than inventing token passthrough.
