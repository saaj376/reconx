"""Completeness supplements Stage 4 findings; never reinterprets financial mapping."""
from app.trust_engine.contracts import CompletenessProfile
from app.normalization.engine import RULES as NORMALIZATION_RULES

def field(record,path):
    value=record
    for part in path.split('.'):
        if not isinstance(value,dict):return None
        value=value.get(part)
    return value

def catalogue():
    return [dict(rule_id=r['id'],version=r['version'],source='stage4',description=r['description']) for r in NORMALIZATION_RULES]+[
        {'rule_id':'quality.completeness','version':'1','source':'stage7','description':'Versioned mandatory and optional fields by provider, event type, workflow and source'},
        {'rule_id':'quality.workflow','version':'1','source':'stage7','description':'Existing Stage 6 missing-component/reference evidence; no financial recomputation'},
        {'rule_id':'quality.reference','version':'1','source':'stage7','description':'Provider-scoped duplicate source identities; not automatic duplicate financial effects'}]

def assess(record,profiles=(),financial_checks=()):
    rows=[]
    def add(rule,status,field_name,explanation,severity='warning',evidence=None):
        rows.append({'rule_id':rule,'rule_version':'1','status':status,'field':field_name,'severity':severity,'explanation':explanation,
            'source_reference':record['id'],'evidence':evidence or {}})
    for finding in record.get('validation_findings',[]):
        rows.append({'rule_id':finding['rule_id'],'rule_version':finding.get('rule_version','1'),'status':'INVALID' if finding['severity']=='error' else 'VALID_WITH_WARNINGS' if finding['severity']=='warning' else 'VALID',
            'field':finding['field'],'severity':finding['severity'],'explanation':finding.get('message','Stage 4 validation finding'),'source_reference':record['id'],'evidence':{'normalization_attempt_id':record.get('normalization_attempt_id'),'code':finding.get('code')}})
    if record.get('validation_status')!='valid': add('quality.completeness','INVALID','validation_status','Stage 4 has not established a valid canonical observation.','error')
    if not record.get('normalization_attempt_id'): add('quality.completeness','NOT_EVALUABLE','normalization','No normalization provenance; financial fields are not reinterpreted.','error')
    selected=[CompletenessProfile.model_validate(p) for p in profiles if (not p.get('provider_id') or str(p['provider_id'])==record['provider_id']) and (not p.get('event_types') or record['event_type'] in p['event_types']) and p.get('source_type','any') in ['any',record.get('source_type')]]
    if not selected:selected=[CompletenessProfile()]
    for profile in selected:
        for required,fields in [(True,profile.required_fields),(False,profile.optional_fields)]:
            for key in fields:
                value=field(record,key); missing=value is None or isinstance(value,str) and not value.strip()
                identifier=key.startswith('references.') and value is not None
                invalid=identifier and (not isinstance(value,str) or len(value)>255 or any(ord(c)<32 for c in value))
                add('quality.completeness','INVALID' if invalid else 'INCOMPLETE' if missing and required else 'VALID_WITH_WARNINGS' if missing else 'VALID',key,
                    'Identifier representation is invalid.' if invalid else 'Mandatory value is absent.' if missing and required else 'Optional value is absent.' if missing else 'Configured field is present.',
                    'error' if invalid or missing and required else 'warning' if missing else 'info',{'profile':profile.model_dump(mode='json'),'required':required})
    for check in financial_checks:
        if check.get('status') in ['NOT_VERIFIABLE','PENDING'] and (record['id'] in check.get('event_ids',[]) or not check.get('event_ids')):
            add('quality.workflow','INCOMPLETE','financial_components','Stage 6 reports incomplete workflow evidence.','error',{'financial_rule_id':check['rule_id'],'financial_code':check['code']})
    for related,kind in [('settlement_reference','settlement'),('payout_reference','payout'),('ledger_reference','ledger')]:
        if any(p.workflow==kind for p in selected) and not record.get(related):add('quality.workflow','INCOMPLETE',related,'Selected financial workflow lacks its explicit association.','error')
    if record.get('duplicate_reference_ids'):add('quality.reference','VALID_WITH_WARNINGS','source_reference','Same provider/type source reference has multiple observations; no financial event was removed.',evidence={'related_ids':record['duplicate_reference_ids']})
    if not rows:add('quality.completeness','NOT_EVALUABLE','record','No applicable evidence.')
    statuses={r['status'] for r in rows}
    status=next((s for s in ['INVALID','INCOMPLETE','NOT_EVALUABLE','VALID_WITH_WARNINGS'] if s in statuses),'VALID')
    return {'status':status,'findings':rows}
