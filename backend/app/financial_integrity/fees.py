"""Versioned explicit fee/tax/reserve schedules; no branded fee assumptions."""
from decimal import Decimal,localcontext
from app.financial_integrity.contracts import FeeDefinition
from app.financial_integrity.money import currency,minor,exact,rounded,MoneyError

def calculate_fee(base_minor,definition):
    rule=FeeDefinition.model_validate(definition)
    currency(rule.currency,rule.exponent); base=minor(base_minor,nonnegative=True)
    if rule.configuration_status!='active': raise MoneyError('UNSUPPORTED_FEE_POLICY','Fee policy is not active')
    if rule.model=='provider_reported': raise MoneyError('UNSUPPORTED_FEE_POLICY','Reported fee alone cannot establish an independent expected price')
    bands=[]
    with localcontext() as ctx:
        ctx.prec=250
        value=Decimal(rule.fixed_minor or 0)
        if rule.model in ['percentage','fixed_percentage','minimum','maximum']:
            value+=Decimal(base)*rule.rate
        elif rule.model=='tiered':
            previous=0
            for tier in rule.tiers:
                upper=tier.up_to_minor
                if rule.tier_mode=='volume':
                    if upper is None or base<=upper:
                        value+=Decimal(base)*tier.rate+tier.fixed_minor
                        bands.append({'base_minor':base,'rate':str(tier.rate),'fixed_minor':tier.fixed_minor}); break
                else:
                    volume=max(0,min(base,upper if upper is not None else base)-previous)
                    if volume:
                        value+=Decimal(volume)*tier.rate+tier.fixed_minor
                        bands.append({'base_minor':volume,'rate':str(tier.rate),'fixed_minor':tier.fixed_minor})
                    if upper is None or base<=upper: break
                    previous=upper
        if rule.minimum_minor is not None: value=max(value,Decimal(rule.minimum_minor))
        if rule.maximum_minor is not None: value=min(value,Decimal(rule.maximum_minor))
        expected,rounding=rounded(value,rule.rounding)
        if expected>2**63-1: raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Calculated fee exceeds storage magnitude')
    return expected,{'rule_id':rule.rule_id,'rule_version':rule.version,'model':rule.model,'base_minor':base,
        'fixed_minor':rule.fixed_minor,'rate':str(rule.rate) if rule.rate is not None else None,
        'minimum_minor':rule.minimum_minor,'maximum_minor':rule.maximum_minor,'tiers':bands,
        'source':rule.source,'source_kind':rule.source_kind,'effective_from':rule.effective_from.isoformat(),
        'effective_to':rule.effective_to.isoformat() if rule.effective_to else None,**rounding}
