# Stages 11–12: financial workspace and controlled release

## Scope and evidence

This release extends the existing modular FastAPI/PostgreSQL/Redis/React application.
Stages 3–7 remain the financial authority. The browser formats exact strings and
reads API projections; it never calculates reconciliation, trust or settlement outcomes.
No money movement, production PayPal, public HTTP MCP or new service architecture
is enabled. See `reports/readiness/gates.json` for outstanding owner decisions.

### Deliverable matrix

| Deliverable | Status | Evidence / outstanding acceptance |
|---|---|---|
| Dashboard overview | Implemented and locally tested | Tenant-isolated counts, UTC activity, currency/exponent/lifecycle-separated exact observations, coverage limitations; PostgreSQL tests and browser screenshots |
| Operational workspaces | Partially implemented | Ten navigation sections read existing APIs; pagination, explicit page filtering, errors and JSON evidence inspection. Dedicated lifecycle visualizations, historical review editors, provider/currency/date server filter controls and richer record drill-down remain |
| Investigator workspace | Implemented and locally tested within existing graph scope | Admission, actual status/progress polling, evidence report, reopen UUID, clarification, acknowledgement and cancellation; production principal support in the STDIO worker remains unavailable |
| Advanced LLM techniques | Partially implemented | MCP structured retrieval, bounded fact/context selection, exact-template zero-token router, strict schemas, read-tool allowlist, validated evidence and human review. No vector database introduced; fallback model and incremental text streaming remain outstanding |
| Prompt and cost optimization | Implemented; live benefit unverified | Versioned static instructions/schema cache, tenant/actor/scopes namespace, query/report model routing, provider cached-input usage and explicitly configured per-call cost estimates. No financial answers/evidence cached; live hit rates/cost/accuracy not established |
| Identity and security | Partially implemented | RS256 JWT issuer/audience/expiry verification, server-owned subject-to-tenant/role bindings, HTTPS requirement outside dev/test, Redis atomic admission, no-store responses, safe request metadata. External IdP integration, revocation/SOC operations, penetration test and security sign-off pending |
| Financial correctness | Existing corpus reused and regressed | Reconciliation, integrity and trust golden datasets; money precision and new tenant-isolation tests. Prior documented incomplete evidence limits remain |
| AI evaluation | Fixture verified; live evaluation unverified | Stage 10 five-workflow graph/MCP/PostgreSQL evaluation rerun; model HTTP/token responses isolated fixtures. Existing adversarial/recovery/citation tests remain; no live-model accuracy claim |
| Performance | Partially measured | `reports/performance/stage-11-dashboard.json`: ten local projection samples / 20 synthetic events; existing benchmark reports retained. Not sustained production load or browser Web Vitals certification |
| Recovery | Local encrypted restore verified | `reports/recovery/stage-12-drill.json`: entire local public schema restored and content hashes checked. Durable scheduled/offsite backups and production PITR not configured |
| CI/CD | Implemented definitions; externally unverified | GitHub regression/build/dependency/secret/container checks; protected staging then production release with digest references and fail-closed gates. Registry publishing, runner provisioning, branch/environment protection and actual deployments need operator setup |
| Production gates | Awaiting external approval | G0–G6 have no sign-off; production release guard intentionally rejects |

## Running locally

Keep existing root `.env` configuration. Do not paste credentials in chat or add them
to Vite variables. Start the normal Compose services and workers described in the
README. Rebuild backend/frontend images after source changes.

For the browser, connect a workspace token in the shared session panel. Tokens remain
in React memory and clear on reload/disconnect. Provider management reuses the session;
its existing local connection controls remain compatible. A disconnected browser shows
unavailable values, never demo financial data. The global search accepts exact source
references or canonical UUIDs and returns up to ten scoped lifecycle events.

The overview contains observations rather than a financial success indicator. Separate
captures/refunds/authorizations must not be summed as revenue. Missing precision stays
unavailable. Counts and observed amounts do not imply reconciliation or integrity approval.
Collection filters explicitly apply to the loaded page; pagination remains server driven.

### Added read APIs

All require the same server-controlled identity boundary as existing domain APIs.

- `GET /api/v1/dashboard/overview`: scoped counts, UTC daily activity, exact grouped
  amount strings, tenant identity, retrieval time, latest ingestion and coverage limits.
