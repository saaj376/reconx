from pathlib import Path
from decimal import Decimal
from typing import Literal
from pydantic import Field,SecretStr
from pydantic_settings import BaseSettings,SettingsConfigDict

WORKFLOW_VERSION='investigator-v1'


class InvestigatorSettings(BaseSettings):
    model_config=SettingsConfigDict(env_prefix='INVESTIGATOR_',env_file=Path(__file__).resolve().parents[3]/'.env',extra='ignore',env_ignore_empty=True)
    enabled: bool=False
    llm_provider: Literal['openai']='openai'
    llm_model: str=Field(default='',max_length=100)
    llm_api_key: SecretStr|None=None
    llm_query_model: str=Field(default='',max_length=100)
    llm_report_model: str=Field(default='',max_length=100)
    input_usd_per_million: Decimal|None=Field(default=None,ge=0)
    cached_input_usd_per_million: Decimal|None=Field(default=None,ge=0)
    output_usd_per_million: Decimal|None=Field(default=None,ge=0)
    max_steps: int=Field(default=60,ge=15,le=100)
    max_tool_calls: int=Field(default=8,ge=1,le=15)
    max_model_calls: int=Field(default=3,ge=1,le=5)
    token_budget: int=Field(default=40000,ge=1000,le=100000)
    max_output_tokens: int=Field(default=1200,ge=128,le=3000)
    max_context_bytes: int=Field(default=12000,ge=2048,le=24000)
    max_state_bytes: int=Field(default=524288,ge=16384,le=1048576)
    deadline_seconds: int=Field(default=120,ge=10,le=300)
    tool_timeout_seconds: int=Field(default=20,ge=1,le=30)
    model_timeout_seconds: int=Field(default=25,ge=1,le=40)
    max_pending: int=Field(default=50,ge=1,le=500)
    retention_days: int=Field(default=30,ge=1,le=365)
    requests_per_hour: int=Field(default=20,ge=1,le=100)
