"""Explicit versioned status interpretation and event compatibility; no lifecycle ordering."""
from app.normalization.types import ValidationError

COMPATIBLE = {'authorized':{'authorization'}, 'captured':{'capture'}, 'refunded':{'refund'},
              'partially_refunded':{'capture','refund'}, 'disputed':{'chargeback'}}

def normalize_status(value, event_type, mapping):
    if value is not None and not isinstance(value,str):
        raise ValidationError('status_type','Status must be a string when supplied.')
    status = mapping.get(value,'unknown')
    if status in COMPATIBLE and event_type and event_type not in COMPATIBLE[status]:
        raise ValidationError('status_event_conflict','Mapped status is incompatible with this canonical event type.')
    return status