- `GET /api/v1/dashboard/search?q=...`: exact canonical UUID / provider reference search.
- `GET /api/v1/dashboard/operations`: per-engine job-state counts and a bounded last-24h
  sample of investigator calls, native cached-token counters and static-template cache states.
  `complete=false` means more than 1,000 calls were available; do not infer full coverage.

Existing API pages, financial classifications, provider Sandbox markers and immutable
raw records retain their previous contracts. API responses use `Cache-Control: no-store`.
Large integer and decimal JSON lexemes are parsed without binary rounding before display.
The overview is a read-committed observation; concurrent writes can affect individual
card queries. It is not a financial verification snapshot.

## Identity configuration and role grants

Development remains opt-in, single server-configured tenant; it is prohibited outside
development/test. For externally verified JWT access set:

```
AUTH_MODE=oidc
DEV_API_ENABLED=false
OIDC_ISSUER=https://your-approved-issuer.example/
OIDC_AUDIENCE=your-reconx-api-audience
OIDC_PUBLIC_KEYS={"current-kid":"-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----"}
OIDC_SUBJECT_BINDINGS={"approved-subject":{"tenant_id":"canonical-tenant-uuid","role":"reader"}}
HTTP_REQUESTS_PER_MINUTE=120
```

Provision these through your secret/configuration manager. Public-key maps are trusted
operator configuration; arbitrary JWT `jku`/URL values are never fetched. Only RS256 is
accepted. `exp`, `iat`, issuer, audience and subject are required; clock skew is 15 seconds.
A JWT's tenant/role claims never authorize anything. A missing subject grant or inactive
tenant is denied. Client tenant-header selection remains rejected.

Roles: reader permits reads; investigator adds investigator create/resume/cancel only;
operator and administrator permit the existing administrative/domain APIs. This does
not provide funds-transfer APIs. Separate operator/admin entitlements can be narrowed
in a subsequent approved policy change. No self-service grant editing is exposed.

OIDC HTTP admission uses an atomic Redis INCR/EXPIRE script per tenant/principal, with
429 at the configured 60-second budget and 503 when admission Redis is unavailable.
A front proxy must additionally enforce unauthenticated connection/body/header/IP limits.
Rotate keys by adding the new trusted `kid`, roll/restart processes, then remove the old
key after the approved token TTL; removing a binding revokes after configuration reload.
JWKS discovery, automatic IdP key refresh and immediate centralized revocation are not
claimed. Enforce short-lived tokens and provision protected configuration updates.

TLS must terminate at the approved proxy; configure only its explicit trusted peer IPs
for Uvicorn forwarded headers. Never trust all forwarders. Protected non-development
requests require the resulting HTTPS scheme. Health probes stay available over the
loopback-bound service port. Database/Redis TLS, encrypted volumes and managed-key
rotation are infrastructure work requiring separate evidence.

The existing AI worker's local MCP principal remains development-only. Keep
`INVESTIGATOR_ENABLED=false` outside development/test until service-principal support
and its security review are approved. OIDC API support alone does not enable it.

## Prompt routing, caching and estimates

`app/ai_investigator/prompts.py` owns a versioned immutable system prefix. Static
instructions precede dynamic user data. Redis stores only this static prefix/schema,
with a one-hour TTL and a content hash plus hashed tenant/actor/permitted-scopes
namespace. Cached bytes must equal the locally compiled template; tampered templates
are replaced. Financial records, prompts containing questions, model answers, trust
results and financial decisions are never stored in this cache. Redis loss recomputes
static material and reports `unavailable`.

Only two full-match templates (`Investigate transaction UUID` and `Investigate
settlement UUID`) bypass model classification. Extra instructions or conflicting
explicit scope use the existing structured classifier and scope checks. The router
cannot issue a mutation or choose an arbitrary tool.

`INVESTIGATOR_LLM_QUERY_MODEL` and `INVESTIGATOR_LLM_REPORT_MODEL` optionally route
classification/report selection; empty values use `INVESTIGATOR_LLM_MODEL`. No model
is silently selected for the operator. Strict schemas, context/call/token deadlines,
bounded retry and immutable call journals remain active. Model version, prompt version,
static-cache status, native cached-input tokens, duration and attempts are persisted.

