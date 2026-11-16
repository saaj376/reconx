# ReconX

ReconX is an open-source, provider-agnostic financial intelligence and cross-platform payment reconciliation platform. This repository implements **Stage 7 of 12: Trust Engine and anomaly detection**, building on the infrastructure, canonical model, ingestion, normalization, deterministic matching and financial verification in Stages 1–6.

Financial truth must come from deterministic, auditable rules and source evidence. AI may investigate and explain, but must never independently determine financial truth or authorize consequential financial operations.

## Architecture and stack

A React + TypeScript SPA talks to a versioned FastAPI HTTP API. SQLAlchemy sessions connect to a dedicated PostgreSQL database using psycopg. Alembic manages schema evolution. Docker Compose provides a reproducible local API, frontend, database, Redis and ingestion worker environment with persistent database storage.

- Backend: Python 3.12+, FastAPI, Uvicorn, SQLAlchemy 2.x, Alembic, Pydantic v2, pydantic-settings, psycopg 3; NumPy and scikit-learn for optional statistical models.
- Frontend: React 19, TypeScript, Vite, Tailwind CSS 4, React Router.
- Infrastructure: PostgreSQL 17 (including durable ingestion queue), Redis 7 (wakeup hints), Docker and Docker Compose, Git/GitHub.
- Checks: pytest/httpx, Vitest, Testing Library, TypeScript compiler, Vite build.

See [system architecture](docs/architecture/system-overview.md), [canonical schema and ER diagram](docs/architecture/canonical-data-model.md), [Stage 1 verification](docs/runbooks/stage-1-verification.md), and [Stage 2 verification](docs/runbooks/stage-2-verification.md).

## Repository structure

The repository root is the ReconX project; no extra nested `reconx/` directory is needed.

```text
.
├── backend/
│   ├── app/
│   │   ├── api/                  # HTTP endpoints and versioned router
│   │   ├── connectors/           # Future provider adapters
│   │   ├── ingestion/            # Durable source ingestion
│   │   ├── normalization/        # Versioned canonical normalization
│   │   ├── reconciliation/       # Deterministic matching and allocation
│   │   ├── financial_integrity/  # Exact financial verification
│   │   ├── trust_engine/         # Five explainable trust dimensions
│   │   ├── anomaly_detection/    # Rules, statistics and optional models
│   │   ├── mcp_server/           # Future MCP tools
│   │   ├── ai_guardrails/        # Future AI boundaries
│   │   ├── observability/        # JSON logging
│   │   ├── models/               # Typed canonical entities and junctions
│   │   ├── schemas/              # Pydantic response contracts
│   │   ├── services/             # Tenant-scoped foundational persistence
│   │   ├── core/                 # Settings and exception handlers
│   │   ├── database/             # Engine, sessions, declarative base
│   │   ├── cli.py                # Operator-only tenant provisioning
│   │   └── main.py
│   ├── migrations/versions/      # Canonical schema and integrity migrations
│   ├── tests/
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── pyproject.toml
│   ├── Dockerfile
│   └── alembic.ini
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── layouts/
│   │   ├── services/
│   │   ├── hooks/
│   │   ├── types/
│   │   ├── assets/
│   │   ├── routes/
│   │   ├── styles.css
│   │   └── main.tsx
│   ├── public/
│   ├── package.json
│   ├── package-lock.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── nginx.conf
│   └── Dockerfile
├── datasets/{synthetic,fixtures}/
├── docs/{architecture,provider-mappings,threat-model,runbooks}/
├── docker-compose.yml
├── .env.example
├── .gitignore
├── README.md
└── LICENSE
```

Reserved Python packages have `__init__.py` and responsibility READMEs. Reserved asset, dataset, and documentation directories also contain explanatory READMEs.

## Prerequisites

- Python 3.12 or newer for local backend development.
- Node.js 24 LTS and npm for frontend development.
- Docker Engine and Docker Compose v2+ for the full container stack (or a local PostgreSQL 17 server).
- Git.

## Installation and environment

Clone this repository and run all root commands from the checkout:

```bash
cp .env.example .env
# Edit .env and replace POSTGRES_PASSWORD with a unique local password.
```

Never commit `.env`. `.env.example` contains placeholders only. No actual `.env` is supplied. Settings load the root `.env` independently of the backend working directory; process environment takes precedence. PostgreSQL credentials are assembled as a SQLAlchemy URL object, so special characters in passwords do not require manual URL escaping.

