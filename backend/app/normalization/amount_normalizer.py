"""Exact major-unit amounts. No rounding or binary floats; BIGINT overflow fails closed."""
import re
from decimal import Decimal, localcontext
from app.normalization.types import ValidationError

PATTERN = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)\Z')


def normalize_amount(value, exponent, *, signed=False):
    if isinstance(value, (float, bool)) or not isinstance(value, (str, int, Decimal)):
        raise ValidationError('amount_type', 'Amount must be a decimal string, exact Decimal or integer, never a float.')
    original = str(value)
    if len(original) > 255 or not PATTERN.fullmatch(original):
        raise ValidationError('amount_format', 'Amount must be a finite plain decimal without grouping, whitespace or exponent notation.')
    amount = Decimal(original)
    if not signed and (amount < 0 or amount.is_signed()):
        raise ValidationError('amount_sign', 'This mapping requires nonnegative magnitudes; direction is represented by event type.')
    with localcontext() as ctx:
        ctx.prec = max(300, len(amount.as_tuple().digits) + exponent + 2)
        scaled = amount * (Decimal(10) ** exponent)
        if scaled != scaled.to_integral_value():
            raise ValidationError('amount_precision', 'Amount has nonzero precision below the supported currency minor unit; rounding is forbidden.')
        if not -(2**63) <= scaled <= 2**63 - 1:
            raise ValidationError('amount_overflow', 'Minor-unit amount exceeds the signed 64-bit storage range.')
        minor = int(scaled)
    return {'original_amount': original, 'amount_decimal': format(amount, 'f'), 'amount_minor':minor,
            'currency_exponent':exponent, 'rounding_policy':'reject_inexact'}
