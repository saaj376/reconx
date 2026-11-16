# ReconX MCP server — Stage 9

The independent local STDIO server exposes persisted ReconX evidence and controlled background jobs.
It uses official `mcp==1.30.0`, targeting protocol `2025-11-25`. The SDK retains its standard negotiation
of earlier supported protocol revisions; the automated client verifies `2025-11-25`.
Stage 10, LangGraph, LLM investigation and external financial operations are absent.

## Architecture and reuse

`MCP host -> official SDK -> authentication/scopes/budgets/audit -> shared Intelligence service -> existing services/PostgreSQL`.
The application facade is in `app/services/intelligence*.py`. Read-only REST access at
`POST /api/v1/intelligence/{tool_name}` uses the same typed service for Category A/B operations.
REST keeps its original bearer/tenant checks; Category B additionally requires the configured local
investigation scope. Controlled REST execution continues through the existing protected job APIs.
MCP does not access provider APIs or implement matching, fee arithmetic, financial verification or ML.
The existing effective matching projection was extracted unchanged from the API to a shared service.

New requests call Stage 5 `create_run`/`enqueue` or Stage 6 `create_verification`. Workers do the actual
computation. The server reuses the tenant's registered `strict/v1` matching policy and the existing default
financial policy version; if absent, the established service defaults apply. Callers cannot supply policies,
allocation scopes, overrides, replay, provider credentials, SQL, shell commands, URLs or file paths.
The new additive `0013_mcp_reports` migration creates only immutable report artifacts. All original financial
models and algorithms remain intact. Existing AuditEvent infrastructure records invocation attempts/outcomes.

Stage 8 live PayPal acceptance remains pending credentials, actual Sandbox records and signed deliveries.
Stage 9 tests query explicitly synthetic financial data in real isolated PostgreSQL schemas; MCP connectivity
does not establish live provider coverage or production readiness.

## Local setup

1. Install `backend/requirements-dev.txt` with your environment manager (Python 3.12+). For example:

   ```bash
   uv pip install --python backend/.venv/bin/python -r backend/requirements-dev.txt
   docker compose up -d postgres redis
   cd backend
   .venv/bin/alembic upgrade head
   ```

2. Configure the existing root `.env`: `DEV_API_ENABLED=true`, a provisioned `DEV_TENANT_ID` and a unique
   `DEV_API_TOKEN` of at least 32 characters. Existing `app.cli provision-tenant` provisions local tenants.
   Authentication is prohibited outside `development`/`test`; no tenant argument is accepted from a tool.
3. Supply these process settings privately through your MCP host's environment/secret configuration:

   ```text
   MCP_ENABLED=true
   MCP_ACCESS_TOKEN=<the existing private DEV_API_TOKEN>
   MCP_LOCAL_ROLE=reader
   MCP_LOCAL_SCOPES=["reconx:read"]
   ```

4. Configure a compatible STDIO host with the example below. Replace paths and the private token locally;
   do not commit a populated client configuration or put credentials into command-line arguments.

   ```json
   {
     "mcpServers": {
       "reconx": {
         "command": "/absolute/path/reconx/backend/.venv/bin/python",
         "args": ["/absolute/path/reconx/backend/mcp_stdio.py", "--no-operations"],
         "env": {
           "MCP_ENABLED": "true",
           "MCP_ACCESS_TOKEN": "SET_PRIVATELY_IN_HOST",
           "MCP_LOCAL_ROLE": "reader",
           "MCP_LOCAL_SCOPES": "[\"reconx:read\"]"
         }
       }
     }
   }
   ```

   The absolute-path entry point works regardless of the host's working directory. Module invocation
   `python -m app.mcp_server.server` also works from `backend/`. The host owns STDIO process lifetime.
   All logs go to stderr; stdout contains only protocol messages. No model-provider keys are required.
5. Confirm discovery of 10 tools, 2 static resources plus 2 resource templates, and 5 prompts. Start with
   `get_transactions` and `{"page_size": 10}`. Empty data remains empty; there is no hardcoded dashboard data.

## Authentication and permission boundary

REST and MCP share `app/services/access.py` credential validation and server-controlled active-tenant
resolution. STDIO uses an opaque environment credential, as specified by MCP for local transports.
It is checked before tenant resolution and revalidated on each invocation. Optional
`MCP_TOKEN_EXPIRES_AT` is an aware ISO timestamp checked on every call. No client credential is forwarded
to PayPal or any other downstream service. No caller-supplied tenant/actor fields are accepted.

Roles/scopes are trusted local server/process configuration. A reader has `reconx:read`; investigator may
also have `reconx:investigate`; operator may additionally have `reconx:execute`. Both role and scope must
permit a call. Defaults are reader/read only. Controlled execution additionally requires a new request UUID
and `authorize_execution: true` on the actual request/generate operation. Tool annotations assist host consent
but never replace server authorization. Administrative and financial mutation tools are not registered.