Configure all three `INVESTIGATOR_{INPUT,CACHED_INPUT,OUTPUT}_USD_PER_MILLION` rates
from your actual provider contract. Exact Decimal per-call estimates apply only to the
base configured model with one successful attempt; missing rates, alternate routes,
retries or incomplete calls keep the total unknown. Estimates are not invoices. Do not
claim a native prompt-cache hit from a Redis template hit. The provider controls native
cache eligibility and only its returned usage establishes saved input tokens.

Sources: [OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching),
[official MCP 1.30.0 maintenance release](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.30.0),
[PyJWT verification](https://pyjwt.readthedocs.io/en/stable/usage.html).

## Observability, operational alerts and incidents

HTTP logs emit generated request ID, route template, status and duration only; no body,
query, bearer credential, provider payload or financial identifier is logged. Request
IDs are returned as `X-Request-ID`. Existing ingestion, sync, matching, integrity,
assessment, MCP and investigator logs/audit histories remain available. The operations
API exposes tenant-scoped job and model/cache counters; MCP retains its local metrics.

Operator alert policies: page on sustained worker-heartbeat absence, growing oldest
pending age, repeated sync failure, failed integrity controls, unresolved critical
anomalies, repeated authorization denials, model failure/budget exhaustion and failed
backups. Alert transport, production thresholds, distributed tracing and on-call ownership
are **not configured** by these repository files. Never attach raw payloads to alerts.
If Redis fails, OIDC admission fails closed; existing durable DB queues preserve work.
If a provider/model fails, retain classified error and use existing safe replay/recovery.
Financial core errors never become a green AI or dashboard badge.

## Encrypted backups and actual restore drill

Production backup command (requires an operator-imported GPG public key):

```
GPG_HOMEDIR=/private/gpg RECONX_BACKUP_RECIPIENT=FULL_PUBLIC_KEY_FINGERPRINT \
  backend/.venv/bin/python scripts/backup_database.py /private/backups/reconx.gpg
```

The command streams a custom-format public-schema dump directly into GPG encryption,
creates output exclusively with mode 0600, removes failed outputs and prints only a
ciphertext checksum/size. Keep the decryption key offline under a separate approved
custodian. Schedule, offsite copy, retention and restore-key custody must be configured
and exercised by operations. A successful repository drill is not a scheduled backup.

Run the local recovery drill with PostgreSQL client tools/GPG and CREATEDB permission:

```
backend/.venv/bin/python scripts/recovery_drill.py
```

It fingerprints every public table, streams an encrypted dump, restores into a uniquely
named disposable database, compares row counts and content hashes, then removes the
restored database, ciphertext and ephemeral key. It never drops or modifies the source
database. Source writes during the drill invalidate the comparison and require a
quiescent rerun. The report records actual time and rows, not a promised production RTO.

Latest local evidence is `reports/recovery/stage-12-drill.json`; zero snapshot rows were
lost in this drill. Production targets proposed for owner review: backup RPO ≤24 hours,
restore RTO ≤60 minutes. Neither target is certified. PITR needs managed continuous
WAL archiving/base backups, protected storage, retention monitoring and an actual
point-in-time restore exercise; it remains unconfigured.
See [PostgreSQL SQL dumps](https://www.postgresql.org/docs/17/backup-dump.html) and
[continuous archiving](https://www.postgresql.org/docs/17/continuous-archiving.html).

## CI/CD, staging and rollback

`verify.yml` runs critical Python lint/syntax, formatting of the new release modules,
frontend format/type/build/tests, real PostgreSQL/Redis financial/MCP/AI/migration
regressions, dependency audit, Gitleaks and backend/frontend Trivy scans. Formatting
of legacy modules is not asserted. Live PayPal tests remain opt-in and never consume
provider secrets on untrusted PRs. Configure supported Gitleaks licensing if required
by your organization. Action definitions have not been run on GitHub here.

`release.yml` requires provisioned protected self-hosted staging/production runners,
operator-supplied previously verified registry digest references and protected GitHub
environments with required reviewers. Staging deployment and health checks precede
production. Production additionally invokes `check_release_gates.py`, which currently
fails because approvals are absent. Configure branch protections, allowlisted registries,
image provenance and reviewer separation before enabling runners. Building images locally
is automated; registry publication/signing/attestation is not yet automated here.

Use `deploy/compose.release.yml` with a private operator-managed `RUNTIME_ENV_FILE`;
`deploy/environments.example.json` is a configuration guide, not a secret store.
Release containers bind loopback, drop capabilities and use read-only filesystems.
Provision database/Redis, workers, TLS proxy and monitoring separately. The release
Compose file currently covers the web application only; complete worker deployment
is a staging acceptance prerequisite.

Before migrations, verify a recent restorable backup and compare Alembic head. This
release adds no tables or schema migration. Use expand/contract for future changes;
never automatically downgrade financial evidence tables. Record release SHA, image
registry digests, migration head, environment, owner and verification artifact hashes.
Rollback application containers to the previous verified digest references, run
`docker compose ... up -d --wait`, then repeat health, authorized read and worker probes.
If schema compatibility is uncertain, restore into an isolated instance first; do not
blindly downgrade or overwrite financial history. Actual staging/rollback remains unverified.

## Controlled pilot

All G0–G6 gates remain unsigned. Proposed scope for approval: one named tenant, PayPal
Sandbox only, read-only/shadow operation, ≤1,000 records/day and manual daily comparison
against the incumbent reconciliation process. These are proposed operational caps;
no unapproved production pilot is enabled. A backend mutation API for operations is
not a pilot read-only policy: provision only reader/investigator grants for pilot users,
keep privileged grants offline and disable all unapproved workers/integrations.

Require named finance/provider/security/platform/legal/business owners, documented
residual risks, tenant consent/data retention policy, incident contacts and stop criteria.
Stop pilot on mismatched deterministic outcomes, cross-tenant leakage, unexplained
financial precision loss, persistent backlog or invalid webhook verification. Never
turn missing data into verified settlement. No production readiness is claimed.

## Verification commands

```
RUN_DB_TESTS=1 backend/.venv/bin/python backend/tests/run_stage8.py -q --junitxml=../reports/tests/stage-11-12-final.xml
npm run format:check --prefix frontend
npm test --prefix frontend
npm run build --prefix frontend
backend/.venv/bin/ruff check backend/app scripts --select E9,F63,F7,F82
backend/.venv/bin/pip-audit -r backend/requirements.txt
npm audit --prefix frontend --audit-level=high
backend/.venv/bin/python scripts/recovery_drill.py
python3 scripts/check_release_gates.py  # Expected failure while gates are unsigned
```

Do not set `RUN_PAYPAL_LIVE=1` without Sandbox credentials, permission and existing
Sandbox activity. No live LLM key is configured by this release. Tests using mocked
HTTP/model usage remain labelled fixtures. No work beyond Stages 11–12 is introduced.

### Actual Sandbox check in this delivery

Sandbox credentials are configured. The actual OAuth test passed. Transaction Search
and balances both returned HTTP 403 (`provider_permission_denied`), so no transaction
records were retrieved and live end-to-end financial acceptance is incomplete.
The nine opt-in tests produced **1 passed, 2 failed, 6 skipped**; failures remain recorded
in `reports/tests/stage-12-paypal-live.xml`, rather than being relabelled as skips.
A native Sandbox connection and webhook ID are now configured. Existing lifecycle
object IDs, the live test pipeline connection setting, an accepted genuine signed
delivery and LLM key/model remain unavailable. See `reports/readiness/paypal-live-results.json`.
The account/application needs appropriate PayPal reporting access before rerunning
these tests. No refund, payout, order creation or transfer was performed.

### Follow-up webhook testing — 2026-11-17 IST

The public tunnel now targets port 8000 and `/health` returned 200. Simulator events
reach the configured receiver and return 400 / `Invalid PayPal webhook signature`,
as expected with official remote verification. Seven `INVALID` audit records and no
`VERIFIED` records were observed for the connection. This does not establish actual
Sandbox financial data flow. Reporting tests still have the last observed result
**1 passed, 2 failed, 6 skipped**, with both failures caused by provider permission denial.
See [PayPal testing steps and expected results](paypal-sandbox-testing.md).
