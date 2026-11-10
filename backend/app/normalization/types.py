"""Versioned, pure normalization contracts. Timestamps/UUIDs are added at persistence only."""
from dataclasses import dataclass
from typing import Any

ENGINE_VERSION = '1.0.0'
POLICY_VERSION = 'strict-v1'
CURRENCY_VERSION = 'reconx-iso-subset-v1'
STATUSES = ['pending', 'processing', 'authorized', 'captured', 'completed', 'failed', 'cancelled',
            'reversed', 'partially_refunded', 'refunded', 'disputed', 'unknown']

@dataclass(frozen=True)
class Finding:
    rule_id: str
    code: str
    severity: str
    field: str
    message: str
    rule_version: str = '1'

@dataclass(frozen=True)
class Result:
    outcome: str
    output: dict[str, Any] | None
    findings: tuple[Finding, ...]

class ValidationError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)
