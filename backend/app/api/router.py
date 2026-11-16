"""Versioned system API."""

from fastapi import APIRouter, Depends
from app.core.config import Settings, get_settings
from app.schemas.system import SystemInfo

router = APIRouter(prefix="/api/v1")


@router.get("/system/info", response_model=SystemInfo, tags=["system"])
def system_info(settings: Settings = Depends(get_settings)) -> SystemInfo:
    return SystemInfo(name=settings.app_name, version=settings.app_version)


from app.api.entities import router as entity_router

from app.api.matching import router as matching_router
router.include_router(matching_router)
router.include_router(entity_router)

from app.api.ingestion import router as ingestion_router, webhooks
router.include_router(ingestion_router)
from app.api.paypal_webhooks import router as paypal_webhooks
router.include_router(paypal_webhooks)
router.include_router(webhooks)

from app.api.normalization import router as normalization_router
router.include_router(normalization_router)

from app.api.integrity import router as integrity_router
router.include_router(integrity_router)

from app.api.trust import router as trust_router
router.include_router(trust_router)

from app.api.connections import router as connections_router
router.include_router(connections_router)

from app.api.intelligence import router as intelligence_router
router.include_router(intelligence_router)

from app.api.investigations import router as investigations_router
router.include_router(investigations_router)

from app.api.dashboard import router as dashboard_router
router.include_router(dashboard_router)