| Variable | Purpose / example |
| --- | --- |
| `APP_NAME`, `APP_VERSION` | Public app identity (`ReconX`, `0.1.0`) |
| `ENVIRONMENT` | Runtime label (`development`) |
| `LOG_LEVEL` | Standard Python logging level (`INFO`) |
| `CORS_ORIGINS` | JSON array of exact allowed browser origins |
| `POSTGRES_HOST` | `localhost` locally; Compose forces `postgres` internally |
| `POSTGRES_PORT` | Local PostgreSQL port / host mapping (default `5432`); Compose uses `5432` internally |
| `POSTGRES_DB`, `POSTGRES_USER` | Dedicated database and user (`reconx`) |
| `POSTGRES_PASSWORD` | Required local password; no source-code default |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | Connections per API worker (`5`, `5`) |
| `BACKEND_PORT`, `FRONTEND_PORT` | Compose host ports (`8000`, `5173`) |
| `VITE_API_BASE_URL` | Browser-reachable API URL (`http://localhost:8000`) |

Vite reads the root `.env`; `VITE_` variables are public and compiled into frontend assets. Rebuild the frontend after changing `VITE_API_BASE_URL`. Container service names such as `backend` are not browser hostnames. Changing host ports requires matching frontend URL and CORS updates. Local Uvicorn/Vite CLI ports are set separately from Compose port mappings.

## Run with Docker Compose

```bash
docker compose up -d --build --wait
docker compose exec backend alembic upgrade head
docker compose ps
```

Open the workspace at <http://localhost:5173>, API at <http://localhost:8000>, and Swagger UI at <http://localhost:8000/docs>. The frontend is a production static build served by unprivileged Nginx; nested SPA routes fall back to `index.html`.

PostgreSQL readiness gates backend startup, and backend database readiness gates frontend startup. A one-shot migration service applies Alembic upgrades before ingestion background processes start; API workers do not run migrations. Stage 2 installs 19 entity/junction tables; Stage 3 adds eight workflow tables, plus the Alembic version table. Services bind to loopback for local development. This is a production-oriented foundation, not a public production deployment: TLS, authentication, tenant authorization, separate migration/runtime database roles, secret management and backups require later hardening.

```bash
docker compose logs -f backend
docker compose down
# Persistent database data remains in the postgres_data volume.
```

## Run locally without Docker

Create a PostgreSQL role and dedicated database using an administrator connection:

```sql
CREATE ROLE reconx LOGIN;
-- In psql, use \password reconx to enter the password interactively.
CREATE DATABASE reconx OWNER reconx;
```

Set the same credentials and local hostname in root `.env`. Alternatively, start only the database with `docker compose up -d postgres`.

Backend (terminal 1):

```bash
python3.12 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements-dev.txt
cd backend
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Frontend (terminal 2):

```bash
cd frontend
npm ci
npm run dev
```

## API endpoints

| Method | Path | Result |
| --- | --- | --- |
| GET | `/` | App `name`, `version`, `status: running` |
| GET | `/health` | Process liveness: `status: healthy`, `service: application` |
| GET | `/health/database` | `SELECT 1`; 200 healthy or 503 unhealthy, `service: database` |
| GET | `/api/v1/system/info` | Public name, version, API version and stage only |
| GET | `/docs` | Interactive Swagger UI |
| GET | `/openapi.json` | OpenAPI schema |

Errors use `{"error":{"code":"...","message":"..."}}`. Database readiness uses its health contract even on 503. Unhandled errors return a sanitized 500. Liveness intentionally remains healthy when PostgreSQL is unavailable. Neither health checks nor system info expose hostnames, passwords or connection URLs. Application logs are JSON and exclude SQL exception text and request bodies.

## Database and migrations

SQLAlchemy uses pre-ping, 5 pooled connections plus 5 overflow per worker, 10-second pool acquisition timeout, 3-second connection timeout and 30-minute recycling. Each request owns a session; services must explicitly commit successful writes. Closing a session rolls back uncommitted work. Shared declarative metadata has stable constraint naming.

```bash
cd backend
alembic current
alembic upgrade head
alembic downgrade base
alembic upgrade head
# In future stages, import new models in migrations/env.py before autogeneration:
alembic revision --autogenerate -m "describe schema change"
```

The original foundation revision remains unchanged; later revisions add the complete canonical schema and PostgreSQL integrity triggers. Composite tenant foreign keys, currency-safe allocations, immutable evidence, explicit historical manifests and balanced journals are implemented in Stage 2. Production authentication, authorization and database row-level security remain future security work.

## Testing

```bash
cd backend
.venv/bin/python -m pytest -q
# With PostgreSQL running and root .env configured:
RUN_DB_TESTS=1 .venv/bin/python -m pytest -q
cd ../frontend
npm test
npm run build
```

The default backend suite tests schema contracts and mocks database readiness; PostgreSQL model, service, API and migration tests are explicitly skipped unless `RUN_DB_TESTS=1`. Frontend tests cover all seven routes, truthful connectivity states, unknown routes, and API failures/cancellation. No fake financial metrics are displayed.

For manual communication checks:

```bash
curl --fail http://localhost:8000/health/database
curl --fail http://localhost:8000/api/v1/system/info
curl -i -X OPTIONS http://localhost:8000/api/v1/system/info \
  -H 'Origin: http://localhost:5173' -H 'Access-Control-Request-Method: GET'
