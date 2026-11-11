# ReconX system overview — Stages 1–7

## Governing principle

Financial truth comes from deterministic, auditable rules and source evidence. AI is permitted to investigate and explain evidence; it cannot independently establish financial truth or authorize consequential financial operations. Stages 1–7 provide infrastructure, canonical persistence, durable ingestion, deterministic normalization and rule-based matching. Stage 6 adds financial verification; Stage 7 adds trust and anomaly signals; AI/MCP remain future work. See the [canonical model](canonical-data-model.md) for Stage 2 entities and safeguards.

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

The application remains a local development foundation. Optional single-tenant bearer access protects basic Stage 2 entity APIs, but is not production authentication. Production deployment requires TLS, managed secrets, least-privilege runtime database credentials separate from migration credentials, backup/restore procedures, authorization and tenant isolation. Redis provides ingestion wakeup hints; PostgreSQL is the durable job store. No Celery, Kubernetes, external AI service or live payment provider infrastructure is introduced.


## Implemented pipeline through Stage 5

Stage 3 preserves immutable source evidence and a transactional outbox. Stage 4 consumes completed ingestion handoffs using version-pinned mappings and writes canonical FinancialEvents or auditable quarantine. Stage 5 snapshots explicit canonical inputs, runs bounded deterministic matching through the existing background-worker entry point, and commits groups, conserved pair allocations, results, discrepancies and audit together.

```mermaid
flowchart LR
    Sources[CSV / JSON / verified webhook] --> Ingestion[Stage 3 ingestion]
    Ingestion --> Raw[(Immutable RawEvent + outbox)]
    Raw --> Normalizer[Stage 4 normalizer]
    Normalizer --> Canonical[(Canonical FinancialEvent)]
    Normalizer --> Quarantine[Quarantine and history]
    Canonical --> Snapshot[Stage 5 immutable run snapshot]
    Snapshot --> Reconciler[Existing worker: reconciliation mode]
    Reconciler --> Evidence[(Candidates / groups / pair allocations / discrepancies / audit)]
```

The one-shot Compose migration service upgrades the schema before background processes start. PostgreSQL is the durable queue; Redis remains an optional ingestion wakeup hint. The frontend remains its original shell; backend operational APIs enforce the existing opt-in development operator boundary. See [ingestion](ingestion-architecture.md), [normalization](normalization-architecture.md), and [reconciliation](../reconciliation-engine.md) for the implemented contracts and production limits.


## Stage 6 financial verification

Reconciliation matches are relationship evidence, not financial certification. Stage 6 pins a tenant-scoped snapshot of matching allocations, canonical lifecycle observations, native settlements/payouts/journals, currency metadata and explicit versioned fee/equation policies. The existing worker entry point gains financial-integrity mode. Pure exact checks commit immutable results, discrepancy occurrences, audit and final status together. Missing financial evidence blocks VERIFIED. No original source or allocation is modified.

```mermaid
flowchart LR
    Matched[Stage 5 relationship matches] --> Snapshot[Immutable financial source snapshot]
    Native[Settlement / payout / ledger evidence] --> Snapshot
    Policies[Versioned rules and exact currency metadata] --> Snapshot
    Snapshot --> Queue[(PostgreSQL verification queue)]
    Queue --> Worker[financial-verifier]
    Worker --> Rules[24 deterministic rule families]
    Rules --> History[(Checks / discrepancies / audit / status)]
    History --> API[Authorized financial integrity APIs]
```

See [financial integrity](../financial-integrity.md), [Stage 6 verification](../runbooks/stage-6-verification.md) and [measured synthetic performance](../../reports/benchmarks/financial-integrity.md). The frontend foundation remains unchanged. Financial matching and verification stay deterministic; Stage 7 and later features are not introduced.


## Stage 7 evidence reliability and anomaly signals

The Trust Engine reads existing normalization findings, matching evidence and actual financial verification results. Five separate dimension results and explicit gates produce a versioned classification; there is no opaque average score. Independent anomaly rule/statistical/model findings are not financial discrepancies or fraud decisions. All sources remain immutable.

```mermaid
flowchart LR
    Evidence[Stage 1–6 immutable evidence and outcomes] --> Snapshot[Authorized as-of snapshot]
    Config[Versioned profiles / thresholds / model populations] --> Snapshot
    Snapshot --> Queue[(PostgreSQL assessment queue)]
    Queue --> Assessor[Existing worker: assessment mode]
    Assessor --> Trust[Five dimensions + hard gates]
    Assessor --> Signals[Rule / statistical / optional model signals]
    Trust --> History[(Immutable assessment history)]
    Signals --> Findings[(Anomalies / baselines / occurrences)]
    Findings --> Review[Append-only reviews]
    Signals --> Models[Explicit model evaluation and activation history]
```

Stage 7 uses NumPy/scikit-learn only for optional statistical model execution; financial truth remains deterministic in Stages 5–6. Metadata/model JSON is safe, tenant scoped and versioned. See [trust](../trust-engine.md), [anomaly detection](../anomaly-detection.md) and [Stage 7 verification](../runbooks/stage-7-verification.md). Real provider telemetry, production identity/RBAC and all Stage 8+ integrations remain future work.
