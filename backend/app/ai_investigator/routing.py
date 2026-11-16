"""Zero-token routing for two exact, read-only UUID query templates.

Ambiguous language, provider references and any extra instructions use the existing
structured model classifier. This router never accepts an amount or a tool name.
"""

import re
from uuid import UUID
from app.ai_investigator.schemas import Interpretation, Scope

ROUTER_VERSION = "exact-query-v1"
PATTERN = re.compile(
    r"investigate (transaction|settlement) ([0-9a-fA-F-]{36})[.?]?", re.I
)


def route(query, supplied_scope):
    match = PATTERN.fullmatch(query.strip())
    if not match:
        return None
    try:
        identifier = UUID(match[2])
    except ValueError:
        return None
    scope = Scope.model_validate(supplied_scope)
    key = "transaction_ids" if match[1].lower() == "transaction" else "settlement_ids"
    values = scope.model_dump(mode="json")
    # Conflicting explicit selectors need the full existing scope-validation path.
    if any(value not in (None, []) for name, value in values.items() if name != key):
        return None
    if values[key] and values[key] != [str(identifier)]:
        return None
    values[key] = [str(identifier)]
    return Interpretation(
        workflow=match[1].lower(),
        objective="investigate",
        scope=Scope.model_validate(values),
        needs_clarification=False,
    )