```

## Troubleshooting

- **Missing password / invalid CORS:** copy `.env.example`, set the password and use a valid JSON string array for `CORS_ORIGINS`.
- **Database readiness 503:** inspect `docker compose ps` and database logs; confirm credentials, database name and port. Compose uses `postgres:5432`; native development uses `localhost`.
- **Password changed but database rejects it:** initialized volumes retain the original role password. Update the database role password deliberately; changing `.env` does not reset existing database users. Avoid deleting volumes containing data.
- **Port already in use:** change `BACKEND_PORT`, `FRONTEND_PORT` or `POSTGRES_PORT`, then update `VITE_API_BASE_URL` and `CORS_ORIGINS`. Stop conflicting local processes.
- **Browser cannot reach API:** use a browser-reachable API hostname, confirm CORS matches the page origin exactly, and rebuild frontend after configuration changes.
- **Alembic cannot import app:** execute commands inside `backend/`; `alembic.ini` also adds its own directory to the import path.
- **Docker socket access denied:** use an account authorized to access Docker or your environment's approved escalation mechanism.
- **Stale frontend:** rebuild containers or restart Vite after environment changes.

## Scope and license

MIT licensed. Stage 2 adds the canonical financial model and basic persistence APIs. Stage 3 adds CSV/JSON imports, generic verified webhooks, event registry, outbox, durable workers, retries and replay. Stage 4 adds deterministic normalization and validation. Stage 5 adds deterministic matching and conserved allocations. Stage 6 adds exact financial verification. Live payment integration, MCP server and AI investigator remain future work.

## Stage 2 canonical financial architecture

The [canonical model document](docs/architecture/canonical-data-model.md) describes every entity, relationship, cardinality, currency rule and database safeguard, with an actual Mermaid ER diagram. Its [standalone Mermaid source](docs/architecture/canonical-data-model.mmd) can also be opened in Mermaid tooling.

The 12 requested entity families are implemented, plus explicit canonical payments, balanced ledger journals, run-input manifests and relationship/allocation tables. Money uses BIGINT minor units and exact NUMERIC/Decimal values. Raw evidence, normalized observations, allocations, journals and historical reconciliation snapshots are immutable. Reconciliation runs and match groups only record supplied data; no matching or execution algorithm exists.

The current frontend remains the Stage 1 shell with planned-feature placeholders. Stage 2 entity management is available through the development API and Swagger; it is not wired into those placeholder pages.

### Apply Stage 2 migrations

```bash
docker compose up -d --build --wait
docker compose exec backend alembic upgrade head
docker compose exec backend alembic current
docker compose exec backend alembic check
```

The original migration is retained. Forward migrations `0002_canonical` through `0005_snapshot_completeness` create the canonical schema and PostgreSQL integrity guards. Never downgrade a database containing financial evidence casually; rollback testing is performed only in disposable schemas.

### Provision a tenant and enable local entity management

Entity APIs are **disabled by default**. A bearer token grants access to exactly one server-configured tenant; this is a local development facility, not production authorization.

1. Apply migrations, then provision a tenant as an operator:

   ```bash
   docker compose exec backend python -m app.cli provision-tenant --slug local-merchant --name "Local Merchant"
   ```

2. In your ignored root `.env`, set `DEV_TENANT_ID` to the printed UUID, generate a random token of at least 32 characters for `DEV_API_TOKEN`, and set `DEV_API_ENABLED=true`. Keep `ENVIRONMENT=development`. For example, `openssl rand -hex 32` produces a suitable token. Never place this token in a `VITE_` variable.
3. Recreate the backend to load the changed environment:

   ```bash
   docker compose up -d --wait backend
   ```

4. Open Swagger UI and use **Authorize** with the development bearer token. Requests cannot choose a tenant or actor. Creating additional tenants remains an operator command; `/tenants` exposes only the configured organization.

For native development, run `python -m app.cli provision-tenant ...` from `backend/`, update root `.env`, then restart Uvicorn. Development API enablement outside `development`/`test` is rejected at startup.

### Entity endpoints

All paths below have the `/api/v1` prefix. Lists return `{items, total, limit, offset}`; default limit is 50, maximum 100. Each listed resource also supports `GET /{id}`. UUIDs from other tenants return 404.

| Resource | Operations beyond GET | Supported list filters |
| --- | --- | --- |
| `/tenants` | PATCH `/{id}` display name/status; no public provisioning | none |
| `/providers` | POST; PATCH `/{id}` status | name |
| `/raw-events` | POST immutable evidence | provider_id, provider_event_id, payload_hash |
| `/financial-events` | POST immutable observation | provider_id, raw_event_id, canonical_payment_id, event_type |
| `/canonical-payments` | POST explicit identity | none |
| `/payment-references` | POST | provider_id, canonical_payment_id, provider_reference |
| `/event-payment-references` | POST explicit linkage | financial_event_id, payment_reference_id |
| `/settlements` | POST declared batch components | provider_id, external_batch_reference |
| `/settlement-allocations` | POST partial component allocation | settlement_batch_id, financial_event_id |
| `/payouts` | POST declared payout | provider_id, external_payout_reference |
| `/payout-allocations` | POST partial batch allocation | payout_id, settlement_batch_id |
| `/ledger` | Read-only individual ledger entries | journal_id, account_reference, transaction_reference |
| `/ledger-journals` | POST atomic balanced journal with entries | transaction_reference |
| `/match-groups` | POST supplied outcome/evidence with members | reconciliation_run_id, match_status |
| `/discrepancies` | POST manual observation; PATCH `/{id}` status/assignment | reconciliation_run_id, match_group_id, status |
| `/reconciliation-runs` | POST immutable manifest with input_event_ids | run_reference, status |
| `/audit-events` | Read-only; writes generated internally | target_id, financial_event_id, target_type |

POST returns 201. Invalid input returns 422; duplicate identities or database integrity conflicts return a sanitized 409; missing records return 404. Missing/incorrect tokens return 401, inactive configured tenants return 403, and disabled entity management returns 404. Evidence deletion and edits are intentionally unavailable. Journals, run manifests and group memberships are written atomically with their parent; there are no endpoints for adding historical children later.

For a financial event, send `amount_decimal` as a JSON string and preserve `original_amount` exactly. If precision is known, supply the exact integer `amount_minor` and explicit `currency_exponent`; otherwise omit both. See Swagger schemas for required fields and complete examples of nested journal/run/group structures.

### Stage 2 tests

```bash
cd backend
.venv/bin/python -m pytest -q
RUN_DB_TESTS=1 .venv/bin/python -m pytest -q
cd ../frontend
npm test
npm run build
```

PostgreSQL tests create/drop uniquely named test schemas in the configured database, never the database itself. The test user needs schema/role creation rights for isolated migration and ordinary-role protection tests; use a disposable local PostgreSQL database. The Compose development database user has those rights. Tests using real database behavior are explicitly skipped without `RUN_DB_TESTS=1`. Tests cover exact monetary values, 16 event types, tenant-consistent foreign keys, partial allocations, concurrent over-allocation, immutable evidence, balanced journals, snapshot freeze, ordinary-role audit protections, entity APIs and migration synchronization.

The [Stage 2 completion report](docs/runbooks/stage-2-verification.md) records the executed checks and remaining security/model limitations. See the [Stage 3 verification report](docs/runbooks/stage-3-verification.md) for ingestion checks.


## Stage 3 ingestion engine

See the [ingestion architecture](docs/architecture/ingestion-architecture.md) for models, five Mermaid diagrams, identity rules, API contracts, failure handling and operating procedures. Stage 3 marks evidence ready for a future consumer; it does not create normalized financial events.

```bash
docker compose up -d --build --wait
docker compose ps -a
docker compose logs worker dispatcher recovery
```

The `migrate` service upgrades the database before the dispatcher, worker and recovery services start. One worker processes one job at a time; increase concurrency explicitly with `docker compose up -d --scale worker=2`. PostgreSQL stores the durable queue. Redis AOF and bounded memory are configured, but Redis wakeup loss does not lose jobs. `INGESTION_MAX_PENDING` bounds import and event queues separately; other upload/chunk/retry limits are in `.env.example`.

For native operation, start Redis, set `REDIS_URL`, apply migrations, and run these in separate terminals from `backend/`:

```bash
.venv/bin/python -m app.ingestion.worker dispatcher
.venv/bin/python -m app.ingestion.worker worker
.venv/bin/python -m app.ingestion.worker recovery
```

Provision a tenant and configure `DEV_API_ENABLED`, `DEV_TENANT_ID` and `DEV_API_TOKEN` using the Stage 2 instructions above. Create an active provider with the provider API. Import/monitoring/replay endpoints require that operator bearer token. Example imports (export the token and provider UUID locally):

```bash
curl --fail-with-body http://localhost:8000/api/v1/ingestion/csv \
  -H "Authorization: Bearer $DEV_API_TOKEN" \
  -F "provider_id=$PROVIDER_ID" -F 'file=@events.csv'
