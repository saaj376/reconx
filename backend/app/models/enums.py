"""Provider-independent vocabulary, shared with validated API contracts."""

from enum import StrEnum


class EventType(StrEnum):
    AUTHORIZATION = "authorization"
    AUTHORIZATION_REVERSAL = "authorization_reversal"
    CAPTURE = "capture"
    CAPTURE_REVERSAL = "capture_reversal"
    REFUND = "refund"
    REFUND_REVERSAL = "refund_reversal"
    CHARGEBACK = "chargeback"
    CHARGEBACK_REVERSAL = "chargeback_reversal"
    PROCESSING_FEE = "processing_fee"
    TAX_ON_FEE = "tax_on_fee"
    RESERVE = "reserve"
    RESERVE_RELEASE = "reserve_release"
    SETTLEMENT = "settlement"
    PAYOUT = "payout"
    PAYOUT_REVERSAL = "payout_reversal"
    ADJUSTMENT = "adjustment"


class DiscrepancyCategory(StrEnum):
    MISSING_PROVIDER_EVENT = "missing_provider_event"
    UNMATCHED_RECORD = "unmatched_record"
    AMOUNT_MISMATCH = "amount_mismatch"
    DUPLICATE_EVENT = "duplicate_event"
    DELAYED_SETTLEMENT = "delayed_settlement"
    FEE_VARIANCE = "fee_variance"
    CURRENCY_FX_VARIANCE = "currency_fx_variance"
    LIFECYCLE_CONFLICT = "lifecycle_conflict"


class MatchStatus(StrEnum):
    VERIFIED = "verified"
    PROVISIONAL = "provisional"
    AMBIGUOUS = "ambiguous"
    UNMATCHED = "unmatched"
