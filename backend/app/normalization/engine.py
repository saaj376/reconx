"""Pure deterministic transformation. No database, wall clock, provider API or AI calls."""
from app.normalization.base_adapter import field
from app.normalization.amount_normalizer import normalize_amount
from app.normalization.currency_normalizer import normalize_currency
from app.normalization.timestamp_normalizer import normalize_timestamp
from app.normalization.status_normalizer import normalize_status
from app.normalization.identifier_extractor import extract_identifiers
from app.normalization.types import Finding, Result, ValidationError, ENGINE_VERSION, POLICY_VERSION, CURRENCY_VERSION

RULES = [
    {'id':'structural.payload','version':'1','category':'structural','description':'Nonempty object and mandatory mapped field types.'},
    {'id':'structural.schema','version':'1','category':'structural','description':'Pinned provider schema and mapping availability.'},
    {'id':'financial.currency','version':'1','category':'financial','description':'Known versioned ISO subset; case normalization only.'},
    {'id':'financial.amount','version':'1','category':'financial','description':'Exact Decimal, explicit sign, currency precision and signed BIGINT limits; no rounding.'},
    {'id':'temporal.timestamp','version':'1','category':'temporal','description':'Valid ISO timestamp with explicit timezone and semantics.'},
    {'id':'semantic.event_type','version':'1','category':'semantic','description':'Explicit event vocabulary mapping only.'},
    {'id':'semantic.status','version':'1','category':'semantic','description':'Conservative status mapping and event compatibility.'},
    {'id':'semantic.identifiers','version':'1','category':'semantic','description':'Bounded string identifiers; preserve missing-reference warnings.'},
    {'id':'validation.decision','version':'1','category':'decision','description':'Block errors, retain warnings, never override invalid evidence.'},
]


def normalize(payload, definition):
    findings = []
    def add(rule, code, severity, name, message):
        findings.append(Finding(rule, code, severity, name, message))
    if not isinstance(payload, dict) or not payload:
        return Result('rejected', None, (Finding('structural.payload','invalid_object','error','payload','Expected a nonempty source object.'),))
    if not definition or definition.get('unavailable'):
        return Result('quarantined', None, (Finding('structural.schema','mapping_unavailable','error','schema_version','No registered provider/schema mapping is available.'),))
    schema = payload.get('schema_version')
    if (schema is None and definition['schema_required']) or (schema is not None and schema != definition['schema']):
        return Result('quarantined', None, (Finding('structural.schema','unsupported_schema','error','schema_version','Source schema is unsupported by the pinned mapping.'),))
    values = {name:field(payload,path) for name,path in definition['fields'].items()}
    for name in ['event_type','amount','currency','timestamp']:
        if values.get(name) is None:
            add('structural.payload','missing_field','error',name,'A mandatory mapped field is absent.')
    if findings:
        return Result('rejected', None, tuple(findings))
    event_type = definition['events'].get(values['event_type']) if isinstance(values['event_type'], str) else None
    if event_type is None:
        add('semantic.event_type','unsupported_event_type','error','event_type','Source event type has no explicit canonical mapping.')
    output = {'original_event_type':values['event_type'] if isinstance(values['event_type'],str) else None,
              'event_type':event_type, 'engine_version':ENGINE_VERSION,'policy_version':POLICY_VERSION,
              'mapping_version':definition['mapping_version'],'adapter_version':definition['adapter_version'],
              'adapter':definition['adapter'],'mapping_schema_version':definition['schema'],
              'currency_metadata_version':CURRENCY_VERSION}
    try:
        currency = normalize_currency(values['currency'])
        output.update(currency=currency.code, currency_metadata_source=currency.source)
        output.update(normalize_amount(values['amount'], currency.exponent,
            signed=definition['signed'] or event_type == 'adjustment'))
    except ValidationError as exc:
        rule = 'financial.currency' if exc.code == 'unsupported_currency' else 'financial.amount'
        add(rule,exc.code,'error','currency' if rule.endswith('currency') else 'amount',str(exc))
    try:
        output.update(normalize_timestamp(values['timestamp'], definition.get('timestamp_semantics_by_event',{}).get(event_type,definition['timestamp_semantics'])))
    except ValidationError as exc:
        add('temporal.timestamp',exc.code,'error','timestamp',str(exc))
    original_status = values.get('status')
    try:
        status = normalize_status(original_status,event_type,definition['statuses'])
        if status == 'unknown':
            add('semantic.status','unknown_status','warning','status','Status is absent or unmapped; success is not inferred.')
    except ValidationError as exc:
        status = 'unknown'
        add('structural.payload' if exc.code=='status_type' else 'semantic.status',exc.code,'error','status',str(exc))
    identifiers, reference, identifier_findings = extract_identifiers(values,event_type)
    findings.extend(identifier_findings)
    output.update(original_status=original_status, lifecycle_status=status, identifiers=identifiers, source_reference=reference)
    if any(f.severity == 'error' for f in findings):
        return Result('quarantined', None, tuple(findings))
    outcome = 'accepted_with_warnings' if findings else 'accepted'
    if not findings:
        add('validation.decision','all_checks_passed','info','record','All mandatory checks passed.')
    return Result(outcome, output, tuple(findings))
