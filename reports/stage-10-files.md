# Stage 10 files

No local credentials are included. Existing financial engines/MCP remain authoritative.

## Created

- `backend/app/ai_investigator/__init__.py`
- `backend/app/ai_investigator/checkpointer.py`
- `backend/app/ai_investigator/configuration.py`
- `backend/app/ai_investigator/evidence.py`
- `backend/app/ai_investigator/graph.py`
- `backend/app/ai_investigator/llm.py`
- `backend/app/ai_investigator/mcp_client.py`
- `backend/app/ai_investigator/repository.py`
- `backend/app/ai_investigator/schemas.py`
- `backend/app/ai_investigator/worker.py`
- `backend/app/api/investigations.py`
- `backend/app/models/investigation.py`
- `backend/migrations/versions/0014_investigations.py`
- `backend/tests/ai_investigator/conftest.py`
- `backend/tests/ai_investigator/test_api.py`
- `backend/tests/ai_investigator/test_evaluation.py`
- `backend/tests/ai_investigator/test_safety.py`
- `backend/tests/ai_investigator/test_workflows.py`
- `docs/ai-investigator.md`
- `docs/runbooks/stage-10-verification.md`
- `docs/stage-10-implementation-plan.md`
- `reports/evaluations/stage-10-examples.json`
- `reports/evaluations/stage-10-metrics.json`
- `reports/stage-10-files.md`
- `reports/tests/stage-10-backend.xml`
- `reports/tests/stage-10-investigator.xml`

## Modified

- `.env.example`
- `README.md`
- `backend/app/api/router.py`
- `backend/app/ingestion/worker.py`
- `backend/app/models/__init__.py`
- `backend/requirements.txt`
- `backend/tests/test_canonical.py`
- `docker-compose.yml`
- `docs/implementation-status.md`
- `docs/threat-model/README.md`
