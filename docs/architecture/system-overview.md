# ReconX system overview — foundation and canonical persistence

## Governing principle

Financial truth comes from deterministic, auditable rules and source evidence. AI is permitted to investigate and explain evidence; it cannot independently establish financial truth or authorize consequential financial operations. Stages 1–2 provide infrastructure and financial persistence; there are no ingestion, matching, settlement computation or AI tools. See the [canonical model](canonical-data-model.md) for Stage 2 entities and safeguards.

## Components and communication

```mermaid
flowchart LR
    Browser[Browser / React SPA] -->|HTTP JSON + configured CORS| API[FastAPI /api/v1]
    API --> Sessions[SQLAlchemy session dependency]
    Sessions -->|psycopg / PostgreSQL protocol| DB[(PostgreSQL)]
    Alembic[Alembic operator command] --> DB
```

The browser requests static assets from Vite in local development or Nginx in Compose. Its centralized API service uses a public build-time base URL and cancellable fetch requests. React Router owns page navigation. Every business page explicitly identifies its future-stage scope. The header checks API metadata and database readiness; it reports unavailable services instead of showing synthetic success.

FastAPI assembles settings, CORS, error handlers, unversioned health routes and the `/api/v1` router. Pydantic response models limit public data. Settings are validated from process environment and an optional root `.env`; secrets have no code defaults. JSON logs omit bodies, credentials and SQL errors. Liveness and dependency readiness are separate probes.

SQLAlchemy creates a lazy synchronous engine with bounded pooling and pre-ping. Sync handlers run via FastAPI's worker thread support. A session belongs to one request; future services own transaction boundaries and explicit commits. Alembic shares the settings and metadata, supports online/offline operation, and starts with a no-op revision. Migrations are operator controlled. Stage 2 forward migrations introduce the canonical financial schema and PostgreSQL integrity/audit triggers.

Compose creates a default private service network. PostgreSQL persists to a named volume. Backend connects to `postgres:5432`; browser JavaScript connects to the host API port. Health-based dependencies order initial startup. Host mappings bind to loopback. Frontend assets are built in Node and served by an unprivileged Nginx container; backend also runs as a non-root user.

## Extension points

| Package | Future responsibility |
| --- | --- |
| connectors | Provider-specific access and evidence collection |
| ingestion | Idempotent source ingestion orchestration |
| normalization | Source events into canonical financial contracts |
| reconciliation | Deterministic evidence-based matching rules |
| financial_integrity | Ledger and settlement verification |
| trust_engine | Evidence-based trust evaluation |
| anomaly_detection | Signals requiring review, not authoritative truth |
| mcp_server | MCP transport over authorized application services |
| ai_guardrails | Investigation policy and consequential-action boundaries |
| services | Transport-independent use cases and transaction boundaries |
| models / schemas | Persistence entities / validated public contracts |
| observability | Structured logs and future traces and metrics |

Future HTTP and MCP transports should call the same application services. Provider adapters must remain independent from reconciliation rules. AI investigation must consume authorized evidence and deterministic results. This separation is architectural guidance only; those features are intentionally not implemented.

## Data integrity and security boundaries

The database now has tenant-consistent composite relationships and explicitly scoped persistence services. Production authorization and database row-level security are not yet implemented. Stage 2 establishes tenant-scoped identifiers, source lineage, immutable evidence, exact monetary representations and auditable persistence. Later stages must add authenticated authorization, ingestion idempotency orchestration and operational state transitions before production financial processing. A shared PostgreSQL database alone is not tenant isolation.

The application remains a local development foundation. Optional single-tenant bearer access protects basic Stage 2 entity APIs, but is not production authentication. Production deployment requires TLS, managed secrets, least-privilege runtime database credentials separate from migration credentials, backup/restore procedures, authorization and tenant isolation. No Redis, Celery, Kubernetes, external AI service or payment provider infrastructure is introduced.