The local OS account and configured host process are trusted. A person able to edit this server's environment
or read `.env` already holds the development operator capability; these settings are not a multi-user identity
provider. Local opaque tokens have no JWT issuer/audience claims. Invalid/expired credentials fail closed;
unscoped authentication failures produce redacted security logs/metrics, not fabricated tenant audit records.
Authenticated requests, including denied operations, use append-only tenant audit records.

**Remote financial MCP HTTP is disabled** (`MCP_TRANSPORT` accepts only `stdio`). Do not proxy the local
STDIO development principal as remote multi-user access. Remote deployment requires HTTPS, a real
identity/authorization server, the applicable official MCP protected-resource/authorization discovery flow,
audience/issuer/expiry validation and per-user tenant/role mapping through supported SDK capabilities.
No custom bearer passthrough, OAuth server or production RBAC is claimed in this stage.

## Tool catalogue

All tools return typed `Response[T]` envelopes with query status, request UUID, server-resolved tenant,
as-of time, structured data/error, completeness, limitations and next safe action. `status: ok` means the
query succeeded; financial verification statuses remain independent persisted values. Monetary numbers
are minor-unit integers with currencies/exponents; unknown values remain null. No cross-currency totals.

| Tool | Category / scope | Inputs and behavior |
| --- | --- | --- |
| `get_transactions` | A / read | Provider/event UUID, payment reference, aware date range, status, currency, signed minor amount range, cursor/page size |
| `get_transaction_details` | A / read | Canonical event UUID; explicit lifecycle/source/settlement/payout/matching/check/anomaly/trust references |
| `get_authorization_discrepancies` | A / read | Optional run/event/provider filters; stored authorization/capture checks and comparisons |
| `reconcile_transactions` | C / execute | `inspect` existing run; `preview` selected IDs; `request` bounded source/target IDs with explicit authorization and request UUID |
| `reconcile_payouts` | C / execute | `inspect` persisted payout or reconciliation-scope checks; `preview` sources; `request` existing payout verification job. No payout execution |
| `detect_fee_anomalies` | B / investigate | Stored fee/tax integrity checks by default; `evidence_kind: "anomalies"` retrieves existing detector candidates |
| `detect_duplicate_transactions` | A / read | Stored duplicate integrity checks or existing anomaly candidates; never delete/merge/detect anew |
| `get_settlement_health` | A / read | Optional settlement/provider UUID or UTC date; per-currency source totals, payout statuses, checks, discrepancies and separate trust dimensions |
| `investigate_discrepancy` | B / investigate | Discrepancy UUID, summary/evidence scope, optional transaction date range; deterministic evidence assembly, missing evidence and safe next steps |
| `generate_reconciliation_report` | C / execute | `preview`, authorized/idempotent `generate`, or artifact `retrieve` for an existing run |

Category C requires operator/execute even for preview/inspection; resource run summaries remain available
with read scope. All evidence detection tools retrieve existing findings rather than running unbounded
computation. Use existing assessment jobs to create detections under their existing authorization boundary.

Examples:

```json
{"provider_id":"<authorized provider UUID>","currency":"USD","minimum_minor":100,"page_size":25}
```

```json
{"operation":"request","source_event_ids":["<canonical UUID>"],"target_event_ids":["<independent canonical UUID>"],"request_key":"<new UUID>","authorize_execution":true}
```

```json
{"operation":"generate","reconciliation_run_id":"<run UUID>","request_key":"<new UUID>","authorize_execution":true}
```

Requesting a job returns its durable queued/failed/completed status, not an invented financial success.
Repeated request keys reuse existing results or reject incompatible inputs. Failed reconciliation jobs are
returned as failed, never silently rerun. Artifact generation stores a bounded immutable evidence report
and content hash; retrieval verifies that hash. Every artifact is tenant/run scoped. Job/artifact writes,
output validation and success audit commit together. Admission audit is persisted before dispatch.

## Resources and prompts

- `reconx://providers`: provider type, connection/environment/status, sync watermark/status and adapter
  capabilities; no provider names, credentials, secrets or private account destinations.
- `reconx://settlements/{date}`: UTC settlement summaries, payout status, per-currency persisted net totals,
  discrepancies, integrity checks and separate trust dimensions.
- `reconx://discrepancies/open`: open/investigating cases with stored monetary deltas where available.
- `reconx://reconciliation/{run_id}`: job status, persisted matching statistics, versions, integrity references
  and logical snapshot reference. No unrestricted source snapshot dump.

