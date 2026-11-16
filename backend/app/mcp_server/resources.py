"""Four scoped resource families with optional bounded cursor query parameters."""
from urllib.parse import urlsplit,parse_qs
from uuid import UUID
from datetime import date
from pydantic import UUID4
from mcp import types
from app.mcp_server.tools.catalogue import Tool
from app.mcp_server.schemas import inputs as i,outputs as o


class RunInput(i.Strict):
    reconciliation_run_id: UUID


def definitions():
    return [types.Resource(name='providers',uri='reconx://providers',mimeType='application/json',description='Scoped providers and connection health; no credentials. Optional cursor/page_size query parameters.'),
        types.Resource(name='open_discrepancies',uri='reconx://discrepancies/open',mimeType='application/json',description='Open persisted discrepancy cases. Optional cursor/page_size query parameters.')]


def templates():
    return [types.ResourceTemplate(name='settlements_by_date',uriTemplate='reconx://settlements/{date}',mimeType='application/json',description='UTC settlement-date summaries, per-currency source totals, completeness and separate trust dimensions.'),
        types.ResourceTemplate(name='reconciliation_run',uriTemplate='reconx://reconciliation/{run_id}',mimeType='application/json',description='Authorized persisted run status, versions, matching statistics and integrity references.')]


def resolve(uri):
    parsed=urlsplit(str(uri))
    if parsed.scheme!='reconx' or parsed.fragment or parsed.username or parsed.password:raise ValueError('Unsupported URI')
    if parsed.netloc=='providers' and parsed.path in ('','/'):
        descriptor=Tool(i.PageInput,o.ProviderPage,'providers','reconx:read','A','providers')
    elif parsed.netloc=='discrepancies' and parsed.path=='/open':
        descriptor=Tool(i.PageInput,o.FindingPage,'open_discrepancies','reconx:read','A','discrepancies')
    elif parsed.netloc=='settlements':
        if parsed.query:raise ValueError('Unexpected query')
        value=date.fromisoformat(parsed.path.removeprefix('/'))
        return Tool(i.HealthInput,o.Health,'health','reconx:read','A','settlements'),{'date':value.isoformat()}
    elif parsed.netloc=='reconciliation':
        if parsed.query:raise ValueError('Unexpected query')
        identifier=UUID(parsed.path.removeprefix('/'))
        return Tool(RunInput,o.RunSummary,'resource_run','reconx:read','A','reconciliation'),{'reconciliation_run_id':str(identifier)}
    else:raise ValueError('Unsupported URI')
    query=parse_qs(parsed.query,keep_blank_values=True)
    if set(query)-{'cursor','page_size'} or any(len(values)!=1 for values in query.values()):raise ValueError('Unexpected query')
    args={key:value[0] for key,value in query.items()}
    if 'page_size' in args:args['page_size']=int(args['page_size'])
    return descriptor,args
