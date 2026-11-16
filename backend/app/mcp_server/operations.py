"""Loopback-only operational API; never a financial MCP HTTP transport."""
from fastapi import FastAPI,Response
from starlette.concurrency import run_in_threadpool


def create_operations_app(runtime):
    app=FastAPI(title='ReconX MCP operations',docs_url=None,redoc_url=None,openapi_url=None)
    @app.get('/health')
    def health():return {'status':'healthy','service':'mcp'}
    @app.get('/ready')
    async def ready(response:Response):
        try:
            await run_in_threadpool(runtime.readiness)
            return {'status':'ready','service':'mcp'}
        except Exception:
            response.status_code=503
            return {'status':'unavailable','service':'mcp'}
    @app.get('/metrics')
    def metrics():return runtime.metrics_snapshot()
    return app
