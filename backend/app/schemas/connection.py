from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid')


class ConnectionCreate(Strict):
    provider_id: UUID
    name: str=Field(min_length=1,max_length=100)


class ConnectionUpdate(Strict):
    name: str=Field(min_length=1,max_length=100)


class ConnectionView(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id:UUID
    provider_id:UUID
    name:str
    provider_type:str
    environment:str
    status:str
    capabilities:list[str]
    last_successful_sync:datetime|None
    last_sync_status:str|None
    created_at:datetime
    updated_at:datetime


class SyncRequest(Strict):
    request_key:UUID
    start:AwareDatetime|None=None
    end:AwareDatetime|None=None
    kind:Literal['transactions','order','authorization','capture','refund','balances']='transactions'
    resource_id:str|None=Field(default=None,pattern=r'^[A-Za-z0-9_-]{1,100}$')

    @model_validator(mode='after')
    def resource(self):
        if (self.kind in ('order','authorization','capture','refund')) != bool(self.resource_id):
            raise ValueError('Resource retrieval requires its identifier; reporting does not')
        return self


class SyncView(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id:UUID
    connection_id:UUID
    provider_id:UUID
    status:str
    kind:str
    requested_start:datetime
    requested_end:datetime
    started_at:datetime|None
    completed_at:datetime|None
    checkpoint:int
    retrieved:int
    accepted:int
    rejected:int
    duplicates:int
    failed:int
    retry_count:int
    next_retry_at:datetime|None
    last_error:str|None
    created_at:datetime
