# Stage 9 file manifest

Existing Stage 8 implementation is preserved. No local credentials are included.

## Created

- `backend/app/api/intelligence.py`
- `backend/app/mcp_server/configuration.py`
- `backend/app/mcp_server/operations.py`
- `backend/app/mcp_server/prompts.py`
- `backend/app/mcp_server/resources.py`
- `backend/app/mcp_server/runtime.py`
- `backend/app/mcp_server/schemas/__init__.py`
- `backend/app/mcp_server/schemas/inputs.py`
- `backend/app/mcp_server/schemas/outputs.py`
- `backend/app/mcp_server/security/__init__.py`
- `backend/app/mcp_server/security/authentication.py`
- `backend/app/mcp_server/server.py`
- `backend/app/mcp_server/tools/__init__.py`
- `backend/app/mcp_server/tools/catalogue.py`
- `backend/app/models/mcp_report.py`
- `backend/app/services/access.py`
- `backend/app/services/intelligence.py`
- `backend/app/services/intelligence_evidence.py`
- `backend/app/services/matching_projection.py`
- `backend/mcp_stdio.py`
- `backend/migrations/versions/0013_mcp_reports.py`
- `backend/tests/mcp/conftest.py`
- `backend/tests/mcp/test_contracts.py`
- `backend/tests/mcp/test_schema_unit.py`
- `backend/tests/mcp/test_sdk.py`
- `docs/examples/mcp-client.example.json`
- `docs/mcp-server.md`
- `docs/runbooks/stage-9-verification.md`
- `docs/stage-9-implementation-plan.md`
- `reports/stage-9-files.md`
- `reports/tests/stage-9-backend.xml`
- `reports/tests/stage-9-mcp.xml`

## Modified

- `.env.example`
- `README.md`
- `backend/app/api/access.py`
- `backend/app/api/matching.py`
- `backend/app/api/router.py`
- `backend/app/mcp_server/README.md`
- `backend/app/models/__init__.py`
- `backend/requirements.txt`
- `backend/tests/test_canonical.py`
- `docs/implementation-status.md`
- `docs/threat-model/README.md`
