"""Exact financial arithmetic with isolated contexts and explicit minor-unit rounding."""
from decimal import Decimal,localcontext,ROUND_HALF_EVEN,ROUND_HALF_UP,ROUND_DOWN,ROUND_UP,InvalidOperation
from app.normalization.currency_normalizer import EXPONENTS,SOURCE

class MoneyError(ValueError):
    def __init__(self,code,message): self.code=code; super().__init__(message)

def exact(value):
    if isinstance(value,(bool,float)) or not isinstance(value,(str,int,Decimal)):
        raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Financial values must be exact decimal strings, integers or Decimal values')
    try: result=Decimal(value)
    except (InvalidOperation,ValueError) as exc: raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Invalid monetary representation') from exc
    if not result.is_finite() or len(result.as_tuple().digits)>200 or abs(result.adjusted())>200:
        raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Nonfinite or unsupported monetary precision/magnitude')
    return result

def minor(value,nonnegative=False):
    result=exact(value)
    if result!=result.to_integral_value(): raise MoneyError('ROUNDING_MISMATCH','Minor units must be integral; no implicit rounding')
    if result < -(2**63) or result > 2**63-1 or nonnegative and result<0: raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Minor-unit amount is outside supported bounds/sign')
    return int(result)

def currency(code,exponent):
    if not isinstance(code,str) or code not in EXPONENTS or type(exponent) is not int or EXPONENTS[code]!=exponent:
        raise MoneyError('CURRENCY_INTEGRITY_FAILURE','Currency/exponent is unsupported by the pinned metadata')
    return {'code':code,'exponent':exponent,'version':'reconx-iso-subset-v1','source':SOURCE,'effective_date':None,'supported_precision':exponent}

def rounded(value,method):
    value=exact(value)
    with localcontext() as ctx:
        ctx.prec=250
        if method=='EXACT':
            if value!=value.to_integral_value(): raise MoneyError('ROUNDING_MISMATCH','EXACT policy cannot represent a fractional minor-unit calculation')
            result=value
        else:
            modes={'ROUND_HALF_EVEN':ROUND_HALF_EVEN,'ROUND_HALF_UP':ROUND_HALF_UP,'ROUND_DOWN':ROUND_DOWN,'ROUND_UP':ROUND_UP}
            if method not in modes: raise MoneyError('ROUNDING_MISMATCH','Unsupported rounding policy')
            result=value.quantize(Decimal(1),rounding=modes[method])
        return int(result),{'rounding_method':method,'unrounded_minor':str(value),'rounded_minor':str(result),'rounding_difference_minor':str(result-value)}
