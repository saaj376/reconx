"""Actual official SDK boundary. Financial records are never queried through the job repository."""
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
import os
import sys
import jsonschema
from mcp import ClientSession
from mcp.client.stdio import stdio_client as stdio_client_transport,StdioServerParameters
from app.mcp_server.tools.catalogue import TOOLS
from app.mcp_server import resources
from app.mcp_server.schemas.outputs import Response
from app.ingestion.payloads import canonical,parse_json

ALLOWED_TOOLS=frozenset({'get_transactions','get_transaction_details','get_authorization_discrepancies',
    'detect_fee_anomalies','detect_duplicate_transactions','get_settlement_health','investigate_discrepancy'})


class ToolError(Exception):
    def __init__(self,code):self.code=code;super().__init__(code)


class MCPClient:
    def __init__(self,session,context,settings):self.session=session;self.context=context;self.settings=settings;self.tools={}
    async def discover(self):
        response=await self.session.list_tools()
        self.tools={tool.name:tool for tool in response.tools if tool.name in ALLOWED_TOOLS}
        return sorted(self.tools)
    async def call(self,name,arguments,*,resource=False,correlation_id=None):
        if resource:
            try:spec,args=resources.resolve(name)
            except Exception:raise ToolError('resource_not_allowed') from None
            if arguments:raise ToolError('resource_arguments_rejected')
            result=await self.session.read_resource(name)
            if len(result.contents)!=1 or not hasattr(result.contents[0],'text'):raise ToolError('malformed_resource_response')
            payload=parse_json(result.contents[0].text)
        else:
            if name not in ALLOWED_TOOLS or name not in self.tools:raise ToolError('tool_not_allowed')
            spec=TOOLS[name]
            try:
                jsonschema.validate(arguments,self.tools[name].inputSchema)
                spec.input.model_validate(arguments)
            except Exception:raise ToolError('tool_arguments_invalid') from None
            result=await self.session.call_tool(name,arguments,read_timeout_seconds=timedelta(seconds=self.settings.tool_timeout_seconds),
                meta={'reconx_investigation_id':str(correlation_id)} if correlation_id else None)
            payload=result.structuredContent
        if not isinstance(payload,dict) or len(canonical(payload).encode())>131072:raise ToolError('malformed_tool_response')
        try:validated=Response[spec.output].model_validate(payload)
        except Exception:raise ToolError('malformed_tool_response') from None
        if validated.tenant_scope!=self.context.tenant_id:raise ToolError('mcp_tenant_mismatch')
        if validated.status!='ok':raise ToolError('mcp_'+validated.error.code if validated.error else 'mcp_tool_failed')
        return validated.model_dump(mode='json')


@asynccontextmanager
async def stdio_client(context,settings,app_settings,mcp_settings):
    if context.tenant_id!=app_settings.dev_tenant_id:raise ToolError('mcp_tenant_mismatch')
    if not mcp_settings.access_token:raise ToolError('mcp_credential_not_configured')
    # Keep model API credentials out of the MCP child process environment.
    env={key:value for key,value in os.environ.items() if key in ('PATH','HOME','LANG','PGOPTIONS')}
    env.update(ENVIRONMENT=app_settings.environment,DEV_API_ENABLED=str(app_settings.dev_api_enabled).lower(),
        DEV_API_TOKEN=app_settings.dev_api_token.get_secret_value() if app_settings.dev_api_token else '',DEV_TENANT_ID=str(context.tenant_id),
        MCP_ENABLED='true',MCP_ACCESS_TOKEN=mcp_settings.access_token.get_secret_value(),MCP_LOCAL_ROLE='investigator',
        MCP_LOCAL_SCOPES='["reconx:read","reconx:investigate"]',MCP_REQUESTS_PER_MINUTE='1000',
        POSTGRES_HOST=app_settings.postgres_host,POSTGRES_PORT=str(app_settings.postgres_port),POSTGRES_DB=app_settings.postgres_db,
        POSTGRES_USER=app_settings.postgres_user,POSTGRES_PASSWORD=app_settings.postgres_password.get_secret_value())
    entry=Path(__file__).resolve().parents[2]/'mcp_stdio.py'
    params=StdioServerParameters(command=sys.executable,args=[str(entry),'--no-operations'],env=env)
    async with stdio_client_transport(params) as (read,write):
        async with ClientSession(read,write,read_timeout_seconds=timedelta(seconds=settings.tool_timeout_seconds)) as session:
            await session.initialize()
            client=MCPClient(session,context,settings);await client.discover();yield client

