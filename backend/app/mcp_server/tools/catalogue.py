"""The complete allowlist. No administrative or financial-mutation tools are registered."""
from dataclasses import dataclass
from app.mcp_server.schemas import inputs as i, outputs as o


@dataclass(frozen=True)
class Tool:
    input: type
    output: type
    method: str
    scope: str
    category: str
    description: str
    variant: str | None=None


TOOLS={
    'get_transactions':Tool(i.TransactionsInput,o.TransactionPage,'get_transactions','reconx:read','A','Read scoped canonical transactions with currency-aware minor-unit amounts and signed cursor pagination.'),
    'get_transaction_details':Tool(i.TransactionInput,o.Detail,'detail','reconx:read','A','Read explicit lifecycle links, source IDs, matching, integrity checks and separate trust dimensions. Raw provider text is omitted.'),
    'get_authorization_discrepancies':Tool(i.FindingsInput,o.FindingPage,'findings','reconx:read','A','Read persisted authorization/capture integrity discrepancies; no new matching or calculations.','authorization'),
    'reconcile_transactions':Tool(i.ReconcileInput,o.ReconcileResult,'reconcile','reconx:execute','C','Inspect or preview bounded canonical selections; request enqueues the existing job. Requires operator scope; request also needs explicit authorization and idempotency UUID.'),
    'reconcile_payouts':Tool(i.PayoutInput,o.PayoutResult,'payout_reconciliation','reconx:execute','C','Inspect payout/settlement/ledger checks or enqueue existing payout verification. No payout execution. Requires explicit request authorization and idempotency UUID.'),
    'detect_fee_anomalies':Tool(i.FindingsInput,o.FindingPage,'findings','reconx:investigate','B','Read stored fee variance checks or anomaly candidates. Monetary fields are returned only from persisted minor-unit checks.','fee'),
    'detect_duplicate_transactions':Tool(i.FindingsInput,o.FindingPage,'findings','reconx:read','A','Read persisted duplicate checks or anomaly candidates with comparisons and evidence. Does not delete, merge or create detections.','duplicate'),
    'get_settlement_health':Tool(i.HealthInput,o.Health,'health','reconx:read','A','Read settlement completeness, discrepancies, integrity failures, anomalies and individual trust dimensions, with explicit evidence limits.'),
    'investigate_discrepancy':Tool(i.InvestigationInput,o.Investigation,'investigate','reconx:investigate','B','Assemble bounded persisted evidence, known facts and missing information. No LLM explanation, causal claim or source mutation.'),
    'generate_reconciliation_report':Tool(i.ReportInput,o.Report,'report','reconx:execute','C','Preview an evidence report, generate an immutable idempotent artifact, or retrieve one. Generation requires explicit authorization; all modes require operator scope.'),
}