curl --fail-with-body "http://localhost:8000/api/v1/ingestion/json?provider_id=$PROVIDER_ID" \
  -H "Authorization: Bearer $DEV_API_TOKEN" \
  -H 'Content-Type: application/json' --data-binary @events.json
curl --fail-with-body http://localhost:8000/api/v1/ingestion/jobs \
  -H "Authorization: Bearer $DEV_API_TOKEN"
```

These return durable job references. Poll `/ingestion/jobs/{id}`, `/errors`, `/events` and `/attempts`. Operational endpoints include `/ingestion/metrics`, `/queue-status`, `/health` and `/dead-letter`. Replay a terminal job/event with `POST /ingestion/jobs/{id}/replay` or `/events/{id}/replay`, JSON `{"request_key":"<new UUID>","reason":"Dependency restored"}`. Reuse the request key when retrying the replay request.

Webhooks are disabled by default until a server-controlled provider verification policy is configured. Follow the architecture document's ReconX HMAC example; no PayPal or Visa verifier is supplied. Never put webhook secrets or operator tokens in `VITE_` variables. Referenced secrets must be exported for native execution; Compose loads them from the ignored `.env`.

Duplicate rules prefer configured stable event/business identity. Imports otherwise use exact file checksum plus row position. Identical anonymous webhook payloads are not automatically duplicates; fingerprint identity is opt-in. Original files and webhook delivery bodies are retained, and conflicts never overwrite raw evidence.

Run all backend checks from `backend/` (the test configuration assumes that directory). The test fixture supplies a dummy password for unit tests, so explicitly load local `.env` before real-database tests:

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -c 'from dotenv import load_dotenv; load_dotenv("../.env", override=True); import os; os.environ["RUN_DB_TESTS"]="1"; import pytest; raise SystemExit(pytest.main(["-q"]))'
```