Providers/open discrepancies accept optional `?page_size=25&cursor=<opaque cursor>` query parameters.
All other query keys, including tenant IDs, fail validation. Settlement/run resources have bounded sections
and disclose truncation. Pagination cursors are HMAC-signed and bound to tenant/filter/resource scope and
initial as-of time; they cannot be replayed across tenant/filter boundaries.

Prompts: `investigate_payment_discrepancy(discrepancy_id)`,
`explain_settlement_variance(reconciliation_run_id)`, `review_fee_anomaly(transaction_id)`,
`summarize_provider_health(provider_id)`, `prepare_daily_reconciliation_report(date)`.
Arguments must be UUIDs or ISO dates. Prompts refer to registered tools/resources, separate facts from
hypotheses, require currency-aware evidence and disclose missing information. They grant no execution
permission, run no LLM and never substitute instructions for financial verification.

## Limits, cancellation and observability

| Setting | Default |
| --- | --- |
| `MCP_DEADLINE_SECONDS` | 10; maximum 30 |
| `MCP_MAX_INPUT_BYTES` | 32768 decoded tool arguments |
| `MCP_MAX_OUTPUT_BYTES` | 131072 per structured financial result/catalogue |
| `MCP_MAX_QUERIES` | 600 statements per service invocation |
| `MCP_REQUESTS_PER_MINUTE` | 60 per local process/principal |
| `MCP_MAX_CONCURRENT` | 2 |
| `MCP_OPERATIONS_PORT` | 8766, loopback only |

Page sizes are at most 50; new reconciliation selections at most 200 distinct inputs. Evidence sections
have separate fixed row caps. Statement/lock timeouts are reset before each SQL operation to the remaining
deadline, capped at two seconds. Queries use repeatable-read transactions. Oversized output or missed
deadlines roll back writes rather than committing an unreported job/artifact.

A disconnected/cancelled client does not abandon a database worker thread. A bounded in-flight invocation
may finish and commit its queued job and audit; retry using the same idempotency key to inspect that outcome.
MCP cancellation is not authority to cancel an accepted financial-intelligence job. The SDK-client test
verifies this behavior and that subsequent calls remain usable.

Without `--no-operations`, the independent loopback operational server exposes `/health`, `/ready` and
`/metrics`. Liveness remains available if credentials/database readiness fail. Readiness checks credentials,
active tenant and audit/artifact schema. Metrics expose bounded invocation counts by operation/outcome,
latency totals, errors/timeouts/authorization failures and active calls; never financial records or secrets.
This operational listener is not an MCP HTTP transport. Limits/metrics are process-local, not distributed
remote-deployment guarantees. SQL/CPU/service work is bounded cooperatively; the decoded-argument limit
is not a pre-parser transport line-size limit in the SDK.

Audit records contain request IDs, actor, tenant, operation, access decision, status, related references,
duration and error classification. They never contain arguments, raw provider payloads or credentials.
Sensitive/unnecessary source text is excluded by typed projections. Identifier strings that remain are
labelled untrusted data. Security controls do not rely on a prompt to resist injection.

## Verification and limitations

```bash
# Root; existing runner loads local .env privately and accepts any pytest selection:
RUN_DB_TESTS=1 backend/.venv/bin/python backend/tests/run_stage8.py tests/mcp -q
RUN_DB_TESTS=1 backend/.venv/bin/python backend/tests/run_stage8.py -q
npm --prefix frontend test
npm --prefix frontend run build
```

Tests use the official SDK memory-session utilities plus a separate real STDIO process launched from
`/tmp` with the absolute-path entry point. They discover all tools/resources/prompts, query scoped records,
validate schemas, compare REST and MCP projections, exercise controlled jobs/artifacts, invalid inputs,
foreign tenants/cursors, credential expiry, audit-store failure, deadlines, output limits, prompt-injection
payloads, sensitive output, recovery after errors and client cancellation.

Report matching counts are persisted classifications at run completion; reviewed effective status is shown
by transaction details. Health occurrence counts disclose recorded history. No source is manufactured to
complete settlement/payout/ledger evidence. Unknown aggregate ledger amounts and variances remain null;
per-currency recorded Stage 6 checks provide their authoritative values. Bounded/truncated sections are
explicit and do not establish absence of issues. No new statistical detection, autonomous investigation,
financial transfers or production certification is claimed. See [verification](runbooks/stage-9-verification.md)
and [architecture plan](stage-9-implementation-plan.md).

## Official references

- [Official MCP Python SDK, pinned release](https://github.com/modelcontextprotocol/python-sdk/tree/v1.30.0)
- [MCP 2025-11-25 authorization and STDIO environment distinction](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)
- [MCP security guidance](https://modelcontextprotocol.io/specification/2025-11-25/basic/security_best_practices)
