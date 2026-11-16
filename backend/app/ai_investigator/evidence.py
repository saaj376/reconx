"""Deterministic citation/amount extraction and final validation. No monetary arithmetic."""
from datetime import datetime,timezone
from uuid import UUID,uuid5,NAMESPACE_URL
from app.ai_investigator.schemas import Fact,Report
from app.ingestion.payloads import fingerprint

MONEY_FIELDS={'amount_minor','expected_minor','observed_minor','difference_minor','gross_minor','fees_minor','refunds_minor','adjustments_minor','reserves_minor','net_minor'}
STATUS_FIELDS={'transaction_status','reconciliation_status','verification_status','financial_verification_status','classification','status','score','code'}
CATEGORIES={'checks':'integrity','integrity_checks':'integrity','financial_integrity':'integrity','settlements':'settlement','payouts':'payout',
    'trust_dimensions':'trust','dimensions':'trust','findings':'anomaly','anomaly_findings':'anomaly','lifecycle':'transaction','transaction':'transaction','providers':'provider','run':'reconciliation'}


def uuid_or_none(value):
    try:return UUID(str(value))
    except (ValueError,TypeError):return None


def extract_facts(response,evidence_id):
    """Only whitelisted structured fields become facts. Raw free-form explanations never do."""
    facts=[];timestamp=datetime.fromisoformat(response['as_of'].replace('Z','+00:00'));completeness=response['source_completeness']
    def visit(node,path,category='transaction',context=None):
        if len(facts)>=100:return
        if isinstance(node,list):
            for index,value in enumerate(node[:100]):visit(value,path+'/'+str(index),category,context)
        elif isinstance(node,dict):
            if 'input_snapshot_reference' in node:category='reconciliation'
            if 'verification_run_id' in node or node.get('detection_method')=='persisted_financial_rule':category='integrity'
            elif node.get('detection_method'):category='anomaly'
            elif 'provider_type' in node:category='provider'
            context={**(context or {}),**{k:v for k,v in node.items() if k in ('currency','currency_exponent','engine_version','policy_version','rule_id','rule_version','reconciliation_run_id','dimension','provider_id','event_timestamp')}}
            entity=uuid_or_none(node.get('transaction_id') or node.get('financial_event_id') or node.get('id') or node.get('evaluation_id') or node.get('reconciliation_run_id'))
            source=uuid_or_none(node.get('source_record_id'))
            for key,value in node.items():
                field_path=path+'/'+key
                money=key in MONEY_FIELDS and type(value) is int
                status=key in STATUS_FIELDS and type(value) in (str,int)
                if money and (not context.get('currency') or type(context.get('currency_exponent')) is not int):continue
                if status and isinstance(value,str) and (len(value)>100 or not all(c.isalnum() or c in '_-.' for c in value)):continue
                if money or status:
                    identity=uuid5(NAMESPACE_URL,str(evidence_id)+':'+field_path)
                    statement=(f'{category} '+(str(context.get('dimension'))+' ' if category=='trust' and context.get('dimension') else '')+f'{entity or "record"}'+(' [rule '+str(context['rule_id'])+']' if context.get('rule_id') else '')+f': {key} = {value}'+(f' {context["currency"]} minor units (exponent {context["currency_exponent"]})' if money else '')+'.')
                    facts.append(Fact(id=identity,evidence_id=evidence_id,category=category,provider_id=uuid_or_none(context.get('provider_id')),source_timestamp=context.get('event_timestamp'),dimension=context.get('dimension') if category=='trust' else None,entity_id=entity,
                        source_record_ids=[source] if source else [],reconciliation_run_id=uuid_or_none(context.get('reconciliation_run_id')),
                        field=key,value=value,currency=context.get('currency') if money else None,currency_exponent=context.get('currency_exponent') if money else None,
                        authoritative_path=field_path,timestamp=timestamp,rule_id=context.get('rule_id'),rule_version=context.get('rule_version'),engine_version=context.get('engine_version'),
                        policy_version=context.get('policy_version'),completeness=completeness,statement=statement).model_dump(mode='json'))
                if isinstance(value,(dict,list)):visit(value,field_path,CATEGORIES.get(key,category),context)
    visit(response.get('data'),'/data')
    return facts


def resolve_path(payload,path):
    value=payload
    for part in path.strip('/').split('/'):
        value=value[int(part)] if isinstance(value,list) else value[part]
    return value


def validate_facts(facts,responses,tenant_id):
    valid=[];errors=[]
    for raw in facts:
        try:
            fact=Fact.model_validate(raw);payload=responses[str(fact.evidence_id)]
            if payload['tenant_scope']!=str(tenant_id) or payload['status']!='ok':raise ValueError()
            if resolve_path(payload,fact.authoritative_path)!=fact.value:raise ValueError()
            original={f['id']:f for f in extract_facts(payload,fact.evidence_id)}.get(str(fact.id))
            if original!=fact.model_dump(mode='json'):raise ValueError()
            valid.append(raw)
        except Exception:errors.append('Unsupported or inconsistent evidence fact was blocked.')
    return valid,errors


def evaluate_facts(facts,missing=(),tool_errors=()):
    statuses=[f for f in facts if f['field'] in STATUS_FIELDS]
    by_identity={};contradictions=[]
    for fact in statuses:
        if fact['field'] not in ('status','verification_status','transaction_status','reconciliation_status','classification'):continue
        key=(fact.get('entity_id'),fact['field'],fact['category'],fact.get('dimension'))
        if not key[0]:continue
        previous=by_identity.get(key)
        if previous and previous['value']!=fact['value']:contradictions.append('Conflicting persisted status observations require analyst review.')
        by_identity[key]=fact
    if contradictions:return 'CONFLICTING_EVIDENCE',sorted(set(contradictions))
    if not facts:return ('TOOL_EXECUTION_FAILED' if tool_errors else 'INSUFFICIENT_EVIDENCE'),[]
    incomplete=bool(missing or tool_errors) or any(f['completeness']!='PERSISTED_EVIDENCE_ONLY' for f in facts)
    if incomplete:return 'PARTIALLY_CONFIRMED',[]
    return 'CONFIRMED_FINDING',[]


def validate_report(report,responses,tenant_id):
    parsed=Report.model_validate(report)
    facts=[f.model_dump(mode='json') for f in parsed.confirmed_facts+parsed.calculated_values]
    valid,errors=validate_facts(facts,responses,tenant_id)
    if errors or len(valid)!=len(facts):raise ValueError('Unsupported final facts')
    citations={str(f.evidence_id) for f in parsed.confirmed_facts+parsed.calculated_values}
    if citations!={str(v) for v in parsed.evidence_citations}:raise ValueError('Unsupported final citations')
    for fact in parsed.calculated_values:
        if fact.field not in MONEY_FIELDS or type(fact.value) is not int or not fact.currency or fact.currency_exponent is None:raise ValueError('Unsupported monetary claim')
    # Executive statements are deterministic templates generated outside the model, never free-form claims.
    expected='Investigation result: '+parsed.classification+'. Findings below cite persisted backend evidence; this classification is not financial verification.'
    if parsed.executive_summary!=expected:raise ValueError('Unsupported executive statement')
    return parsed
