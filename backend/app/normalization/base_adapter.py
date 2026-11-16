"""Provider-specific interpretation lives in immutable, versioned adapter definitions."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from app.normalization.types import ValidationError

class BaseAdapter(ABC):
    @abstractmethod
    def definition(self) -> dict: ...
    @abstractmethod
    def detect_schema(self, payload: dict) -> str: ...
    @abstractmethod
    def map_fields(self, payload: dict) -> dict: ...


def field(payload, path):
    node = payload
    for key in path.split('.'):
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node

@dataclass(frozen=True)
class DeclarativeAdapter(BaseAdapter):
    name: str
    version: str
    schema: str
    fields: tuple[tuple[str, str], ...]
    events: tuple[tuple[str, str], ...]
    statuses: tuple[tuple[str, str], ...]
    signed: bool = False
    illustrative: bool = False
    schema_required: bool = True
    timestamp_semantics: str = 'provider_event_creation_time'
    timestamp_semantics_by_event: tuple[tuple[str,str], ...] = ()
    resource_identity: bool = False

    def definition(self):
        return {'adapter':self.name, 'mapping_version':self.version, 'adapter_version':'1',
                'schema':self.schema, 'fields':dict(self.fields), 'events':dict(self.events),
                'statuses':dict(self.statuses), 'signed':self.signed, 'illustrative':self.illustrative,
                'schema_required':self.schema_required, 'timestamp_semantics':self.timestamp_semantics,
                'timestamp_semantics_by_event':dict(self.timestamp_semantics_by_event),
                **({'resource_identity':'provider_reference_type_status_v1'} if self.resource_identity else {})}

    def detect_schema(self, payload):
        schema = payload.get('schema_version')
        if schema is None and not self.schema_required:
            return self.schema
        if schema != self.schema:
            raise ValidationError('unsupported_schema', 'Payload schema_version is absent or unsupported by this mapping.')
        return schema

    def map_fields(self, payload):
        self.detect_schema(payload)
        return {name:field(payload, path) for name, path in self.fields}