Integration tests use disposable schemas in the configured PostgreSQL database and need schema/role creation privileges. Keep Redis running at `REDIS_URL`. Fault injection covers retryable dependencies, lease expiry, interrupted imports, dispatcher rollback, Redis notification loss, commit failure and dead-letter replay. See the [completion report](docs/runbooks/stage-3-verification.md) for actual results and limits. Stage 4 is documented below; Stage 5 is documented below; Stage 6 is documented below.


## Stage 4 normalization and validation

The [normalization architecture](docs/architecture/normalization-architecture.md) documents adapter contracts, exact financial handling, validation rules, all APIs, four Mermaid diagrams and synthetic input/output examples. The [Stage 4 completion report](docs/runbooks/stage-4-verification.md) records executed tests and limits.

```bash
docker compose up -d --build --wait
docker compose logs normalizer
```

The migration service applies additive migrations `0007_normalization` and `0008_normalization_guards` before the new `normalizer` starts. Completed Stage 3 event handoffs are automatically scheduled once using the provider's `adapter_type` and mapping v1. Native execution from `backend/` uses `.venv/bin/python -m app.normalization.dispatcher`; `--once` performs one bounded sweep and work pass. One process handles one job at a time; scale deliberately with `docker compose up -d --scale normalizer=2`. Pending jobs and retries are durable PostgreSQL state, independent of Redis hints.

Supported contracts are `generic` (`generic-v1`, flat CSV/JSON), `internal_ledger` (`ledger-v1`, under `entry`), and explicitly **synthetic** `paypal`/`visa` mappings (`paypal-synthetic-v1`/`visa-synthetic-v1`). No real PayPal or Visa API coverage is claimed. See `datasets/fixtures/normalization/` for fixtures. Provider configuration is immutable; create a new provider configuration when changing adapter identity.

Generic records require `event_type`, `amount`, `currency`, `occurred_at`, and an explicit event/transaction/payment/ledger reference. Preserve amounts as decimal strings to retain their original spelling. Example:

```json
{"event_type":"CAPTURE","amount":"001.2300","currency":"usd","occurred_at":"2026-11-10T12:30:00+05:30","status":"CAPTURED","event_id":"synthetic-event","transaction_id":"synthetic-txn","order_id":"synthetic-order"}
```

This produces `capture`, Decimal `1.2300`, minor amount `123`, currency `USD`, UTC `2026-11-10T07:00:00+00:00`, and status `captured`. Original amount, timestamp, event type, status and references remain auditable. FinancialEvent.ingested_at preserves source receipt time. Unknown statuses remain `unknown` with warnings; unsafe amounts, currencies, timestamps and event types never enter canonical storage.

