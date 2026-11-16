"""Pluggable structured model provider. No tool execution is available inside this adapter."""
from dataclasses import dataclass
from decimal import Decimal
from app.ai_investigator.prompts import static_context, PROMPT_VERSION
import asyncio
import copy
from typing import Protocol
import httpx
from app.ingestion.payloads import parse_json,canonical


class ModelError(Exception):
    def __init__(self,code):self.code=code;super().__init__(code)


@dataclass(frozen=True)
class ModelResult:
    output:dict
    input_tokens:int
    output_tokens:int
    model_version:str
    attempts:int=1
    cached_input_tokens:int=0
    prompt_version:str=PROMPT_VERSION
    static_cache_status:str='unavailable'
    estimated_cost_usd:str|None=None


class ModelProvider(Protocol):
    async def structured(self,schema,payload,max_output_tokens:int)->ModelResult:...


def strict_schema(schema):
    schema=copy.deepcopy(schema)
    def visit(node):
        if isinstance(node,dict):
            node.pop('default',None)
            if node.get('type')=='object':node['additionalProperties']=False;node['required']=list(node.get('properties',{}))
            for item in node.values():visit(item)
        elif isinstance(node,list):
            for item in node:visit(item)
    visit(schema);return schema


class OpenAIProvider:
    def __init__(self,settings,*,transport=None,namespace='local'):self.settings=settings;self.transport=transport;self.namespace=namespace

    async def structured(self,schema,payload,max_output_tokens):
        if not self.settings.llm_api_key or not self.settings.llm_model:raise ModelError('model_not_configured')
        context,cache_status,digest=await static_context(strict_schema(schema.model_json_schema()),self.namespace)
        selected_model=(self.settings.llm_query_model if schema.__name__=='Interpretation' else self.settings.llm_report_model) or self.settings.llm_model
        request={'model':selected_model,'store':False,'max_output_tokens':max_output_tokens,
            'input':[{'role':'system','content':context['instructions']},
                {'role':'user','content':canonical(payload)}],
            'text':{'format':{'type':'json_schema','name':schema.__name__,'strict':True,'schema':context['schema']}}}
        async with httpx.AsyncClient(timeout=self.settings.model_timeout_seconds,follow_redirects=False,transport=self.transport) as client:
            for attempt in range(2):
                try:
                    async with client.stream('POST','https://api.openai.com/v1/responses',json=request,
                        headers={'Authorization':'Bearer '+self.settings.llm_api_key.get_secret_value()}) as response:
                        body=bytearray()
                        async for chunk in response.aiter_bytes():
                            body.extend(chunk)
                            if len(body)>262144:raise ModelError('model_response_too_large')
                        status=response.status_code
                        if status==429 or status>=500:
                            if attempt==0:await asyncio.sleep(0.2);continue
                            raise ModelError('model_rate_limited' if status==429 else 'model_unavailable')
                        if status in (401,403):raise ModelError('model_authentication_failed')
                        if status!=200:raise ModelError('model_request_rejected')
                        data=parse_json(bytes(body))
                except (httpx.TimeoutException,httpx.NetworkError):
                    if attempt==0:continue
                    raise ModelError('model_timeout') from None
                except httpx.HTTPError:raise ModelError('model_unavailable') from None
                if data.get('status')!='completed':raise ModelError('model_incomplete_response')
                texts=[part['text'] for output in data.get('output',[]) for part in output.get('content',[]) if part.get('type')=='output_text']
                if len(texts)!=1:raise ModelError('model_invalid_output')
                try:validated=schema.model_validate(parse_json(texts[0]))
                except Exception:raise ModelError('model_invalid_output') from None
                usage=data.get('usage',{});incoming=usage.get('input_tokens');outgoing=usage.get('output_tokens')
                if type(incoming) is not int or type(outgoing) is not int or min(incoming,outgoing)<0:raise ModelError('model_usage_unavailable')
                version=data.get('model',self.settings.llm_model)
                if not isinstance(version,str) or len(version)>100:raise ModelError('model_invalid_output')
                cached=usage.get('input_tokens_details',{}).get('cached_tokens',0)
                if type(cached) is not int or cached<0 or cached>incoming:raise ModelError('model_usage_unavailable')
                rates=(self.settings.input_usd_per_million,self.settings.cached_input_usd_per_million,self.settings.output_usd_per_million)
                estimate=None
                if all(rate is not None for rate in rates) and attempt==0 and selected_model==self.settings.llm_model:
                    estimate=str((Decimal(incoming-cached)*rates[0]+Decimal(cached)*rates[1]+Decimal(outgoing)*rates[2])/Decimal(1000000))
                return ModelResult(validated.model_dump(mode='json'),incoming,outgoing,version,attempt+1,cached,PROMPT_VERSION,cache_status,estimate)
        raise ModelError('model_unavailable')


PROVIDERS={'openai':OpenAIProvider}

def model_factory(settings,namespace="local"):
    if settings.llm_provider not in PROVIDERS:raise ModelError('model_provider_unsupported')
    return PROVIDERS[settings.llm_provider](settings,namespace=namespace)
