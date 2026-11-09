"""Liveness is independent from database readiness."""
import logging
from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.schemas.system import HealthResponse

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)

@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="healthy", service="application")

@router.get("/health/database", response_model=HealthResponse, responses={503: {"model": HealthResponse}})
def database_health(response: Response, db: Session = Depends(get_db)) -> HealthResponse:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.warning("Database readiness check failed")
        response.status_code = 503
        return HealthResponse(status="unhealthy", service="database")
    return HealthResponse(status="healthy", service="database")