Amounts use Decimal without rounding, respect the pinned 0/2/3-decimal currency subset, and reject float/nonfinite/overflow/inexact values. Timezone-naive timestamps are not interpreted as UTC. Unknown or historical currencies outside the supported subset quarantine. Existing raw evidence is never edited.

Operator endpoints use the same opt-in development bearer access as Stage 2/3. Schedule older/manual raw events explicitly:

```bash
curl --fail-with-body "http://localhost:8000/api/v1/normalization/events/$RAW_EVENT_ID" \
  -H "Authorization: Bearer $DEV_API_TOKEN" -H 'Content-Type: application/json' \
  --data '{"request_key":"<UUID>","mapping_version":"v1","reason":"Operator normalization"}'
```

Poll `/api/v1/normalization/jobs/{job_id}` and `/normalization/history/{raw_event_id}`. View provider mappings/schemas, validation rules/results, `/quarantine`, and `/data-quality/{summary,providers,errors}`. Collection responses are paginated and tenant-scoped. Batch requests support up to 100 unique raw IDs with atomic admission.

Quarantine reviews permit only acknowledgment or a mapping-review decision. Reprocess with a reason, new request UUID and corrected mapping version; the original failed attempt and payload remain unchanged. Generic mapping v2 adds the explicit illustrative `SALE -> capture` alias to exercise this workflow. Only a new successful validation attempt can resolve quarantine. Rerunning identical versions reuses its canonical event while retaining a new attempt; changed versions create immutable revisions. Do not sum historical revisions as independent financial activity. Normalization does not select reconciliation truth.

Run the full backend integration suite using the `.env`-loading command in the Stage 3 section. Stage 4 tests include monetary boundaries, all event types, original timestamps, synthetic provider contracts, reproducibility, immutable history, concurrent jobs, failed commit rollback, review/reprocessing and tenant isolation. Stage 5 is documented below; Stage 6 is documented below.


## Stage 5 deterministic reconciliation and matching

The [reconciliation engine guide](docs/reconciliation-engine.md) describes policy/namespace configuration, six matching capabilities, immutable snapshots, global allocation capacity, review, discrepancies, APIs and performance limits. See the [Stage 5 verification report](docs/runbooks/stage-5-verification.md) and [synthetic golden dataset](datasets/synthetic/reconciliation/golden.json).

```bash
docker compose up -d --build --wait
docker compose logs reconciler
```

Migration `0009_matching` adds seven workflow/evidence tables around the existing runs, input manifests, match groups, members, discrepancies and audit records. The reconciler uses the existing Stage 3 worker entry point. Native execution from `backend/`:

```bash
.venv/bin/python -m app.ingestion.worker reconciliation
```

Create a run through `POST /api/v1/reconciliation/runs` with an idempotent request UUID, explicit source/target Stage 4 canonical event IDs, named datasets and a versioned policy. Then `POST /api/v1/reconciliation/runs/{run_id}/execute`; matching runs in the background. Either dataset may be empty to represent missing records. Poll run summary/results/candidates, match-group evidence, discrepancies and `/reviews/pending` using the existing development operator bearer token.

Exact cross-provider references require explicit guaranteed namespace bridges; identical-looking IDs are insufficient. Composite automatic matching requires a declared unique business key and provider pairs. Temporal windows never replace financial constraints. Partial/batch matching requires explicit policy permissions and, for pools, a declared batch identity. Multiple plausible or duplicated stable candidates remain ambiguous. Candidate/search limits fail closed.

All allocations use exact integer minor units. PostgreSQL constraints prevent cross-currency/tenant links, over-allocation and non-conserving group members. Global capacity cannot be reset by another policy or allocation-scope label. Repeated requests reuse their historical run; specify a new `snapshot_revision` UUID to deliberately capture fresh available balances. Stale concurrent snapshots produce conflicts rather than forced matches.

Reviews accept, reject or defer a frozen candidate using only a request key and reviewer comments. No reviewed amounts, currencies or source data are editable. Initial decisions remain immutable; effective result fields show later accepted allocations. Discrepancies are deduplicated with per-run occurrence history.

The golden dataset covers 23 clearly synthetic scenarios, including exact/composite/temporal matching, splits, partial refunds, settlements/payout pools, many-to-many, ambiguity, mismatches, missing records, duplicate identities, exhausted balances and tenant violations. Tests also check order independence, exact conservation properties, concurrent runs, direct SQL capacity protection and worker failure recovery. Run the full integration suite using the `.env`-loading command documented above.

