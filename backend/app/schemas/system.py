"""Public application and health response contracts."""

from typing import Literal
from pydantic import BaseModel


class ApplicationInfo(BaseModel):
    name: str
    version: str
    status: Literal["running"] = "running"


class HealthResponse(BaseModel):
    status: Literal["healthy", "unhealthy"]
    service: str


class SystemInfo(BaseModel):
    name: str
    version: str
    api_version: str = "v1"
    stage: str = "deterministic_reconciliation"


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail
