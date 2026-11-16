# Stage 8 file manifest

Local `.env` received missing blank Sandbox placeholders and remains ignored.

## Created

- `backend/app/api/connections.py`
- `backend/app/api/paypal_webhooks.py`
- `backend/app/connectors/base.py`
- `backend/app/connectors/live_smoke.py`
- `backend/app/connectors/mappings.py`
- `backend/app/connectors/paypal.py`
- `backend/app/connectors/registry.py`
- `backend/app/connectors/service.py`
- `backend/app/connectors/worker.py`
- `backend/app/models/connection.py`
- `backend/app/schemas/connection.py`
- `backend/migrations/versions/0012_provider_connections.py`
- `backend/tests/run_stage8.py`
- `backend/tests/test_paypal_live.py`
- `backend/tests/test_provider_adapters.py`
- `backend/tests/test_provider_sync.py`
- `docs/provider-adapters.md`
- `docs/runbooks/stage-8-verification.md`
- `docs/stage-8-implementation-plan.md`
- `frontend/src/pages/ProvidersPage.test.tsx`
- `frontend/src/pages/ProvidersPage.tsx`
- `reports/stage-8-files.md`
- `reports/tests/stage-8-backend.xml`
- `reports/tests/stage-8-provider-sync.xml`

## Modified

- `.env.example`
- `README.md`
- `backend/app/api/router.py`
- `backend/app/connectors/README.md`
- `backend/app/core/config.py`
- `backend/app/ingestion/service.py`
- `backend/app/ingestion/worker.py`
- `backend/app/models/__init__.py`
- `backend/app/normalization/adapters/__init__.py`
- `backend/app/normalization/base_adapter.py`
- `backend/app/normalization/service.py`
- `backend/app/observability/logging.py`
- `backend/requirements.txt`
- `backend/tests/test_canonical.py`
- `docker-compose.yml`
- `docs/implementation-status.md`
- `frontend/src/layouts/AppLayout.tsx`
- `frontend/src/routes/AppRoutes.tsx`