Only canonical Stage 4 observations are reconciliation inputs; native settlement/payout/ledger evidence must first be represented through normalization. Stage 5 does not perform subset guessing or financial integrity computation; Stage 6 adds the verification layer below. Anomaly detection, AI/MCP, production provider integration and movement of money remain out of scope.


## Stage 6 financial integrity and settlement verification

The [financial integrity guide](docs/financial-integrity.md) describes the 24 rule families, exact money/rounding, versioned fee schedules, lifecycle/reserves, source-backed settlement and payout checks, double-entry validation, immutable evidence and all APIs. See the [implementation plan](docs/stage-6-implementation-plan.md), [completion report](docs/runbooks/stage-6-verification.md), [project metrics](docs/project-metrics.md) and [synthetic benchmark results](reports/benchmarks/financial-integrity.md).

```bash
docker compose up -d --build --wait
# Runs automatically as financial-verifier; standalone equivalent:
cd backend
python -m app.ingestion.worker financial-integrity
```

Submit an authorized `POST /api/v1/financial-integrity/verify` with a request UUID, completed reconciliation run ID and documented versioned policy. Optional settlement/payout/journal/fee-policy IDs must belong to the configured tenant. Select the applicable fee provider and chart of accounts where required. The API returns 202 after durable acceptance; poll `/financial-integrity/runs/{id}/summary` and `/results`. `/docs` lists typed request schemas. `financial_verification_status` is separate from Stage 5 relationship matching. Missing evidence or unsupported rules never produces VERIFIED; a ledger-only report cannot certify a complete reconciliation run.

Migration `0010_financial_integrity` is additive and preserves source evidence. It adds nullable statement/component links and explicit journal posting provenance plus five verification/history tables. Existing records are not assigned invented component zeros or completed posting status. Fee policies must declare source and rounding; all bundled schedules are synthetic, not actual provider prices. No source amounts, journal postings or allocations are modified by verification.

From the repository root, reproduce pure-engine synthetic performance measurements:

```bash
backend/.venv/bin/python backend/tests/benchmarks/financial_integrity/runner.py \
  --sizes 1000,10000,100000 --repetitions 3
```

JSON/CSV/Markdown reports include raw repetitions, phase times, environment, source hash and peak process memory. Optional `--query-run-id` measures indexed read-only queries against a labelled synthetic persisted report. These measurements are not live provider or database persistence throughput. The existing full PostgreSQL/Redis test command above includes Stage 6 regressions. Single-tenant development authorization is retained; production RBAC and pilot approval remain future requirements. Stop after Stage 6; Stage 7 has not begun.


## Stage 7 Trust Engine and anomaly detection

The [Trust Engine guide](docs/trust-engine.md) documents five separate dimensions, versioned predicate weights, explicit hard gates, completeness profiles, provenance and lifecycle-aware freshness. The [anomaly detection guide](docs/anomaly-detection.md) covers configured rules, historical statistics, optional Isolation Forest, immutable evidence, model release gates and auditable review. See [implementation status](docs/implementation-status.md), [Stage 7 verification report](docs/runbooks/stage-7-verification.md), [measured metrics](docs/project-metrics.md) and [synthetic benchmarks](reports/benchmarks/trust-engine.md).

```bash
docker compose up -d --build --wait
# Runs as the assessor service; standalone equivalent:
cd backend
python -m app.ingestion.worker assessment
```

Use the existing opt-in server-configured tenant/operator bearer access. Submit `/api/v1/trust/evaluate` with canonical entity/run references, request UUID and optional versioned policy/completeness profiles. Submit `/api/v1/anomalies/detect` with authorized provider IDs, aware reporting windows and a versioned anomaly policy. Both return durable job IDs; inspect `/assessment-jobs/{id}` for structured results. Collections paginate/filter; full schemas and all review/model endpoints are in `/docs`.

Stage 7 migration `0011_trust_anomaly` adds 13 assessment/history/model tables without modifying financial source tables. Trust reuses Stage 5 decisions and Stage 6 results; it never rematches or recalculates financial truth. Synthetic/manual provenance cannot become HIGH_TRUST. Statistical anomalies never create financial discrepancies, block accounts or authorize money movement. Reviews preserve original evidence and actor/comment history.

Optional models train only in bounded background processes, use one compatible population, retain safe JSON artifacts, and require explicit activation after passing labelled holdout thresholds. A measured tied-value failure is retained in the reports; the default minimum20-distinct-values gate rejects that population. No synthetic accuracy result is real-world fraud performance or production certification.

```bash
# From the repository root:
backend/.venv/bin/python backend/tests/benchmarks/trust_engine/runner.py \
  --sizes 1000,10000,100000 --repetitions 3
```

