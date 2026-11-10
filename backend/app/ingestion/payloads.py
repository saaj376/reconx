"""Lossless decimal JSON and structural parsers; no financial field mapping."""
import csv
import io
from hashlib import sha256
import simplejson as json
from app.services.persistence import InvalidOperation


def canonical(payload):
    return json.dumps(payload, use_decimal=True, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def fingerprint(payload):
    return sha256(canonical(payload).encode('utf-8')).hexdigest()


def parse_json(body):
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON keys are ambiguous')
            result[key] = value
        return result
    try:
        return json.loads(body.decode('utf-8-sig') if isinstance(body, bytes) else body,
                          use_decimal=True, allow_nan=False, object_pairs_hook=unique_pairs)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InvalidOperation('Invalid UTF-8 JSON or ambiguous duplicate keys') from exc


def json_rows(body, options, max_rows):
    data = parse_json(body)
    key = options.get('records_key')
    if key:
        if not isinstance(data, dict) or key not in data:
            raise InvalidOperation('Configured records_key is missing')
        data = data[key]
    rows = data if isinstance(data, list) else [data]
    if not rows or len(rows) > max_rows:
        raise InvalidOperation('JSON batch is empty or exceeds configured row limit')
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not row:
            yield index, None, canonical(row), 'Each event must be a nonempty object'
        else:
            yield index, row, canonical(row), None


def csv_rows(body, options, max_rows):
    try:
        stream = io.TextIOWrapper(io.BytesIO(body), encoding='utf-8-sig', newline='')
        reader = csv.reader(stream, strict=True)
        header = next(reader, None)
        if not header or any(not col.strip() for col in header) or len(set(header)) != len(header):
            raise InvalidOperation('CSV requires nonempty unique headers')
        required = set(options.get('required_columns', []))
        allowed = set(options.get('allowed_columns', []))
        if required - set(header):
            raise InvalidOperation('CSV is missing configured required columns')
        if allowed and set(header) - allowed:
            raise InvalidOperation('CSV contains unexpected columns')
        index = 0
        while True:
            try:
                values = next(reader)
            except StopIteration:
                break
            except csv.Error:
                yield index + 1, None, '', 'Malformed CSV quoting; remaining source retained for repair'
                break
            index += 1
            if index > max_rows:
                raise InvalidOperation('CSV exceeds configured row limit')
            if len(values) != len(header):
                yield index, None, canonical(values), 'Row field count differs from header'
            else:
                payload = dict(zip(header, values, strict=True))
                yield index, payload, canonical(payload), None
        if index == 0:
            raise InvalidOperation('CSV has no data rows')
    except (UnicodeError, csv.Error) as exc:
        raise InvalidOperation('CSV must contain valid UTF-8 and CSV syntax') from exc
