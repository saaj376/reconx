"""ReconX ASGI entry point and application assembly."""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.health import router as health_router
from app.api.router import router as api_router
from app.core.config import get_settings
from app.core.exceptions import install_exception_handlers
from app.database.session import get_engine
from app.observability.logging import configure_logging
from app.schemas.system import ApplicationInfo
from app.ingestion.limits import UploadLimitMiddleware

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    if get_engine.cache_info().currsize:
        get_engine().dispose()
        get_engine.cache_clear()

def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                       allow_credentials=False, allow_methods=["GET", "POST", "PATCH"], allow_headers=["Accept", "Content-Type", "Authorization"])
    app.add_middleware(UploadLimitMiddleware, max_bytes=settings.ingestion_max_upload_bytes)
    install_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_router)

    @app.get("/", response_model=ApplicationInfo, tags=["system"])
    def root() -> ApplicationInfo:
        return ApplicationInfo(name=settings.app_name, version=settings.app_version)

    return app

app = create_app()