Reports export raw/aggregate JSON, CSV and Markdown, environment/source hashes, timings, memory and separate method-specific evaluation metrics. They measure pure Stage 7 functions, not database persistence or end-to-end financial throughput. The full RUN_DB_TESTS=1 test command above includes Stage 7 and all earlier regressions. Source snapshot, result, bucket, queue and model-time budgets are configurable through ASSESSMENT_* settings.

This describes the historical Stage 7 boundary; current implementation and acceptance status are recorded in [implementation status](docs/implementation-status.md).

## Stage 8 provider adapters and PayPal Sandbox

Read-only Sandbox acquisition, provider capability/connection management, durable paginated sync,
remote PayPal webhook verification and native normalization are implemented. Live Stage 8 acceptance
is **incomplete**: actual OAuth succeeds, but reporting/balances return 403. Webhook
configuration and connectivity are verified; genuine signed-event acceptance and actual
financial records remain unverified. Mock contract tests are not a substitute.

See [setup, architecture, API matrix and recovery](docs/provider-adapters.md),
[implementation plan/audit](docs/stage-8-implementation-plan.md) and
[verification report](docs/runbooks/stage-8-verification.md). Configure the new PayPal placeholders
in local `.env`, apply Alembic migration `0012_provider_connections`, start the `provider-sync` worker,
and open `/providers`. Never put client secrets in frontend settings.

```bash
# Repository root; loads .env without displaying credentials:
RUN_DB_TESTS=1 backend/.venv/bin/python backend/tests/run_stage8.py -q
# Actual Sandbox calls, after configuring credentials and reporting activity:
RUN_PAYPAL_LIVE=1 PAYPAL_REQUIRE_RECORDS=1 \
  backend/.venv/bin/python backend/tests/run_stage8.py tests/test_paypal_live.py -q
```

Visa has no selected API product/access and declares zero operational capabilities. Balance responses
are preserved as source evidence, not promoted into complete settlements. No PayPal write/money-movement,
production deployment, MCP server or LLM investigation functionality is introduced.

## Stage 9 MCP server

The independent local STDIO MCP server exposes ten typed tools, four resource families and five
prompts through the existing financial services. Default access is reader-only; controlled job requests
and report artifacts require explicit operator scope, authorization and idempotency keys. No financial
mutation tools, remote MCP HTTP, model-provider integration or Stage 10/LangGraph is included.

Apply migration `0013_mcp_reports`, configure the existing authorized local development tenant,
and connect a compatible host using [MCP setup/security documentation](docs/mcp-server.md) and the
[client configuration example](docs/examples/mcp-client.example.json). Actual official SDK client
connectivity and scoped queries are covered by automated STDIO subprocess tests. See the
[Stage 9 verification report](docs/runbooks/stage-9-verification.md). Stage 8 live Sandbox acceptance
remains separately pending; MCP connectivity does not establish live provider or production readiness.

## Stage 10 AI Investigator

A bounded LangGraph investigator now orchestrates actual Stage 9 MCP reads, validates evidence and
produces typed, cited reports. PostgreSQL checkpoints/journals support recovery and human review;
financial engines remain authoritative and all mutation/controlled-execution tools are excluded.
The initial API-backed model adapter is configurable and disabled until credentials/model are supplied.
Actual external model inference was not tested because no key was configured; fixture results are labelled.

See [setup, graph, APIs and guardrails](docs/ai-investigator.md),
[assessment/plan](docs/stage-10-implementation-plan.md),
[verification](docs/runbooks/stage-10-verification.md),
[synthetic examples](reports/evaluations/stage-10-examples.json) and
[measured fixture metrics](reports/evaluations/stage-10-metrics.json).
Apply migration `0014_investigations` and run the existing worker CLI in `investigation` mode.
Stage 11 and dashboard redesign have not started.

## Financial workspace and release evidence (Stages 11–12)

The React workspace now reads tenant-scoped financial APIs, with exact amount
rendering, explicit coverage, searchable references and investigator progress/review.
Optional OIDC verifies signed identities against server-owned tenant/role grants.
See the [Stage 11–12 runbook](docs/runbooks/stage-11-12.md) for configuration, tests,
CI/CD, encrypted backups, recovery evidence and the deliverable matrix.

**Production is not approved.** Live provider/model acceptance, production load/PITR,
complete staging deployment and G0–G6 owner sign-offs remain outstanding.

### Current PayPal testing results

See [Sandbox test steps and observed results](docs/runbooks/paypal-sandbox-testing.md).
Actual live tests: **1 passed, 2 failed, 6 skipped**. OAuth passed; reporting and balances
were denied. Simulator deliveries reach the webhook but return **400 Invalid PayPal
webhook signature**, expected for the remote verification method. A genuine signed
Sandbox event returning 202 has not yet been verified.
