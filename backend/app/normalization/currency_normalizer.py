"""Explicit versioned ISO subset; unsupported/historical codes fail closed.
Source: SIX ISO 4217 List One, https://www.six-group.com/en/products-services/financial-information/market-reference-data/data-standards.html
No provider exponent overrides are implied by these mappings.
"""
from dataclasses import dataclass
from app.normalization.types import CURRENCY_VERSION, ValidationError

SOURCE = 'SIX ISO 4217 List One, published 2026-09-17; verified 2026-11-10; ReconX 13-currency subset'
EXPONENTS = {'USD':2, 'EUR':2, 'GBP':2, 'INR':2, 'CHF':2, 'CAD':2, 'AUD':2,
             'JPY':0, 'KRW':0, 'KWD':3, 'BHD':3, 'OMR':3, 'TND':3}

@dataclass(frozen=True)
class Currency:
    code: str
    exponent: int
    version: str = CURRENCY_VERSION
    source: str = SOURCE


def normalize_currency(value):
    if not isinstance(value, str) or value.upper() not in EXPONENTS:
        raise ValidationError('unsupported_currency', 'Currency is missing or absent from the pinned currency metadata subset.')
    code = value.upper()  # Case conversion only; whitespace and aliases are never guessed.
    return Currency(code, EXPONENTS[code])
