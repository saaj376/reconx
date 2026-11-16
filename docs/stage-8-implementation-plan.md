# Stage 8 implementation plan and audit

Status: implementation in progress; live Sandbox acceptance pending credentials.

## Audit

The provider model is tenant-owned and stores source configuration, not credentials.
Stage 3 already supplies immutable RawEvent evidence, a provider-scoped EventRegistry,
delivery/conflict history, transactional outbox, bounded admission, replay and PostgreSQL
workers. Redis provides wakeup hints rather than queue durability. Stage 4 pins declarative
mapping manifests and creates canonical events with exact decimal validation, findings and
quarantine. Existing PayPal and Visa mappings are synthetic contracts, not API mappings.
Stage 5 accepts explicit canonical source/target IDs and versioned matching policy; Stage 6
consumes its immutable snapshots and requires independent native financial evidence.
Stage 7 consumes those results without recalculating financial truth and gates models on
population, labelled evaluation and explicit activation. Authorization is the existing
opt-in server-configured development tenant/operator. Frontend routes are placeholders.

Reviewed models, API families, service interfaces, worker dispatch, migrations, test
fixtures and architecture/runbooks. Reuse these boundaries; no reconciliation redesign.

## Implementation sequence

1. Add typed adapter capabilities/registry and a read-only PayPal Sandbox HTTP client.
   OAuth client credentials, expiry cache, one 401 refresh, bounded transport, classified
   errors and retry scheduling; reject production/custom API origins.
2. Add tenant-scoped connection, sync, source-page and webhook-audit tables/migration.
   Store a server-controlled credential reference, never credentials, in PostgreSQL.
3. Add durable page-at-a-time synchronization using PostgreSQL row locks. Commit page
   evidence, ingestion and checkpoint together; crashes roll back the page. Preserve
   unsupported records. Date windows are bounded; incremental runs overlap for updates.
4. Verify PayPal webhooks through the official verification endpoint before existing
   ingestion. Route tenant via server configuration, record outcomes, acknowledge only
   after durable commit. Preserve unsupported dispute events without inventing chargebacks.
5. Register separate native PayPal mapping schemas. Keep transaction search, lifecycle
   resources, balances and settlement evidence distinct; quarantine unknown event codes.
6. Add protected connection/sync/explorer APIs and provider UI using existing styles.
   Use credential references; secure input belongs in local environment configuration.
7. Exercise existing Stages 3–7 through their services, including unmatched/missing
   evidence results. Never generate a counterparty or settlement to force verification.
8. Add isolated HTTP contract tests, database/recovery/security tests, opt-in live tests,
   setup/capability documentation and an evidence report. Run regressions and migrations.

## Live acceptance and limitations

PAYPAL_CLIENT_ID, PAYPAL_CLIENT_SECRET and PAYPAL_WEBHOOK_ID were absent at audit.
User will configure local .env. No live result may be substituted with an HTTP fixture.
Reporting permissions, existing sandbox activity, reporting latency and a reachable
registered webhook listener are required. Balance summaries are not settlement reports.
Visa has no selected product/credentials: declare no operational capabilities and document
product-specific authentication/access requirements. Stage 9 remains out of scope.
