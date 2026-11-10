"""ISO-8601 explicit-offset event timestamps; never infer an absent timezone."""
import re
from datetime import datetime, timezone
from app.normalization.types import ValidationError

ISO = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})?\Z')


def normalize_timestamp(value, semantics):
    if not isinstance(value, str) or len(value) > 100 or not ISO.fullmatch(value):
        raise ValidationError('timestamp_format', 'Expected an ISO-8601 timestamp with seconds and an explicit timezone offset.')
    if value[-6:-5] in ['+','-'] and (int(value[-5:-3])>23 or int(value[-2:])>59):
        raise ValidationError('timestamp_invalid', 'Timezone offset components are outside their permitted ranges.')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.utcoffset() is None:
            raise ValidationError('timezone_missing', 'Timezone-naive timestamps are ambiguous and cannot be assumed UTC.')
        utc = parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        if isinstance(exc, ValidationError):
            raise
        raise ValidationError('timestamp_invalid', 'Timestamp contains an invalid calendar date or offset.') from exc
    return {'original_timestamp':value, 'source_timezone':str(parsed.tzinfo),
            'timestamp_semantics':semantics, 'occurred_at':utc.isoformat()}
