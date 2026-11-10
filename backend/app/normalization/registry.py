"""Explicit adapter/schema/version registry; no provider conditionals in the engine."""
from app.normalization.types import ValidationError

class Registry:
    def __init__(self):
        self.adapters = {}

    def register(self, adapter):
        key = (adapter.name, adapter.schema, adapter.version)
        if not adapter.schema_required and any(a.name==adapter.name and a.version==adapter.version and not a.schema_required for a in self.adapters.values()):
            raise ValueError('Ambiguous default provider schema registration')
        for pairs in [adapter.fields,adapter.events,adapter.statuses]:
            if len({key for key,_ in pairs}) != len(pairs):
                raise ValueError('Conflicting mapping field or value keys')
        if key in self.adapters:
            raise ValueError('Conflicting adapter registration')
        self.adapters[key] = adapter

    def resolve(self, name, schema, version='v1'):
        try:
            return self.adapters[(name, schema, version)]
        except KeyError as exc:
            raise ValidationError('mapping_unavailable', 'Provider/schema/mapping version is not registered.') from exc

    def describe(self, name=None):
        return [a.definition() for a in self.adapters.values() if name is None or a.name == name]

registry = Registry()
