# ReconX

ReconX is an open-source, provider-agnostic financial intelligence and cross-platform payment reconciliation platform. This repository implements **Stage 1 of 12: foundation only**.

Financial truth must come from deterministic, auditable rules and source evidence. AI may investigate and explain, but must never independently determine financial truth or authorize consequential financial operations.

## Architecture and stack

A React + TypeScript SPA talks to a versioned FastAPI HTTP API. SQLAlchemy sessions connect to a dedicated PostgreSQL database using psycopg. Alembic manages schema evolution. Docker Compose provides a reproducible three-service local environment with persistent database storage.

- Backend: Python 3.12+, FastAPI, Uvicorn, SQLAlchemy 2.x, Alembic, Pydantic v2, pydantic-settings, psycopg 3.
- Frontend: React 19, TypeScript, Vite, Tailwind CSS 4, React Router.
- Infrastructure: PostgreSQL 17, Docker and Docker Compose, Git/GitHub.
- Checks: pytest/httpx, Vitest, Testing Library, TypeScript compiler, Vite build.

See [system architecture](docs/architecture/system-overview.md) and [verification report](docs/runbooks/stage-1-verification.md).

## Repository structure

The repository root is the ReconX project; no extra nested `reconx/` directory is needed.

```text
.
├── backend/
│   ├── app/
│   │   ├── api/                  # HTTP endpoints and versioned router
│   │   ├── connectors/           # Future provider adapters
│   │   ├── ingestion/            # Future ingestion orchestration
│   │   ├── normalization/        # Future canonical normalization
│   │   ├── reconciliation/       # Future deterministic matching
│   │   ├── financial_integrity/  # Future ledger and settlement checks
│   │   ├── trust_engine/         # Future evidence-based assessments
│   │   ├── anomaly_detection/    # Future anomaly signals
│   │   ├── mcp_server/           # Future MCP tools
│   │   ├── ai_guardrails/        # Future AI boundaries
│   │   ├── observability/        # JSON logging
│   │   ├── models/               # Reserved; no financial models yet
│   │   ├── schemas/              # Pydantic response contracts
│   │   ├── services/             # Future application use cases
│   │   ├── core/                 # Settings and exception handlers
│   │   ├── database/             # Engine, sessions, declarative base
│   │   └── main.py
│   ├── migrations/versions/      # Empty foundation revision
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

PostgreSQL readiness gates backend startup, and backend database readiness gates frontend startup. Migrations are an explicit operator command, not an automatic action by every API worker. Stage 1 requires only the Alembic version table. Services bind to loopback for local development. This is a production-oriented foundation, not a public production deployment: TLS, authentication, tenant authorization, separate migration/runtime database roles, secret management and backups require later hardening.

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

The foundation revision intentionally creates no financial tables. Tenant identifiers, isolation policies and integrity constraints must be designed and tested in future stages before real financial data is accepted.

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

The default backend suite mocks database readiness success/failure; one explicit integration test is skipped unless `RUN_DB_TESTS=1`. Frontend tests cover all seven routes, truthful connectivity states, unknown routes, and API failures/cancellation. No fake financial metrics are displayed.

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

MIT licensed. Stage 2 has not begun. No canonical financial model, transaction ingestion, reconciliation algorithm, payment integration, MCP server or AI investigator is implemented.
