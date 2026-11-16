"""Local STDIO policy. Remote HTTP is deliberately not an enabled transport."""
from pathlib import Path
from typing import Literal
from pydantic import Field, SecretStr, AwareDatetime
from pydantic_settings import BaseSettings, SettingsConfigDict

SDK_VERSION='1.26.0'
PROTOCOL_VERSION='2025-11-25'


class MCPSettings(BaseSettings):
    model_config=SettingsConfigDict(env_prefix='MCP_',env_file=Path(__file__).resolve().parents[3]/'.env',extra='ignore',env_ignore_empty=True)
    enabled: bool=False
    transport: Literal['stdio']='stdio'
    access_token: SecretStr | None=None
    local_role: Literal['reader','investigator','operator']='reader'
    local_scopes: list[str]=['reconx:read']
    token_expires_at: AwareDatetime | None=None
    deadline_seconds: float=Field(default=10,ge=0.05,le=30)
    max_output_bytes: int=Field(default=131072,ge=2048,le=524288)
    max_input_bytes: int=Field(default=32768,ge=1024,le=65536)
    max_queries: int=Field(default=600,ge=5,le=1500)
    requests_per_minute: int=Field(default=60,ge=1,le=1000)
    max_concurrent: int=Field(default=2,ge=1,le=4)
    operations_port: int=Field(default=8766,ge=1024,le=65535)
